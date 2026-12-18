"""Run v0.1 with fresh in-memory state for every independent attempt."""

import argparse
import asyncio
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
import json
from math import ceil
import os
from pathlib import Path
from statistics import mean
from traceback import extract_tb
from uuid import uuid4

from dotenv import load_dotenv

from travelagent.config import HarnessConfig
from travelagent.runtime import TRAVEL_SYSTEM_PROMPT
from travelagent.tools import PREFERENCE_TOOL_SPECS, TRAVEL_TOOL_SPECS

from .catalog import ROOT, SUITES, load_catalog
from .checks import root_categories
from .runner import run_case
from .trace import redact


def _write(path, data):
    with open(path, 'x', encoding='utf-8', opener=lambda name, flags: os.open(name, flags, 0o600)) as output:
        json.dump(data, output, ensure_ascii=False, indent=2, allow_nan=False)
        output.write('\n')


def percentile(samples, rank):
    return sorted(samples)[ceil(rank * len(samples)) - 1] if samples else None


def summarize(cases, reports, repeats):
    summary = {}
    for subset in (*SUITES, 'all'):
        selected = [case for case in cases if subset in {case.subset, 'all'}]
        ids = {case.id for case in selected}
        rows = [row for row in reports if row['case_id'] in ids]
        passed = Counter(row['case_id'] for row in rows if row['outcome'] == 'pass')
        elapsed = [row['wall_ms'] for row in rows if row.get('wall_ms') is not None]
        observed = [row['interaction'] for row in rows if 'interaction' in row]
        summary[subset] = {
            'cases': len(ids), 'attempts': len(rows), 'passed': sum(passed.values()),
            'pass_rate': sum(passed.values()) / len(rows) if rows else None,
            'passed_every_repeat': sum(passed[identity] == repeats for identity in ids),
            'pass_all_repeats_rate': sum(passed[identity] == repeats for identity in ids) / len(ids) if ids else None,
            'outcomes': dict(Counter(row['outcome'] for row in rows)),
            'root_cause_categories_by_case': dict(Counter(
                category for row in rows for category in set(
                    root_categories(row['checks']) if 'checks' in row
                    else row.get('root_cause_categories', [])))),
            'wall_ms_p50': percentile(elapsed, 0.50), 'wall_ms_p95': percentile(elapsed, 0.95),
            'interaction_samples': len(observed),
            'mean_turns': mean(row['turns'] for row in observed) if observed else None,
            'mean_tool_calls': mean(row['tool_calls'] for row in observed) if observed else None,
            'tokens': {key: {'known_total': sum(known) if known else None, 'attempts_with_value': len(known)}
                       for key in ('input_tokens', 'output_tokens')
                       for known in [[row['tokens'][key] for row in rows if row.get('tokens', {}).get(key) is not None]]},
            'pending_reviews': sum(turn.get('review', {}).get('status') == 'pending'
                                   for row in rows for turn in row.get('turns', []) if turn.get('review')),
        }
    return summary


