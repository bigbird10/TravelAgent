"""Freeze and execute the phase-four attempt ledger with the current implementation."""

import asyncio
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
import json
from multiprocessing import get_context

from travelagent.config import HarnessConfig
from travelagent.main import _agent_model

from .replay import load_case
from .runner import manifest_for, run_case


CASE_IDS = (
    'ordinary-two-day', 'evening-return-missing-fare',
    'tool-timeout-continue', 'locked-activity-lodging',
    'long-revisions', 'long-early-rejection', 'long-waiting-resume',
    'missing-travelers', 'direct-delegation', 'hotel-outside-city', 'weather-partial', 'history-compare',
)


def write_json(path, data):
    # Exclusive creation keeps an existing attempt from being overwritten.
    with path.open('x', encoding='utf-8') as file:
        json.dump(data, file, indent=2, ensure_ascii=False, allow_nan=False)
        file.write('\n')


def _freeze(jobs):
    config = HarnessConfig.from_env()
    model = _agent_model(config)
    attempts, cases = [], {}
    try:
        for case_id in CASE_IDS:
            case = load_case(case_id)
            cases[case_id] = manifest_for(case, 'real', model, config)
            count = 3 if case.spec['group'] == 'long_session' else 1
            for repeat in range(1, count + 1):
                attempts.append({'case_id': case_id, 'repeat': repeat, 'file': f'{case_id}-r{repeat:02}.json'})
    finally:
        asyncio.run(model.client.close())
    return {'schema_version': 1, 'frozen_at_utc': datetime.now(timezone.utc).isoformat(),
            'compression': cases[CASE_IDS[0]]['compression'], 'case_manifests': cases, 'attempts': attempts, 'jobs': jobs,
            'review_policy': {'all_long_sessions': True, 'all_failed_checks': True, 'final_reviewer': 'user'}}


def _attempt(task):
    output, attempt, manifest = task
    case_id = attempt['case_id']
    case = load_case(case_id)
    try:
        report, _ = run_case(case, 'real', frozen_manifest=manifest)
    except Exception as error:
        report = {'schema_version': 1, 'manifest': manifest, 'steps': [],
                  'verdict': {'outcome': 'execution_failure', 'error_type': type(error).__name__,
                              'checks': [], 'review': {'required': True, 'items': []}}}
    report['attempt'] = attempt
    write_json(output / attempt['file'], report)
    verdict = report['verdict']
    summary = {**attempt, 'outcome': verdict['outcome'], 'review_required': verdict['review']['required'],
               'failed_rules': [item['rule'] for item in verdict['checks'] if item['result'] == 'fail']}
    print(f"{case_id} r{attempt['repeat']:02} {verdict['outcome']}", flush=True)
    return summary


def run_baseline(output, jobs):
    if any(output.iterdir()):
        raise ValueError('Baseline output directory must be empty')
    frozen = _freeze(jobs)
    write_json(output / 'manifest.json', frozen)
    tasks = [(output, item, frozen['case_manifests'][item['case_id']]) for item in frozen['attempts']]
    with ProcessPoolExecutor(max_workers=jobs, mp_context=get_context('spawn')) as executor:
        results = list(executor.map(_attempt, tasks))
    summary = {'schema_version': 1, 'planned': len(tasks), 'recorded': len(results),
               'outcomes': dict(Counter(row['outcome'] for row in results)), 'attempts': results,
               'review_pending': sum(row['review_required'] for row in results)}
    write_json(output / 'summary.json', summary)
    return int(any(row['outcome'] != 'pass' for row in results))
