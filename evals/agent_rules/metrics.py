"""T04 sidecar. Only emit counters, dataset keys and ordinal goal IDs."""
import argparse
from collections import Counter, defaultdict
import csv
from hashlib import sha256
import json
from pathlib import Path

from jsonschema import Draft202012Validator

from evals.v01.catalog import load_catalog
from travelagent.tools import TRAVEL_TOOL_SPECS, PREFERENCE_TOOL_SPECS

SPECS = {**TRAVEL_TOOL_SPECS, **PREFERENCE_TOOL_SPECS}
VALIDATORS = {k: Draft202012Validator(v['schema']) for k, v in SPECS.items()}
SUBMIT = 'submit_itinerary'
CARDS = 'present_candidates'
KEYS = {
    SUBMIT: (), CARDS: (), 'calculate_budget': (), 'update_trip_request': (), 'ask_user': ('type',),
    'query_rail': ('direction', 'date', 'origin_station', 'destination_station'),
    'query_route': ('city', 'origin', 'destination', 'mode', 'at'),
    'query_flights': ('origin', 'destination', 'departure_date', 'return_date'),
    'resolve_place': ('city', 'name'), 'query_hotel_quote': ('hotel_id', 'check_in', 'check_out'),
    'read_note': ('reference', 'offset'), 'read_itinerary_version': ('version', 'section'),
}


def goal(name, args):
    return name, json.dumps([args.get(k) for k in KEYS.get(name, sorted(args))], sort_keys=True)