async def run_batch(cases, args, config):
    semaphore = asyncio.Semaphore(args.jobs)
    trace_dir = args.output / 'traces'
    trace_dir.mkdir(mode=0o700)

    async def run_one(case, number):
        async with semaphore:
            trace = {'trace_id': uuid4().hex, 'case_id': case.id, 'attempt': number, 'attempts': args.repeats,
                     'started_at': datetime.now(timezone.utc).isoformat(), 'model_mode': args.model,
                     'manifest': '../manifest.json', 'turns': []}
            try:
                report = await run_case(case, args.model, config=config, direct=args.direct_model, trace=trace)
            except Exception as error:
                location = extract_tb(error.__traceback__)[-1]
                report = {'case_id': case.id, 'subset': case.subset, 'outcome': 'execution_failure',
                          'error_type': type(error).__name__, 'error_location': {
                              'file': Path(location.filename).name, 'function': location.name, 'line': location.lineno},
                          }
            report['repeat'] = number
            report['trace_id'] = trace['trace_id']
            trace.update(outcome=report['outcome'], finished_at=datetime.now(timezone.utc).isoformat())
            if 'error_type' in report:
                trace.update(error_type=report['error_type'], error_location=report['error_location'])
            _write(trace_dir / f'{case.id}-r{number}.json', redact(trace))
            _write(args.output / f'{case.id}-r{number}.json', redact(report))
            print(case.id, f"r{number}", report['outcome'], flush=True)
            return report
    reports = await asyncio.gather(*(run_one(case, number) for number in range(1, args.repeats + 1) for case in cases))
    failed_cases = {row['case_id'] for row in reports if row['outcome'] != 'pass'}
    trace_index = {}
    for row in reports:
        stem = f"{row['case_id']}-r{row['repeat']}.json"
        path = trace_dir / stem
        keep = args.trace_retention == 'all' or row['case_id'] in failed_cases
        trace_index[row['trace_id']] = {'report': stem, 'trace': f'traces/{stem}' if keep else None}
        if not keep:
            path.unlink()
    _write(args.output / 'trace-index.json', trace_index)
    return reports


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', choices=('fixed', 'real'), default='real')
    parser.add_argument('--suite', choices=SUITES, action='append')
    parser.add_argument('--case', action='append')
    parser.add_argument('--repeats', type=int, default=3)
    parser.add_argument('--jobs', type=int, default=4)
    parser.add_argument('--direct-model', action='store_true', help='Use the configured HTTPS model endpoint without environment proxies.')
    parser.add_argument('--trace-retention', choices=('failed-cases', 'all'), default='failed-cases',
                        help='Retain complete traces for every attempt of any failed case, or retain all traces.')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not 1 <= args.repeats <= 10 or not 1 <= args.jobs <= 12:
        parser.error('--repeats must be 1–10 and --jobs 1–12')
    if args.direct_model and args.model != 'real':
        parser.error('--direct-model requires --model real')
    catalog = load_catalog()
    if unknown := set(args.case or ()) - catalog.keys():
        parser.error(f'Unknown case IDs: {", ".join(sorted(unknown))}')
    cases = [case for case in catalog.values() if (not args.suite or case.subset in args.suite) and
             (not args.case or case.id in args.case)]
    args.output.mkdir(mode=0o700, parents=True, exist_ok=True)
    if any(args.output.iterdir()):
        parser.error('Use an empty output directory')
    if args.model == 'real':
        load_dotenv(Path.cwd() / '.env', override=False)
    config = HarnessConfig.from_env() if args.model == 'real' else HarnessConfig()
    files = [*sorted((ROOT / 'cases').glob('*.json')), *sorted((ROOT / 'fixtures').glob('*.json'))]
    _write(args.output / 'manifest.json', {
        'dataset_version': '0.1.1', 'model_mode': args.model, 'repeats': args.repeats, 'jobs': args.jobs,
        'model': os.getenv('MODEL_ID') if args.model == 'real' else 'v01-fixed-control',
        'execution_config': asdict(config),
        'trace_schema_version': 1, 'trace_retention': args.trace_retention,
        'cases': {subset: [case.id for case in cases if case.subset == subset] for subset in SUITES},
        'dataset_sha256': sha256(b'\0'.join(path.read_bytes() for path in files)).hexdigest(),
        'evaluation_code_sha256': sha256(b'\0'.join(path.read_bytes() for path in sorted(ROOT.glob('*.py')))).hexdigest(),
        'prompt_sha256': sha256(TRAVEL_SYSTEM_PROMPT.encode()).hexdigest(),
        'tool_schema_sha256': sha256(json.dumps({**TRAVEL_TOOL_SPECS, **PREFERENCE_TOOL_SPECS},
                                              sort_keys=True).encode()).hexdigest(),
    })
    reports = asyncio.run(run_batch(cases, args, config))
    summary = summarize(cases, reports, args.repeats)
    _write(args.output / 'summary.json', {'repeats': args.repeats, 'model_mode': args.model, 'subsets': summary})
    return int(any(row['outcome'] != 'pass' for row in reports))


if __name__ == '__main__':
    raise SystemExit(main())
