"""Conservative, source-bound explanation projection for offline itinerary review."""

from dataclasses import dataclass
from datetime import datetime
import re

PROJECTION_VERSION = 'reason-evidence-v1'
CLOCK = r'(?:[01][0-9]|2[0-3]):[0-5][0-9]'
IDENT = r'[A-Za-z0-9_-]{1,64}'
CLAUSE = re.compile(r'[^。；\n]+')
TARGET = re.compile(rf'理由\[({IDENT})\]：')
WALK = re.compile(rf'到\[({IDENT})\]步行([0-9]{{1,3}})分钟，依据\[({IDENT})\]')
AFTER = re.compile(rf'在\[({IDENT})\]结束后于({CLOCK})开始')
DECISION_SCOPE_VERSION = 'recommendation-decision-scope-v1'


def recommendation_scope(event, version, previous=None):
    """Use the saving event and saved IDs, never infer authorship from a reply."""
    if event.get('run_id') != version.get('run_id') or not version.get('run_id'):
        raise ValueError('Recommendation scope requires the saving event')
    payload = event.get('payload') or {}
    operation = event.get('type')
    if operation == 'selection' and isinstance(payload.get('candidate_ids'), list):
        picked = payload['candidate_ids']
    elif operation == 'replacement':
        picked = [payload.get('candidate_id')]
    else:
        picked = []

    def attraction_times(saved):
        times = {}
        for day in saved['result'].get('days', []):
            for row in day.get('activities', []):
                key = row.get('candidate_id')
                if row.get('category') == 'attraction' and isinstance(key, str) and key:
                    times.setdefault(key, []).append((row.get('start'), row.get('end')))
        return times

    current = attraction_times(version)
    user_selected = sorted({key for key in picked if isinstance(key, str) and key in current})
    rescheduled = []
    if (operation == 'replacement' and previous is not None
            and version.get('parent') == previous.get('number')):
        # The structured replacement action only chooses a candidate. A changed
        # time on another, uniquely identified attraction is a scheduling change.
        prior = attraction_times(previous)
        excluded = set(user_selected)
        replaced = payload.get('replace_id')
        if isinstance(replaced, str):
            excluded.add(replaced)
        for key in sorted((current.keys() & prior.keys()) - excluded):
            if (len(current[key]) == len(prior[key]) == 1
                    and all(isinstance(value, str) and value for value in (*current[key][0], *prior[key][0]))
                    and current[key] != prior[key]):
                rescheduled.append(key)
    return {'version': DECISION_SCOPE_VERSION, 'user_selected_attractions': user_selected,
            'agent_rescheduled_attractions': rescheduled}


def recommendation_status(*, applicable, explanation_available):
    """Separate applicability from whether the explanation can be inspected."""
    if applicable is False:
        return 'not_applicable'
    if applicable is None or not explanation_available:
        return 'insufficient'
    return 'scored'


@dataclass(frozen=True)
class Reason:
    target: str
    relation: str
    dependency: str
    value: str
    source: str | None
    run_id: str
    version: int
    parent: int | None
    start: int
    end: int


def extract_reasons(version, reply):
    """Recognize only small, independently checkable clauses with explicit IDs."""
    for found in CLAUSE.finditer(reply or ''):
        clause = found[0].strip()
        if not clause:
            continue
        header = TARGET.match(clause)
        target = header[1] if header else ''
        body = clause[header.end():] if header else ''
        walk = WALK.fullmatch(body)
        after = AFTER.fullmatch(body)
        if walk:
            kind, dependency, value, source = 'walking_minutes', walk[1], walk[2], walk[3]
        elif after:
            kind, dependency, value, source = 'starts_after', after[1], after[2], None
        else:
            kind, dependency, value, source = 'unknown', '', '', None
        position = found.start() + len(found[0]) - len(found[0].lstrip())
        yield Reason(target, kind, dependency, value, source, version['run_id'], version['number'],
                     version['parent'], position, position + len(clause))


def version_chain(versions, tip):
    if any(type(v['number']) is not int or v['number'] < 1 or
           (v['parent'] is not None and type(v['parent']) is not int) for v in versions):
        raise ValueError('Invalid itinerary version numbers')
    by_number = {v['number']: v for v in versions}
    if len(versions) != len(by_number):
        raise ValueError('Duplicate version numbers')
    chain = []
    next_number = tip
    while next_number is not None:
        row = by_number.get(next_number)
        if row is None or (row['parent'] is not None and row['parent'] >= next_number):
            raise ValueError('Invalid itinerary version ancestry')
        chain.append(row)
        next_number = row['parent']
    return list(reversed(chain))


