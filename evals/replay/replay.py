"""Versioned, strictly matched synthetic supplier responses."""

import asyncio
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from hashlib import sha256
from itertools import permutations
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from travelagent.providers.mcp import ProviderError


CATALOG = Path(__file__).resolve().parents[1] / 'cases'
MATCH_RULE_VERSION = 'exact-json-v1'


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _synthetic_note_lines(count):
    return '\n'.join(
        f'Synthetic field note {index:04d}: The paved path near the gate was quiet, with benches along the east edge.'
        for index in range(count)
    )


def _route_entries(matrix):
    for (origin_id, origin), (destination_id, destination) in permutations(matrix['points'].items(), 2):
        pair = {'origin': origin, 'destination': destination}
        for mode, operation in (('walking', 'maps_direction_walking'),
                                ('transit', 'maps_direction_transit_integrated')):
            matches = [pair] if mode == 'walking' else [
                {**pair, 'city': city, 'cityd': city} for city in matrix['city_aliases']
            ]
            yield {'id': f'{origin_id}_{destination_id}_{mode}', 'provider': 'amap', 'operation': operation,
                   'matches': matches, 'answers': [{'response': matrix[mode]}], 'repeat': matrix['repeat']}


@dataclass(frozen=True)
class Case:
    spec: dict
    clock: datetime
    fixture_version: str
    entries: tuple
    case_sha256: str
    fixtures_sha256: str

    @property
    def id(self):
        return self.spec['case_id']


def load_case(case_id, root=CATALOG):
    if not case_id or not all(char.isascii() and (char.isalnum() or char == '-') for char in case_id):
        raise ValueError('Invalid case ID')
    body = (root / f'{case_id}.json').read_bytes()
    spec = json.loads(body)
    if spec['schema_version'] != 1 or spec['case_id'] != case_id or not spec['events']:
        raise ValueError('Unsupported case format')
    clock = datetime.fromisoformat(spec['clock']['now'])
    if clock.tzinfo is None:
        raise ValueError('Case clock requires an offset')
    clock = clock.astimezone(ZoneInfo(spec['clock']['timezone']))
    fixture_spec = spec['fixtures']
    filename = fixture_spec['file']
    if Path(filename).name != filename:
        raise ValueError('Fixture must be in the case catalog')
    fixture_body = (root / filename).read_bytes()
    fixture = json.loads(fixture_body)
    if fixture['schema_version'] != 1:
        raise ValueError('Unsupported fixture format')
    entries = fixture['entries']
    if 'route_matrix' in fixture:
        entries.extend(_route_entries(fixture['route_matrix']))
    by_id = {entry['id']: entry for entry in entries}
    if len(by_id) != len(entries):
        raise ValueError('Duplicate fixture ID')
    if 'required' in fixture_spec:
        required = set(fixture_spec['required'])
        if not required <= by_id.keys():
            raise ValueError('Unknown required fixture')
        for entry in entries:
            entry['required'] = entry['id'] in required
    for key, answers in fixture_spec.get('overrides', {}).items():
        by_id[key]['answers'] = answers
    if lines := fixture_spec.get('synthetic_note_lines'):
        note = by_id['notes_detail']['answers'][0]['response']['data']['note']
        note['desc'] += '\n' + _synthetic_note_lines(lines)
    for identity, lines in fixture_spec.get('synthetic_note_prefix_lines', {}).items():
        note = by_id[identity]['answers'][0]['response']['data']['note']
        note['desc'] = _synthetic_note_lines(lines) + '\n' + note['desc']
    return Case(spec, clock, fixture['fixture_version'], tuple(entries),
                sha256(body).hexdigest(), sha256(fixture_body).hexdigest())


class Replay:
    def __init__(self, entries):
        self.attempts = []
        self.diagnostics = []
        self.phase = 'measured'
        self._entries = {}
        self._note_patterns = []
        self._counts = {}
        self._required = set()
        for entry in entries:
            answers = entry['answers']
            limit = entry.get('repeat', len(answers))
            if not answers or type(limit) is not int or limit < len(answers):
                raise ValueError('Invalid fixture response sequence')
            for answer in answers:
                if ('error' in answer) == ('response' in answer) or answer.get('delay_seconds', 0) < 0:
                    raise ValueError('Invalid fixture response')
            if entry.get('required'):
                self._required.add(entry['id'])
            for arguments in set(map(canonical, entry['matches'])):
                key = (entry['provider'], entry['operation'], arguments)
                self._entries.setdefault(key, []).append((entry['id'], answers, limit))
            if pattern := entry.get('note_keyword_pattern'):
                if (entry['provider'], entry['operation']) != ('xiaohongshu', 'search_feeds'):
                    raise ValueError('Keyword patterns are limited to synthetic note searches')
                self._note_patterns.append((re.compile(pattern), (entry['id'], answers, limit)))

    def client(self, provider):
        return partial(self.query, provider)

    async def query(self, provider, operation, arguments):
        choices = self._entries.get((provider, operation, canonical(arguments)), [])
        if (not choices and (provider, operation) == ('xiaohongshu', 'search_feeds')
                and isinstance(arguments.get('keyword'), str)
                and arguments.get('filters') in ({'sort_by': '综合'}, {'sort_by': '最多点赞'})):
            choices = [answer for pattern, answer in self._note_patterns if pattern.fullmatch(arguments['keyword'])]
        attempt = {'provider': provider, 'operation': operation, 'phase': self.phase}
        if len(choices) != 1:
            attempt['outcome'] = 'ambiguous' if choices else 'unmatched'
        else:
            identity, answers, limit = choices[0]
            count = self._counts.get(identity, 0) + 1
            attempt.update(fixture=identity, attempt=count, outcome='exhausted')
            if count <= limit:
                self._counts[identity] = count
                answer = answers[min(count, len(answers)) - 1]
                attempt['outcome'] = 'injected_error' if 'error' in answer else 'matched'
                self.attempts.append(attempt)
                try:
                    if answer.get('delay_seconds'):
                        await asyncio.sleep(answer['delay_seconds'])
                except asyncio.CancelledError:
                    attempt['outcome'] = 'cancelled'
                    raise
                if 'error' in answer:
                    raise ProviderError(answer['error'])
                return deepcopy(answer['response'])
        self.attempts.append(attempt)
        self.diagnostics.append({**attempt, 'arguments': deepcopy(arguments)})
        # The application handles provider unavailability normally. The scorer sees the mismatch.
        raise ProviderError('unavailable')

    def report(self):
        return {'attempts': deepcopy(self.attempts), 'unmet_required': sorted(self._required - self._counts.keys()),
                'failures': [item for item in self.attempts
                             if item['outcome'] in {'ambiguous', 'unmatched', 'exhausted'}]}
