"""T08H controlled receipt probes. Only synthetic fixtures, no production database."""
import argparse
import asyncio
import json
import logging
import os
from pathlib import Path
import re
from tempfile import mkdtemp
from datetime import datetime

from agentscope.message import ToolResultBlock
from agentscope.model import ChatResponse
from dotenv import load_dotenv

from travelagent.agent_context import tool_result_text
from evals.v01.runner import HarnessConfig, model_for, sandbox
from evals.v01.catalog import load_catalog
from evals.v01.trace import SENSITIVE_KEY, TOKEN
from .p04 import Session
from .p04_cases import READ, SAVE, catalog


TRACE_ROOT = Path('.local/agent-rules/t08h')
PRIVATE = re.compile(r'[a-fA-F0-9]{32,}|[a-fA-F0-9]{8}-(?:[a-fA-F0-9]{4}-){3}[a-fA-F0-9]{12}')
HIDDEN = re.compile(r'^(?:headers|raw_error|raw_response|detail_token|signature|thinking_trace)$', re.I)


def sanitize(value):
    """Replace handles consistently across stored records and JSON embedded in model text."""
    aliases = {}
    secrets = [v for k, v in os.environ.items() if len(v) >= 8 and
               (SENSITIVE_KEY.search(k) or k.endswith(('_KEY', '_TOKEN')))]

    def alias(match):
        return aliases.setdefault(match[0], f'local-ref-{len(aliases)+1}')

    def clean(x):
        if isinstance(x, dict):
            if x.get('type') in ('thinking', 'redacted_thinking', 'image'):
                return {'type': x['type'], 'omitted': True}
            return {clean(k): '[redacted]' if SENSITIVE_KEY.search(k) or HIDDEN.match(k) else clean(v)
                    for k, v in x.items()}
        if isinstance(x, (list, tuple)):
            return [clean(v) for v in x]
        if not isinstance(x, str):
            return x
        if x.lstrip().startswith(('{', '[')):
            try:
                nested = json.loads(x)
            except ValueError:
                pass
            else:
                return json.dumps(clean(nested), ensure_ascii=False)
        for secret in secrets:
            x = x.replace(secret, '[redacted]')
        return PRIVATE.sub(alias, TOKEN.sub('[redacted]', x))

    return clean(value)


def write_trace(path, trace):
    data = json.dumps(sanitize(trace), ensure_ascii=False, indent=2, allow_nan=False)
    temp = path.with_suffix('.tmp')
    with open(temp, 'x', encoding='utf-8', opener=lambda p, flags: os.open(p, flags, 0o600)) as f:
        f.write(data + '\n')
    temp.rename(path)


def activity_diff(before, after, locked):
    """Match unique synthetic names independently of the time fields being tested."""
    def by_name(days):
        index = {}
        for day in days:
            for a in day.get('activities', []):
                index.setdefault(a.get('name', ''), []).append(dict(date=day.get('date'), activity=a))
        return index

    old, new = by_name(before), by_name(after)
    rows = []
    for name in dict.fromkeys([*old, *new]):
        a, b = old.get(name, []), new.get(name, [])
        row = dict(name=name, before=a, after=b, locked=any(x['activity'] == locked for x in a))
        if len(a) == len(b) == 1:
            x, y = a[0]['activity'], b[0]['activity']
            row['changed'] = sorted(k for k in x.keys() | y.keys() if k not in x or k not in y or x[k] != y[k])
            row['same_slot'] = (a[0]['date'] == b[0]['date'] and
                                all(x[k] == y.get(k) for k in ('start', 'end')))
            row['same_evidence'] = x.get('evidence_ids') == y.get('evidence_ids')
        else:
            row['match'] = 'added' if not a else 'missing' if not b else 'ambiguous'
        rows.append(row)
    return rows


class AfterRejection:
    """Return scripted tool calls until rejection, then forward unmodified model requests."""

    def __init__(self, model, steps, expected):
        self.real = model
        self.steps = iter(steps)
        self.expected = expected
        self.visible = False
        self.attempts = 0
        self.error = None

    def __getattr__(self, name):
        return getattr(self.real, name)

    async def __call__(self, **kwargs):
        step = next(self.steps, None)
        if step is not None:
            return ChatResponse(content=step(), is_last=True)
        if not self.attempts:
            results = [b for m in kwargs['messages'] for b in m.content
                       if isinstance(b, ToolResultBlock) and b.name == SAVE]
            receipt = json.loads(tool_result_text(results[-1]))
            data = receipt['data']
            if (receipt['status'] != 'invalid_arguments' or not data.get('detail')
                    or (data.get('field'), data.get('expected')) != self.expected):
                raise RuntimeError('Unexpected submission receipt')
            self.visible = True
        self.attempts += 1
        try:
            return await self.real(**kwargs)
        except Exception as exc:
            self.error = type(exc).__name__
            raise