def entity_groups(result):
    days = result.get('days')
    activities = []
    valid_days = isinstance(days, list)
    for day in days if valid_days else ():
        if not isinstance(day, dict) or not isinstance(day.get('activities'), list):
            valid_days = False
        else:
            activities.extend(day['activities'])
    lodging = result.get('lodging')
    def identified(rows):
        return all(isinstance(row, dict) and row.get('candidate_id') for row in rows)
    return {'activities': (activities, valid_days and identified(activities)),
            'lodging': (lodging, identified(lodging)) if isinstance(lodging, list) else ([], False)}


def reason_facts(reason, result, original_groups=None):
    """Return status, classification and only the facts used by this relation."""
    if reason.relation == 'unknown':
        return 'unknown', 'unsupported_clause', None
    groups = entity_groups(result)
    resolved = []
    selected_groups = []
    for index, key in enumerate((reason.target, reason.dependency)):
        matches = [(group, row) for group, (rows, _) in groups.items() for row in rows
                   if isinstance(row, dict) and row.get('candidate_id') == key]
        original = original_groups[index] if original_groups else None
        if not matches and (groups[original][1] if original else all(complete for _, complete in groups.values())):
            return 'invalid', 'entity_not_selected', None
        if len(matches) != 1:
            return 'unknown', 'entity_identity_unverified', None
        group, row = matches[0]
        if original and original != group:
            return 'invalid', 'entity_kind_changed', None
        selected_groups.append(group)
        resolved.append(row)
    target, dependency = resolved
    if reason.relation == 'starts_after':
        try:
            start, end = datetime.fromisoformat(target['start']), datetime.fromisoformat(dependency['end'])
            checked = start.date() == end.date() and start >= end and start.strftime('%H:%M') == reason.value
        except (KeyError, TypeError, ValueError):
            return 'unknown', 'schedule_unverified', None
        if not checked:
            return 'invalid', 'schedule_changed', None
        return 'valid', 'supported', (*selected_groups, start.isoformat(), end.isoformat())

    locations = (target.get('place_id'), dependency.get('place_id'))
    if not all(isinstance(v, str) and v for v in locations):
        return 'unknown', 'place_identity_unverified', None
    sources = result.get('evidence')
    matches = (
        [item.get('data') for item in sources if isinstance(item, dict) and item.get('id') == reason.source]
        if isinstance(sources, list) else []
    )
    if len(matches) != 1 or not isinstance(matches[0], dict):
        return 'unknown', 'route_source_unverified', None
    route = matches[0]
    if (route.get('mode'), route.get('from_place_id'), route.get('to_place_id')) != ('walking', *locations):
        if all(route.get(k) for k in ('mode', 'from_place_id', 'to_place_id')):
            return 'invalid', 'route_dependency_changed', None
        return 'unknown', 'route_endpoints_unverified', None
    minutes = route.get('duration_minutes')
    if type(minutes) is not int or minutes < 0:
        return 'unknown', 'route_duration_unverified', None
    if minutes != int(reason.value):
        return 'invalid', 'route_duration_changed', None
    return 'valid', 'supported', (*selected_groups, *locations, minutes)


def review_reasons(versions, replies, tip):
    """Carry only proven independent fragments along the selected parent chain."""
    active = {}
    audit = []
    earlier = {}
    for version in version_chain(versions, tip):
        number = version['number']
        local = list(extract_reasons(version, replies.get(number)))
        replaced = {reason.target for reason in local}
        for reason, original in list(active.items()):
            if reason.target in replaced:
                status, cause = 'superseded', 'new_reason_for_target'
            else:
                status, cause, current = reason_facts(reason, version['result'], original[:2])
                if status == 'valid' and current != original:
                    status, cause = 'invalid', 'dependent_facts_changed'
            if status != 'valid':
                del active[reason]
                if number != tip:
                    earlier[reason] = (status, cause)
            if number == tip:
                audit.append((reason, 'inherited' if status == 'valid' else status, cause))
        for reason in local:
            status, cause, facts = reason_facts(reason, version['result'])
            if status == 'valid':
                active[reason] = facts
            elif number != tip:
                earlier[reason] = (status, cause)
            if number == tip:
                audit.append((reason, 'current' if status == 'valid' else status, cause))
    return [*audit, *((reason, status, cause) for reason, (status, cause) in earlier.items())]
