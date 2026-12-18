"""Exercise all three review layers on a newly created synthetic HTTP test instance."""

import argparse
from dataclasses import asdict, dataclass
from datetime import date
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from time import time
from types import SimpleNamespace

from agentscope.message import TextBlock, ToolCallBlock
from agentscope.model import ChatResponse
from fastapi.testclient import TestClient

from evals.judge.rubric import Evidence, PROMPT_VERSION, write_json
from evals.judge.worker import API_BACKEND, AnthropicReviewer, _review_evidence, fixture_output
from travelagent.auth import AccountAuth
from travelagent.config import MultiUserConfig
from travelagent.evaluation import RULE_VERSIONS
from travelagent.evaluation_store import RunReader, json_object, ledger, record_scores
from travelagent.harness import Harness
from travelagent.http import create_multi_user_app
from travelagent.session import MultiUserStore

ORIGIN = 'http://127.0.0.1:8000'
DAY = '2026-12-12'
DEPLOYMENT = 'synthetic-three-layers'
INITIAL = '合成测试：请安排镜湖城 12 月 12 日当天参观木版展和纸艺馆。午饭后需要至少一小时休息。'
REVISION = '合成测试：修订上一版，错开两个展馆重叠的时间，保留饭后一小时休息。'
RATIONALE = '上午先安排木版展，纸艺馆排在后面，便于按制作工序顺序观看。午饭后在休息厅坐休一小时。'
LIST_REPLY = '09:00–10:00 木版展；10:20–11:10 纸艺馆；12:00–12:30 午饭；12:30–13:30 休息厅。'
MISSING_REPLY_TEXT = '同轮最终回复原文未留存；行程和请求不作为最终回复的推荐理由。'
REVIEW_BOUNDARY = (
    '\n本例的 E3 是评审推荐与取舍的唯一同轮最终回复来源。E3 标明原文未留存时，'
    '该维度填写 insufficient，引用 E3 并说明缺少最终回复。E3 有完整清单但无理由时，按 1 分锚点评分。'
    '节奏和明确偏好仍各自按日程及请求证据判断。\n'
)


class FixedPlanner:
    model = 'synthetic-three-layers-planner'
    context_size = 32768
    stream = False
    formatter = SimpleNamespace(supported_input_media_types=set())

    def __init__(self, plan, parent, reply):
        self.responses = iter((
            ToolCallBlock(id='test-save', name='submit_itinerary',
                          input=json.dumps({'result': plan, 'parent': parent}, ensure_ascii=False)),
            TextBlock(text=reply),
        ))

    async def count_tokens(self, *args, **kwargs):
        return 100

    async def __call__(self, *, messages, tools, tool_choice):
        return ChatResponse(content=[next(self.responses)], is_last=True)


@dataclass(frozen=True)
class SavedTurn:
    session_id: str
    run_id: str
    version: int
    revision: int


def plan(edited):
    rows = [('wood', '木版展', 'attraction', '09:00', '10:00'),
            ('paper', '纸艺馆', 'attraction', '10:20' if edited else '09:45', '11:10'),
            ('meal', '午饭', 'meal', '12:00', '12:30'),
            ('rest', '休息厅坐休', 'rest', '12:30', '13:30')]
    return {'days': [{'date': DAY, 'activities': [
        {'activity_id': key, 'candidate_id': key, 'name': name, 'category': category,
         'start': f'{DAY}T{start}', 'end': f'{DAY}T{end}'}
        for key, name, category, start, end in rows
    ]}]}


def post_turn(client, harness, store, session_id, parent, reply, *, edited=False, retain_reply=True):
    view = client.get(f'/sessions/{session_id}').raise_for_status().json()
    model = FixedPlanner(plan(edited), parent, reply)
    harness.runtime = Harness.from_model(store, model, today=date(2026, 12, 4)).runtime
    route, message = ('intake', INITIAL) if parent is None else ('pace', REVISION)
    view = client.post(f'/sessions/{session_id}/{route}', json={
        'revision': view['revision'], 'message': message,
    }).raise_for_status().json()
    run = view['run']
    version, = [row for row in view['versions'] if row.get('run_id') == run['run_id']]
    if run['status'] != 'completed' or version['parent'] != parent or view.get('agent_reply') != reply:
        raise ValueError('Synthetic HTTP run did not commit the intended version and reply')
    turn = SavedTurn(session_id, run['run_id'], version['number'], view['revision'])
    receipt = {**asdict(turn), 'text': view['agent_reply']} if retain_reply else None
    return turn, receipt


