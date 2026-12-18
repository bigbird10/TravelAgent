"""Run TravelAgent evaluation suites from the repository root."""

import argparse
import json
from pathlib import Path
import sys

from evals.suites import SUITES, TRIGGERS

from .baseline import CASE_IDS, run_baseline, write_json
from .replay import load_case
from .runner import run_case


STARTER_CASES = ('ordinary-two-day', 'evening-return-missing-fare')
EVALUATION_CASES = (*CASE_IDS, 'context-pressure', 'hotel-same-name-clarification',
                    'zigong-flight-city-scope', 'zigong-flight-airport-scope', 'same-turn-long-notes',
                    'shenyang-dalian-family-compare', 'external-note-instruction',
                    'external-note-itinerary', 'venue-evidence-conflict', 'venue-evidence-different-date',
                    'hard-budget-no-match', 'hard-budget-exact-limit',
                    'nanning-hotel-brand-preference', 'nanning-hotel-chain-budget')
BADCASE_CASES = ('ningbo-daily-attraction-gap', 'zhoushan-preference-stops-intake', 'nanning-multiday-discovery',
                 'nanning-candidate-granularity', 'nanning-hotel-branch-quote', 'nanning-group-flight-status')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', choices=('fixed', 'real'), help='Defaults to real for --trigger and fixed otherwise.')
    suite_cases = tuple(case for cases in SUITES.values() for case in cases)
    catalog = tuple(dict.fromkeys((*EVALUATION_CASES, *BADCASE_CASES, *suite_cases)))
    parser.add_argument('--case', action='append', choices=catalog)
    parser.add_argument('--suite', action='append', choices=SUITES, help='Run a named evaluation subset. Repeat to combine subsets.')
    parser.add_argument('--trigger', action='append', choices=TRIGGERS, help='Run the subsets required for a change or scheduled batch.')
    parser.add_argument('--all', action='store_true', help='Run all baseline and extension cases once.')
    parser.add_argument('--badcases', action='store_true', help='Run the registered bad-case evaluation set.')
    parser.add_argument('--baseline', action='store_true', help='Freeze and run the 18 real-model baseline attempts.')
    parser.add_argument('--jobs', type=int, default=3, help='Independent worker processes for --baseline.')
    parser.add_argument('--output', type=Path, required=True, help='Directory for one JSON report per case.')
    parser.add_argument('--retain-run-db', action='store_true',
                        help='Retain a private SQLite snapshot and run mapping for each new controlled replay.')
    parser.add_argument('--diagnose', action='store_true', help='Show unmatched synthetic scopes on local stderr.')
    args = parser.parse_args()
    args.model = args.model or ('real' if args.trigger else 'fixed')
    suites = tuple(dict.fromkeys([*(args.suite or ()), *(
        suite for trigger in args.trigger or () for suite in TRIGGERS[trigger])]))
    if suites and (args.case or args.all or args.badcases or args.baseline):
        parser.error('--suite and --trigger cannot be combined with --case, --all, --badcases or --baseline')
    if args.badcases and (args.case or args.all or args.baseline):
        parser.error('--badcases cannot be combined with --case, --all, or --baseline')
    if args.baseline and (args.model != 'real' or args.case or args.all or not 1 <= args.jobs <= 4):
        parser.error('--baseline requires --model real, no case selection, and --jobs between 1 and 4')
    if args.baseline and args.retain_run_db:
        parser.error('--retain-run-db is only available for non-baseline runs')
    if args.model == 'real':
        from dotenv import load_dotenv
        load_dotenv(Path.cwd() / '.env', override=False)
    args.output.mkdir(parents=True, exist_ok=True)
    if args.baseline:
        return run_baseline(args.output, args.jobs)
    selected = tuple(dict.fromkeys(args.case or (
        tuple(case for suite in suites for case in SUITES[suite]) if suites else
        BADCASE_CASES if args.badcases else EVALUATION_CASES if args.all else STARTER_CASES)))
    retained = {case_id: args.output / f'{case_id}.db' for case_id in selected} if args.retain_run_db else {}
    outputs = [*(args.output / f'{case_id}.json' for case_id in selected), *retained.values()]
    suite_manifest = args.output / 'suite-manifest.json'
    if suites:
        outputs.append(suite_manifest)
    if any(path.exists() or path.is_symlink() for path in outputs):
        parser.error('Selected case output already exists. Choose a new output directory.')
    if suites:
        write_json(suite_manifest, {'schema_version': 1, 'model_mode': args.model, 'triggers': args.trigger or [],
                                    'suites': {suite: SUITES[suite] for suite in suites}})
    failed = False
    for case_id in selected:
        case = load_case(case_id)
        report, diagnostics = run_case(case, args.model, snapshot_path=retained.get(case_id))
        path = args.output / f'{case_id}.json'
        write_json(path, report)
        verdict = report['verdict']
        print(f"{case_id} {verdict['outcome']} {path}")
        if verdict['outcome'] != 'pass':
            failed = True
            print('  failed checks: ' + ', '.join(item['rule'] for item in verdict['checks']
                                                    if item['result'] == 'fail'))
        if args.diagnose:
            for entry in diagnostics:
                scope = {k: v for k, v in entry['arguments'].items() if k != 'xsec_token'}
                print(json.dumps({**entry, 'arguments': scope}, ensure_ascii=False), file=sys.stderr)
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())