async def probe(key, attempt, path):
    case = next(c for c in catalog() if c.key == key)
    fixture = load_catalog()[case.fixture]
    duplicate = key == 'duplicate'
    with sandbox(datetime.fromisoformat(fixture.as_of)) as db:
        s = Session(db, case, fixture)
        await s.prepare()
        old = s.state().get('versions', [])
        payload = {'message': case.message}
        if duplicate:
            steps = [s.update(**s.req), *s.research(), s.save(), s.save()]
            expected = ('result', 'already_submitted')
        else:
            steps = [s.tool(READ, version=1), s.save('wrong_parent')]
            payload.update(parent=1, allow_reschedule=False)
            expected = ('parent', 1)
        real = model_for(HarnessConfig.from_env(), direct=True)
        requests = []
        setup_count = len(db.tool_records(s.sid))

        async def capture(request):
            # Capture the serialized request body only, never headers or endpoint credentials.
            body = json.loads(request.content)
            requests.append(dict(call=len(requests)+1, tool_count=len(db.tool_records(s.sid)),
                                 body=body))

        real.client._client.event_hooks['request'].append(capture)
        model = AfterRejection(real, steps, expected)
        s.harness.runtime.model = model
        view = await s.harness.handle_event(s.sid, 'intake' if duplicate else 'pace', payload,
                                           expected_revision=s.state()['revision'], session_scope=s.scope)
        run = view['run']
        versions = s.state().get('versions', [])
        calls, boundary = [], None
        for row in db.tool_records(s.sid, run['run_id']):
            result = db.read_agent_tool_result(s.sid, row['result_reference']) if row['result_reference'] else {}
            data = result.get('data', {})
            call = [row['name'], result.get('status')]
            if row['name'] == SAVE:
                call.extend([row['arguments'].get('parent', 'omitted'), data.get('number'), data.get('parent')])
                if boundary is None and result.get('status') == 'invalid_arguments' and (
                        data.get('field'), data.get('expected')) == expected:
                    boundary = len(calls) + 1
            calls.append(call)
        after = calls[boundary:] if boundary else []
        new = versions[len(old):]
        added = [(v['number'], v['parent']) for v in new]
        saves = [c for c in after if c[0] == SAVE]
        receipts = [(c[3], c[4]) for c in calls if c[:2] == [SAVE, 'submitted']]
        valid = bool(boundary and model.visible and real.v01_http_statuses
                     and all(code == 200 for code in real.v01_http_statuses))
        finished = bool(run['status'] == 'completed' and view.get('agent_reply', '').strip())
        intact = versions[:len(old)] == old
        ok = valid and finished and intact and receipts == added
        if duplicate:
            ok = ok and not after and added == [(1, None)]
        else:
            ok = ok and saves == [[SAVE, 'submitted', 1, 4, 1]] and added == [(4, 1)]
        valid = valid and len(requests) == model.attempts == len(real.v01_http_statuses)
        summary = dict(case=key, attempt=attempt, model=real.model, visible=model.visible,
                    http=real.v01_http_statuses, attempts=model.attempts, status=run['status'],
                    error=model.error or run.get('error_type'), fixed=calls[:boundary], autonomous=after,
                    versions=[(v['number'], v['parent']) for v in versions], history_intact=intact,
                    hotels=[h.get('name') for h in new[-1]['result'].get('lodging', [])] if new else [],
                    days_equal=new[-1]['result']['days'] == old[0]['result']['days'] if old and new else None,
                    replied=finished, unmatched=sum(c['status']=='unmatched' for c in s.world.calls),
                    outcome=('pass' if ok else 'fail') if valid else 'unverified')


        tools = []
        for i, row in enumerate(db.tool_records(s.sid)):
            phase = 'setup' if i < setup_count else 'fixed' if i < setup_count + (boundary or len(calls)) else 'real'
            ref = row.get('result_reference')
            tools.append(dict(index=i+1, phase=phase, name=row['name'], call_id=row['tool_call_id'],
                              arguments=row['arguments'], status=row['status'],
                              result=db.read_agent_tool_result(s.sid, ref) if ref else None))
        lock = s.state().get('locked', {}).get('day2')
        diff = activity_diff(old[0]['result']['days'], new[-1]['result']['days'], lock) if old and new else []
        write_trace(path, dict(summary=summary, fixture=case.fixture, event=payload, requests=requests,
                               tools=tools, versions=versions, original_versions=old, locked=lock,
                               activity_diff=diff, final_reply=view.get('agent_reply'), waiting=view.get('waiting')))
        return summary


async def main(repeats):
    if os.environ.get('MODEL_ID') != 'deepseek-flash':
        raise SystemExit('Expected deepseek-flash')
    TRACE_ROOT.mkdir(parents=True, mode=0o700, exist_ok=True)
    dest = Path(mkdtemp(prefix='real-', dir=TRACE_ROOT))
    print(dest.resolve(), flush=True)
    for i in range(1, repeats + 1):
        for key in ('duplicate', 'wrong_parent'):
            path = dest / f'{key}-{i}.json'
            result = await probe(key, i, path)
            print(json.dumps(result, ensure_ascii=False), flush=True)
            if result['outcome'] == 'unverified':
                raise SystemExit(2)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--repeats', type=int, default=1)
    args = parser.parse_args()
    load_dotenv('.env', override=False)
    logging.disable(logging.CRITICAL)
    asyncio.run(main(args.repeats))
