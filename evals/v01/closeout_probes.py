"""Exact historical parameter probes against the bounded fixture adapter, without a model."""
import argparse
import asyncio
from copy import deepcopy
import json
from pathlib import Path
from .catalog import load_catalog
from .fixtures import Fixtures, city_name, place_name
from travelagent.providers.mcp import ProviderError


async def probe(source, output, expectations=None):
    expectations = expectations or {}
    for value in expectations.values():
        if not isinstance(value, dict) or type(value.get('matched')) is not bool or not value.get('basis'):
            raise ValueError('Each expectation requires a boolean matched and an independent basis')
    output.mkdir(parents=True, exist_ok=False)
    rows = []
    for path in sorted((source / 'traces').glob('*.json')):
        trace = json.loads(path.read_text())
        case = load_catalog()[trace['case_id']]
        fixture = Fixtures(case)
        seeds = []
        for turn_index, (turn, scene) in enumerate(zip(case.turns(), trace['turns'])):
            fixture.start_turn(turn)
            for index, old in enumerate(scene.get('replay', [])):
                operation, scope = old['operation'], old.get('scope', {})
                response = old.get('response') or {}
                # Restore only actually returned state, never fabricate a new coordinate/address.
                if isinstance(response, dict):
                    place = response.get('place')
                    if isinstance(place, dict) and place.get('location'):
                        fixture.returned_locations.add(place['location'])
                        fixture.returned_addresses[(city_name(place['city']), place_name(place['address']))] = place['name']
                        seeds.append({'replay_index': index, 'kind': 'place', 'data': place})
                    for hotel in response.get('hotels', []):
                        if hotel.get('address'):
                            fixture.returned_addresses[(city_name(hotel['city']), place_name(hotel['address']))] = hotel['name']
                            seeds.append({'replay_index': index, 'kind': 'hotel', 'data': hotel})
                if old.get('status') != 'unmatched':
                    continue
                candidates = [row.get('arguments', {}) for row in scene.get('tools', []) if row['name'] == operation]
                raw = next((args for args in candidates if all(args[key] == value for key, value in scope.items() if key in args)), scope)
                # Candidate-bound old addresses can have collided with attraction addresses in an older fixture.
                identity = raw.get('candidate_id')
                for seed in seeds:
                    entity = seed['data']
                    if seed['kind'] == 'hotel' and identity == entity.get('hotelId'):
                        fixture.returned_addresses[(city_name(entity['city']), place_name(entity['address']))] = entity['name']
                cursor = len(fixture.calls)
                try:
                    result = await getattr(fixture, operation)(**deepcopy(raw))
                    accepted = True
                except ProviderError as error:
                    result, accepted = {'provider_status': error.status}, False
                recorded = fixture.calls[cursor:]
                # An injected timeout is a matched fixture, not a parameter rejection.
                returned_without_error = accepted
                accepted = bool(recorded) and all(call.get('status') != 'unmatched' for call in recorded)
                key = f'{path.name}#/turns/{turn_index}/replay/{index}'
                expectation = expectations.get(key, {})
                expected = expectation.get('matched')
                rows.append({'case_id': case.id, 'source_trace': str(path.resolve()), 'turn_action': turn.action,
                    'source_pointer': f'/turns/{turn_index}/replay/{index}', 'expectation_key': key,
                    'replay_index': index, 'operation': operation, 'original_arguments': raw,
                    'old_normalized_scope': scope, 'state_seed_boundary': 'actual historical returned state only',
                    'state_seeds': deepcopy(seeds), 'new_normalized_calls': recorded, 'response': result,
                    'rule': {'query_rail': 'bounded_station_catalog_and_exact_date_people_direction',
                             'resolve_place': 'bounded_entity_alias_or_observed_address',
                             'query_route': 'both_endpoints_previously_returned_in_city',
                             'search_hotels': 'bounded_city_district_stay_people_brand_and_branch'}.get(operation),
                    'expected_accepted': expected, 'expected_basis': expectation.get('basis'),
                    'accepted': accepted, 'returned_without_error': returned_without_error,
                    'pass': accepted == expected if expected is not None else None,
                    'coverage': 'deterministic_exact_parameter_probe_not_natural_model_coverage'})
    (output / 'probes.json').write_text(json.dumps(rows, ensure_ascii=False, indent=2) + '\n')
    summary = {'probes': len(rows), 'passed': sum(row['pass'] is True for row in rows),
               'failed': sum(row['pass'] is False for row in rows),
               'pending_expectations': sum(row['pass'] is None for row in rows),
               'accepted': sum(row['accepted'] for row in rows), 'source': str(source.resolve())}
    (output / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(summary)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--expectations', type=Path,
                        help='Audited mapping: file.json#/turns/N/replay/N -> {matched: bool, basis: string}')
    args = parser.parse_args()
    asyncio.run(probe(args.source, args.output,
                      json.loads(args.expectations.read_text()) if args.expectations else None))