def evidence_ids(value):
    if isinstance(value, list):
        for item in value:
            yield from evidence_ids(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            if key == 'evidence_ids' and isinstance(item, list):
                yield from item
            elif key == 'evidence_id' and item is not None:
                yield item
            else:
                yield from evidence_ids(item)


class References:
    def __init__(self):
        self.ids, self.sources, self.notes, self.hotels = set(), set(), set(), set()

    def observe(self, result):
        data = result.get('data') or {}
        self.ids.update(result.get('evidence_ids', []))
        for row in data.get('evidence', []):
            if isinstance(row, dict):
                if row.get('id'):
                    self.ids.add(row['id'])
                if row.get('source') and row.get('reference'):
                    self.sources.add((row['source'], row['reference']))
        self.notes.update(x['reference'] for x in data.get('notes', []) if x.get('reference'))
        for hotel in data.get('hotels', []):
            if hotel_id := hotel.get('hotelId') or hotel.get('hotel_id'):
                self.hotels.add(hotel_id)

    def valid(self, name, args):
        if name == 'read_note':
            return args.get('reference') in self.notes
        if name == 'query_hotel_quote' and args.get('hotel_id'):
            return args['hotel_id'] in self.hotels
        if name == CARDS:
            for card in args.get('candidates', []):
                if not card.get('evidence'):
                    return False  # original 38 cases have no unsourced opt-in
                for ref in card['evidence']:
                    if 'evidence_id' in ref:
                        return False
                    if 'id' in ref:
                        if ref['id'] not in self.ids:
                            return False
                    elif (ref.get('source'), ref.get('reference') or ref.get('entity_ref')) not in self.sources:
                        return False
            return True
        return all(x in self.ids for x in evidence_ids(args))


def skill_counts(required, loaded, *, extra_calls=0, fallback=False):
    """One annotated decision. loaded is the list visible BEFORE inference."""
    return Counter(hit=len(set(required) & set(loaded)), missing=len(set(required) - set(loaded)),
                   irrelevant=len(set(loaded) - set(required)), duplicate=len(loaded) - len(set(loaded)),
                   extra_calls=extra_calls, fallback=int(fallback))


def grade(turn, refs):
    checks = {c['rule']: c['details'] for c in turn['checks']}
    contract = checks['tool_contract']
    required = set(turn['expected']['required_tools']) - set(contract['reused_prior_tools'])
    if checks['turn_outcome']['necessary_wait']:
        required -= {'search_notes', 'read_note', CARDS}
    groups = defaultdict(list)
    before = {v['number'] for v in turn['state_before']['versions'] or []}
    after = {v['number'] for v in turn['state_after']['versions'] or []}
    new_versions = after - before
    confirmed = set()
    for tool in turn['tools']:
        name, args, result = tool['name'], tool['arguments'], tool.get('result') or {}
        status = result.get('status')
        schema = name in VALIDATORS and VALIDATORS[name].is_valid(args)
        valid = schema and refs.valid(name, args)
        ok = valid and status not in (None, 'invalid_arguments')
        number = result.get('data', {}).get('number') if status == 'submitted' else None
        saved = type(number) is int and number in new_versions and number not in confirmed
        if saved:
            confirmed.add(number)
        success = saved if name == SUBMIT else (
            (result.get('waiting') or {}).get('type') == 'candidates' if name == CARDS else
            status not in (None, 'invalid_arguments', 'unavailable', 'unauthorized', 'timeout', 'no_results'))
        groups[goal(name, args)].append((ok, status, saved, success, schema, valid))
        refs.observe(result)

    missing = required - {k[0] for k in groups}
    if missing != set(contract['missing_required_tools']):
        raise ValueError('official missing-tool verdict differs')
    for seq, ((name, _), calls) in enumerate(groups.items(), 1):
        ok, status, saved, _, schema, valid = calls[0]
        receipts = sum(x[2] for x in calls)
        row = Counter(calls=len(calls), first=1, valid=int(ok), schema_bad=int(not schema),
                      reference_bad=int(schema and not valid), invalid=sum(x[1]=='invalid_arguments' for x in calls),
                      retries=len(calls)-1, retried_bad=int(not ok and len(calls)>1),
                      repaired=int(not ok and any(x[0] and x[3] for x in calls[1:])),
                      timeouts=sum(x[1]=='timeout' for x in calls))
        if name == SUBMIT:
            row.update(first_saved=int(saved), saved_turn=int(bool(receipts)), receipts=receipts,
                       unmatched_receipts=sum(x[1]=='submitted' for x in calls)-receipts,
                       duplicate=max(0, receipts-1), first_rejected=int(status=='invalid_arguments'),
                       recovered=int(status=='invalid_arguments' and receipts>0))
        yield name, seq, row
    for name in sorted(required):
        yield name, 0, Counter(required=1, missing=int(name in missing))


def read(path):
    return json.loads(path.read_text())


def traces(root, manifest):
    cases = {case for cases in manifest['cases'].values() for case in cases}
    remaining = {(case, i+1) for case in cases for i in range(manifest['repeats'])}
    digest = sha256(json.dumps(SPECS, sort_keys=True).encode()).hexdigest()
    if (manifest['dataset_version'] != '0.1.1' or manifest['tool_schema_sha256'] != digest
            or cases != set(load_catalog()) or len(cases) != 38 or manifest['trace_retention'] != 'all'):
        raise ValueError('expected complete v0.1.1 inputs and matching tool schema')
    for tid, files in sorted(read(root/'trace-index.json').items(), key=lambda pair: pair[1]['report']):
        trace, report = (read(root/files[key]) for key in ('trace', 'report'))
        key = trace['case_id'], trace['attempt']
        if (trace['trace_id'] != tid or report['trace_id'] != tid or trace['outcome'] != report['outcome']
                or trace['model_mode'] != manifest['model_mode'] or key != (report['case_id'], report['repeat'])
                or key not in remaining):
            raise ValueError('duplicate or mismatched trace')
        remaining.remove(key)
        yield trace
    if remaining:
        raise ValueError('missing traces')


def compare(current, baseline):
    for key in ('dataset_sha256', 'evaluation_code_sha256', 'model_mode', 'repeats'):
        if current['manifest'][key] != baseline['manifest'][key]:
            raise ValueError('incomparable ' + key)
    if current['cases'].keys() != baseline['cases'].keys():
        raise ValueError('different case sets')
    changes = {}
    for key, run in current['cases'].items():
        old = baseline['cases'][key]
        failed = run['outcome'] != 'pass'
        previous = old['outcome'] != 'pass'
        changes[key] = dict(
            verdict=('existing' if previous else 'new') if failed else ('resolved' if previous else 'pass'),
            added_rules=sorted(set(run['failed_rules']) - set(old['failed_rules'])),
            removed_rules=sorted(set(old['failed_rules']) - set(run['failed_rules'])))
    return changes


def summarize(root, output, baseline=None):
    manifest = read(root/'manifest.json')
    outcomes, errors, totals = Counter(), Counter(), Counter()
    tools, cases, rows = defaultdict(Counter), {}, []
    for trace in traces(root, manifest):
        case, attempt = trace['case_id'], trace['attempt']
        outcomes[trace['outcome']] += 1
        refs, run = References(), Counter()
        run['model_http_errors'] = sum(code >= 400 for code in trace['model_http_statuses'])
        failed = sorted({c['rule'] for c in trace['checks'] if not c['pass']})
        for idx, turn in enumerate(trace['turns'], 1):
            if turn['status'] == 'blocked':
                run['blocked'] += 1
                continue
            run['turns'] += 1
            if turn.get('error_type'):
                errors[turn['error_type']] += 1
            run['unmatched'] += sum(x['status']=='unmatched' for x in turn.get('replay', []))
            for name, seq, row in grade(turn, refs):
                run.update(row)
                tools[name].update(row)
                rows.append(dict(case=case, attempt=attempt, turn=idx, tool=name, goal=seq, **row))
        cases[f'{case}-r{attempt}'] = dict(outcome=trace['outcome'], failed_rules=failed, **run)
        totals.update(run)
    summary = dict(manifest={k: v for k, v in manifest.items() if k.endswith('_sha256') or
                            k in ('dataset_version', 'model_mode', 'repeats')},
                   outcomes=outcomes, errors=errors, total=totals, tools=tools, skill=None, cases=cases)
    if baseline:
        summary['comparison'] = compare(summary, read(baseline))
    output.mkdir(parents=True, exist_ok=True)
    mode = manifest['model_mode']
    (output/f'{mode}.json').write_text(json.dumps(summary, indent=2, sort_keys=True)+'\n')
    with (output/f'{mode}-goals.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(dict.fromkeys(k for row in rows for k in row)),
                                lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    print(mode, outcomes, totals)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--baseline', type=Path)
    args = parser.parse_args()
    summarize(args.input, args.output, args.baseline)