def extract(reader, turn, receipt, *, edited):
    """Project only the declared synthetic itinerary and an exact HTTP reply receipt."""
    with reader.connect() as conn:
        run = conn.execute('SELECT session_id,event_id,status,payload FROM agent_runs WHERE run_id=?',
                           (turn.run_id,)).fetchone()
        if run is None or (run[0], run[2], json_object(run[3]).get('revision')) != (
                turn.session_id, 'completed', turn.revision):
            raise ValueError('Synthetic run or response revision mismatch')
        event = conn.execute('SELECT payload FROM agent_events WHERE session_id=? AND event_id=? AND run_id=?',
                             (turn.session_id, run[1], turn.run_id)).fetchone()
        state = conn.execute('SELECT payload FROM sessions WHERE session_id=?', (turn.session_id,)).fetchone()
    if event is None or state is None:
        raise ValueError('Synthetic run evidence is missing')
    event_data = json_object(event[0])
    message = (event_data.get('payload') or {}).get('message')
    expected_event = ('pace', REVISION) if turn.version == 2 else ('intake', INITIAL)
    if (event_data.get('type'), message) != expected_event:
        raise ValueError('Request is outside the fixed synthetic fixture')
    candidates = [row for row in json_object(state[0]).get('versions', [])
                  if row.get('number') == turn.version and row.get('run_id') == turn.run_id]
    if len(candidates) != 1 or candidates[0].get('parent') != (1 if turn.version == 2 else None):
        raise ValueError('Requested version was not saved by the specified run')
    saved = candidates[0]['result']
    if saved.get('days') != plan(edited)['days']:
        raise ValueError('Saved plan is outside the fixed synthetic fixture')
    if receipt is not None:
        if any(receipt.get(key) != value for key, value in asdict(turn).items()):
            raise ValueError('Reply receipt belongs to a different run or version')
        reply = receipt.get('text')
        if reply != (RATIONALE if turn.version == 1 else LIST_REPLY):
            raise ValueError('Reply is outside the fixed synthetic fixture')
    else:
        reply = MISSING_REPLY_TEXT
    day, = saved['days']
    intervals = '；'.join(
        f'{a["start"][-5:]}–{a["end"][-5:]} {a["name"]}' for a in day['activities']
    )
    evidence = [Evidence(id='E1', text=message), Evidence(id='E2', text=f'完整合成日程 {DAY}：{intervals}。'),
                Evidence(id='E3', text=reply)]
    anchors = {
        'E1': {'table': 'agent_events', 'event_id': run[1], 'field': 'payload.message'},
        'E2': {'table': 'sessions', 'version': turn.version, 'field': 'result.days'},
        'E3': {'source': 'HTTP response receipt' if receipt is not None else 'missing same-run receipt',
               'run_id': turn.run_id, 'version': turn.version, 'revision': turn.revision},
    }
    return evidence, anchors


class FixtureReviewer:
    endpoint = 'https://synthetic.invalid'

    def __init__(self, model, failure=None):
        self.model = model
        self.failure = failure
        self.calls = 0

    def __call__(self, prompt, timeout):
        self.calls += 1
        if self.failure == 'timeout':
            raise subprocess.TimeoutExpired('synthetic fixture', timeout)
        if self.failure == 'invalid_output':
            return '{'
        case = prompt.split('## 样本 ', 1)[1].splitlines()[0]
        row = json.loads(fixture_output(case, ['E1', 'E2', 'E3']))
        reason = row['cases'][0]['reasoning_and_tradeoffs']
        reason['evidence_ids'] = ['E3']
        if MISSING_REPLY_TEXT in prompt:
            reason.update(status='insufficient', score=None, evidence_ids=['E3'], missing=['最终回复'])
        elif LIST_REPLY in prompt:
            reason.update(score=1, evidence_ids=['E3'])
        return json.dumps(row, ensure_ascii=False)


