"""Offline rescoring of retained traces, never substituting current fixture replies."""
import argparse
from dataclasses import replace
from collections import Counter
import json
from pathlib import Path

from .catalog import load_catalog
from .applicability import interaction_checks, link_turns, scenario_blocked
from .checks import check_turn, annotate_failures, root_categories, tool_data
from .fixtures import Fixtures


def rescored_outcome(old, trace, checks, expected_turns):
    """Rescoring changes assertions, never historical execution or replay facts."""
    scenes = trace.get('turns', [])
    failed = next((scene for scene in scenes if scene.get('error_type')), None)
    if failed:
        if 'Model' in failed['error_type']:
            statuses = trace.get('model_http_statuses', old.get('model_http_statuses', []))
            return 'model_rate_limited' if statuses and statuses[-1] == 429 else 'model_failure'
        return 'runtime_failure'
    if old.get('outcome') in {'execution_failure', 'runtime_failure', 'model_failure', 'model_rate_limited'}:
        return old['outcome']
    if any(call.get('status') == 'unmatched' for scene in scenes for call in scene.get('replay', [])):
        return 'replay_failure'
    if any(row['rule'] == 'tool_result_protocol' and not row['pass'] for row in checks):
        return 'tool_protocol_failure'
    if scenario_blocked(checks):
        return 'scenario_blocked'
    if len(scenes) != expected_turns or any(not row['pass'] for row in checks):
        return 'quality_failure'
    return 'pass'


def rescore(source, output):
    output.mkdir(parents=True, exist_ok=False)
    catalog = load_catalog()
    reports = []
    for path in sorted(source.glob('*-r*.json')):
        old = json.loads(path.read_text())
        if 'case_id' not in old:
            continue
        case = catalog[old['case_id']]
        trace_path = source / 'traces' / path.name
        if not trace_path.exists():
            reports.append({'case_id': case.id, 'old_outcome': old['outcome'],
                            'new_outcome': 'not_rescored', 'reason': 'trace_not_retained'})
            continue
        trace = json.loads(trace_path.read_text())
        if any('status' not in scene for scene in trace.get('turns', [])):
            reports.append({'case_id': case.id, 'old_outcome': old['outcome'],
                            'new_outcome': old['outcome'], 'requires_rerun': True,
                            'reason': 'incomplete_execution_trace', 'error_type': old.get('error_type')})
            continue
        evidence = {}
        prior_tools = []
        prior_messages = []
        checks = []
        turns = []
        for turn, scene in zip(case.turns(), trace['turns']):
            if scene.get('status') == 'blocked':
                current = scene['checks']
                for row in current:
                    details = row.get('details', {})
                    if (row['rule'] == 'selection_binding' and details.get('waiting_type') == 'candidates'
                            and details.get('missing_names') and not details.get('ambiguous_candidates')):
                        details['classification'] = 'scenario_precondition'
            else:
                turn = replace(turn, message=scene.get('input', {}).get('message', turn.message))
                tools = [(row, row.get('result') or {}) for row in scene.get('tools', [])]
                evidence.update({ref['id']: ref for _, result in tools
                                 for ref in tool_data(result).get('evidence', []) if ref.get('id')})
                view = {'run': {'status': scene['status'], 'error_type': scene.get('error_type')},
                        'agent_reply': scene.get('reply', ''), 'waiting': scene.get('waiting'),
                        'candidates': scene['state_after'].get('candidates') or []}
                current, _ = check_turn(case, turn, view, {k: (v if v is not None else ([] if k in {'versions', 'selected', 'candidates'} else {})) for k, v in scene['state_after'].items()},
                    scene['state_before'].get('versions') or [], tools, scene.get('replay', []),
                    {key: value['venues'] for key, value in Fixtures(case).notes.items()}, evidence, prior_tools=prior_tools, prior_messages=prior_messages)
                prior_tools.extend(tools)
                prior_messages.append(turn.message)
            checks.extend(current)
            turns.append({'action': turn.action, 'checks': current})
        link_turns(turns)
        interaction = trace.get('interaction') or old.get('interaction')
        if interaction:
            checks.extend(interaction_checks(case, interaction, checks))
        else:
            checks.extend(row for row in old.get('checks', []) if row['rule'].startswith('interaction_limits.'))
        replay = any(row.get('status') == 'unmatched' for scene in trace['turns'] for row in scene.get('replay', []))
        outcome = rescored_outcome(old, trace, checks, len(case.turns()))
        annotate_failures(checks)
        report = {'case_id': case.id, 'old_outcome': old['outcome'], 'new_outcome': outcome,
                  'source_report': str(path.resolve()), 'source_trace': str(trace_path.resolve()),
                  'repeat': old.get('repeat'), 'trace_id': trace.get('trace_id'),
                  'requires_rerun': replay, 'checks': checks, 'turns': turns,
                  'root_causes': root_categories(checks)}
        (output / path.name).write_text(json.dumps(report, ensure_ascii=False, indent=2))
        reports.append(report)
    summary = {'source': str(source.resolve()), 'old': dict(Counter(r['old_outcome'] for r in reports)),
               'new': dict(Counter(r['new_outcome'] for r in reports)),
               'root_causes_by_case': dict(Counter(rule for r in reports for rule in r.get('root_causes', []))),
               'requires_rerun': [r['case_id'] for r in reports if r.get('requires_rerun')],
               'cases': [{k: v for k, v in r.items() if k not in {'checks', 'turns'}} for r in reports]}
    (output / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    print(json.dumps(rescore(args.source, args.output), ensure_ascii=False))