def review(db, turn, evidence, reviewer, *, supplement=REVIEW_BOUNDARY, prompt_version=PROMPT_VERSION,
           retry_failed=False):
    # Local join uses the run/version-derived identifier. The raw IDs stay outside the prompt.
    case_id = 'trip-' + sha256(f'{turn.run_id}/{turn.version}'.encode()).hexdigest()[:16]
    material = json.dumps([item.model_dump() for item in evidence], sort_keys=True, ensure_ascii=False)
    digest = sha256(material.encode()).hexdigest()
    outcome = _review_evidence(db, case_id, evidence, backend=API_BACKEND, timeout=45, max_attempts=1,
                               reviewer=reviewer, supplement=supplement, prompt_version=prompt_version,
                               retry_failed=retry_failed)
    with ledger(db) as conn:
        job = conn.execute('''SELECT id, result, evidence_sha256, input_sha256 FROM subjective_review_jobs
            WHERE case_id=? AND model=? AND evidence_sha256=? AND prompt_version=?''',
                           (case_id, reviewer.model, digest, prompt_version)).fetchone()
        attempts = [dict(row) for row in conn.execute('''SELECT a.number, a.started_at, a.finished_at, a.error,
            p.details AS audit FROM subjective_review_attempts a
            LEFT JOIN subjective_review_output_policy p ON p.job_id=a.job_id AND p.attempt_number=a.number
            WHERE a.job_id=? ORDER BY a.number''', (job['id'],))]
        validation = []
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name='subjective_review_validation'").fetchone():
            validation = [dict(row) for row in conn.execute(
                'SELECT attempt_number, details FROM subjective_review_validation WHERE job_id=?', (job['id'],))]
    return {'outcome': outcome, 'job_id': job['id'], 'model': reviewer.model, 'attempts': attempts,
            'validation': validation, 'evidence_sha256': digest, 'input_sha256': job['input_sha256'],
            'result': json.loads(job['result']) if job['result'] else None}


def rule_metric_snapshot(db, run_id):
    with ledger(db) as conn:
        rules = [dict(row) for row in conn.execute('''SELECT s.rule, s.rule_version, s.status, s.reason, s.evidence
          FROM score_heads h JOIN scores s ON h.score_id=s.id
          WHERE h.run_id=? AND h.deployment=? ORDER BY s.rule''', (run_id, DEPLOYMENT))]
        metric = conn.execute('''SELECT m.version, m.payload FROM metric_heads h
          JOIN run_metrics m ON h.metric_id=m.id WHERE h.run_id=? AND h.deployment=?''',
                              (run_id, DEPLOYMENT)).fetchone()
    if len(rules) != len(RULE_VERSIONS) or metric is None:
        raise ValueError('Rule or metric evidence was not recorded')
    return {'rules': [{**row, 'evidence': json.loads(row['evidence'])} for row in rules],
            'metric_version': metric['version'], 'metrics': json.loads(metric['payload'])}


def record_run(reader, db, turn):
    facts = reader.snapshot(turn.run_id, 0, 0, time())
    if facts is None or [item['number'] for item in facts['versions']] != [turn.version]:
        raise ValueError('No unique same-run version in rule/metric facts')
    with ledger(db, reader.path) as conn:
        added = record_scores(conn, DEPLOYMENT, facts, time())
    return added


def receipt_path(folder, turn):
    return folder / 'http-replies' / f'{turn.run_id}-v{turn.version}.json'


def load_receipt(folder, turn):
    path = receipt_path(folder, turn)
    return json.loads(path.read_bytes()) if path.exists() else None


def run_experiment(folder, reviewer):
    source, db = folder/'business.db', folder/'evaluation.db'
    store = MultiUserStore(source, capture_evaluation_facts=True)
    auth = AccountAuth(store)
    auth.create_account('three-layer-fixture', 'local synthetic test password')
    config = MultiUserConfig('local', ORIGIN, '127.0.0.1', 8000, (), source, 'synthetic')
    harness = Harness.from_model(store, FixedPlanner(plan(False), None, RATIONALE))
    app = create_multi_user_app(auth, config, harness=harness)
    reader = RunReader(source)
    results = {}
    (folder/'http-replies').mkdir(mode=0o700)
    with TestClient(app, base_url=ORIGIN, client=('127.0.0.1', 1234), headers={'Origin': ORIGIN}) as client:
        client.post('/auth/login', json={'login_name': 'three-layer-fixture',
                                        'password': 'local synthetic test password'}).raise_for_status()
        session = client.post('/sessions', json={}).raise_for_status().json()['session_id']
        v1, early = post_turn(client, harness, store, session, None, RATIONALE)
        write_json(receipt_path(folder, v1), early)
        before = extract(reader, v1, load_receipt(folder, v1), edited=False)
        v1_added = record_run(reader, db, v1)
        results['v1'] = review(db, v1, before[0], reviewer)
        v2, edited = post_turn(client, harness, store, session, 1, LIST_REPLY, edited=True)
        write_json(receipt_path(folder, v2), edited)
        missing_session = client.post('/sessions', json={}).raise_for_status().json()['session_id']
        empty, _ = post_turn(client, harness, store, missing_session, None, LIST_REPLY,
                             edited=True, retain_reply=False)
        evidence_map = {'v1': (v1, *extract(reader, v1, load_receipt(folder, v1), edited=False)),
                        'v2_list': (v2, *extract(reader, v2, load_receipt(folder, v2), edited=True)),
                        'missing_reply': (empty, *extract(reader, empty, load_receipt(folder, empty), edited=True))}
        if evidence_map['v1'][1:] != before:
            raise ValueError('V2 changed the evidence attributed to V1')
        rule_inserts = {}
        for name, (turn, evidence, anchors) in evidence_map.items():
            rule_inserts[name] = (record_run(reader, db, turn), record_run(reader, db, turn))
            if name not in results:
                results[name] = review(db, turn, evidence, reviewer)
            results[name]['rerun'] = review(db, turn, evidence, reviewer)
            results[name].update(turn=asdict(turn), evidence=[item.model_dump() for item in evidence],
                                 anchors=anchors, **rule_metric_snapshot(db, turn.run_id))
        prior = rule_metric_snapshot(db, v2.run_id)
        failures = {kind: review(db, v2, evidence_map['v2_list'][1], FixtureReviewer('fixture-' + kind, kind))
                    for kind in ('timeout', 'invalid_output')}
        after = client.get(f'/sessions/{session}').raise_for_status().json()
        latest = [(row['number'], row['parent'], row['run_id']) for row in after['versions']]
    by_rule = {name:{row['rule']: row['status'] for row in results[name]['rules']} for name in results}
    checks = {
        'v1_v2_available_after_failure': latest == [(1, None, v1.run_id), (2, 1, v2.run_id)],
        'rules_and_metrics_available_after_failure': rule_metric_snapshot(db, v2.run_id) == prior,
        'failure_outcomes': all(row['outcome'] == key and row['result'] is None for key, row in failures.items()),
        'overlap_rule_hit_then_pass': (by_rule['v1']['independent_activity_overlap'],
                                      by_rule['v2_list']['independent_activity_overlap']) == ('hit', 'pass'),
        'v1_still_same_evidence': results['v1']['evidence_sha256'] == results['v1']['rerun']['evidence_sha256'],
        'rules_deduplicated': v1_added == len(RULE_VERSIONS) and rule_inserts == {
            'v1': (0, 0), 'v2_list': (len(RULE_VERSIONS), 0), 'missing_reply': (len(RULE_VERSIONS), 0),
        },
    }
    for name, row in results.items():
        rating = row['result'] or {}
        rerun = row['rerun']
        checks[name + '_deduplicated'] = (row['job_id'] == rerun['job_id'] and rerun['outcome'] == 'cached'
                                          and len(rerun['attempts']) == 1)
        checks[name + '_pace_scored'] = rating.get('pace', {}).get('status') == 'scored'
        reason = rating.get('reasoning_and_tradeoffs', {})
        checks[name + '_same_reply_cited'] = 'E3' in reason.get('evidence_ids', [])
        if name == 'missing_reply':
            checks[name + '_reason_insufficient'] = reason.get('status') == 'insufficient'
        elif name == 'v2_list':
            checks[name + '_reason_low'] = reason.get('score') == 1
        else:
            checks[name + '_reason_scored'] = reason.get('status') == 'scored'
    return {'planner': FixedPlanner.model, 'review_model': reviewer.model, 'review_prompt': 'v2 strict',
            'cases': results, 'fixture_failures': failures, 'checks': checks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', required=True, type=Path, help='A new directory for synthetic artifacts')
    parser.add_argument('--api-endpoint', help='Exact already-approved endpoint for the live synthetic review')
    args = parser.parse_args()
    reviewer = FixtureReviewer('synthetic-fixture-review')
    if args.api_endpoint:
        from dotenv import load_dotenv

        load_dotenv(Path(__file__).resolve().parents[2] / '.env', override=False)
        reviewer = AnthropicReviewer(endpoint=os.getenv('ANTHROPIC_BASE_URL', ''),
                                     approved_endpoint=args.api_endpoint, api_key=os.getenv('LLM_API_KEY', ''),
                                     model='glm-5.3')
    args.output_dir.mkdir(mode=0o700, parents=False, exist_ok=False)
    report = run_experiment(args.output_dir, reviewer)
    write_json(args.output_dir/'acceptance.json', report)
    print(json.dumps(report['checks']))
    return 0 if all(report['checks'].values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())
