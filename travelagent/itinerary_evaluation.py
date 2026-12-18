"""Version-local itinerary evidence for the asynchronous evaluator."""

import json
import re
import unicodedata
from collections import defaultdict
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

DAILY = re.compile(r'每[天日]\s*(?:安排|游览)?\s*(?:至少|不少于|最少)\s*'
                   r'([1-9][0-9]{0,5}|[一二两三四五六七八九]?十[一二三四五六七八九]?|[一二两三四五六七八九])'
                   r'\s*(?:个|处)?\s*景点')
DAILY_TOPIC = re.compile(r'每[天日].{0,30}景点|景点.{0,15}(?:下限|最低|取消).{0,10}')
CN = dict(zip('一二两三四五六七八九十', (1, 2, 2, 3, 4, 5, 6, 7, 8, 9, 10)))
FIRST = r'(?:抵达日|到达日|出发日|首日)'
LAST = r'(?:返程日|尾日|最后一天)'
EDGE = r'(?:首尾日|抵达和返程(?:那天|日)?|抵达日和返程日|出发日和返程日)'
EXCLUDE = re.compile(rf'(?:不含|不包括|排除){EDGE}|{EDGE}(?:都)?(?:不算|除外|不计)')
INCLUDE = re.compile(rf'{EDGE}(?:也|都|均)(?:算|计入|包含)|(?<!不)(?<!包)(?:包含|含|包括){EDGE}')
ATTRACTION = {'attraction', '景点'}
OTHER = {'restaurant', 'meal', 'hotel', 'lodging', 'accommodation', 'transport', 'transfer',
         'shopping', 'rest', '餐饮', '住宿', '交通', '接驳', '购物', '休息'}
DATE_SCOPE = re.compile(r'仅(?:限|在)\s*(\d{4}-\d{2}-\d{2}(?:[、,，]\s*\d{4}-\d{2}-\d{2})*)(?:适用|计入|安排|[。；;]|$)')
NON_SCHEDULED = {'alternative', 'not_scheduled', 'cancelled', 'optional'}
LOCAL_TRANSFER = re.compile(r'市内(?:接驳|交通)|市内(?:公交|地铁)')
TRANSFER_DEPENDENCY = re.compile(r'必须|依赖|前提|须在|须搭乘|需赶上')
TRANSFER_DETAIL = re.compile(r'[0-9０-９]+\s*(?:分钟|小时|路|号线)|[0-9０-９]{1,2}[:：][0-9０-９]{2}')


def minimums(text):
    counts = set()
    for value in DAILY.findall(text):
        if value.isascii():
            counts.add(int(value))
        elif '十' in value:
            tens, units = value.split('十')
            counts.add(10 * CN.get(tens, 1) + CN.get(units, 0))
        else:
            counts.add(CN[value])
    return counts


def edge_scope(text, token):
    included = re.search(rf'{token}(?:也|照样|同样)(?:算|计入)|(?<!不)(?<!包)(?:包含|含|包括){token}', text)
    excluded = re.search(rf'{token}(?:不算|除外|不计)|(?:不含|不包括|不包含|排除){token}', text)
    return (True if included and not excluded else False if excluded and not included else None)


def daily_context(request, read_events):
    """Capture only a corroborated minimum, scope, and the user event that supplied it."""
    if not isinstance(request, dict):
        return {'state': 'unknown'}
    prefs = request.get('preferences')
    text = '\n'.join(p for p in prefs if isinstance(p, str)) if isinstance(prefs, list) else ''
    configured = minimums(text)
    edge_updates = {}
    for raw in read_events():
        try:
            event = json.loads(raw)
        except (ValueError, TypeError):
            return {'state': 'unknown'}
        if not isinstance(event, dict):
            return {'state': 'unknown'}
        payload = event.get('payload')
        message = payload.get('message') if isinstance(payload, dict) else None
        if not isinstance(message, str):
            continue
        if not DAILY_TOPIC.search(message):
            if INCLUDE.search(message) or EXCLUDE.search(message):
                edge_updates.setdefault(0, None)
                edge_updates.setdefault(-1, None)
            for index, token in ((0, FIRST), (-1, LAST)):
                if edge_scope(message, token) is not None:
                    edge_updates.setdefault(index, None)
            continue
        if not configured and re.search(r'(?:取消|去掉|不再要求)\s*(?:之前的)?每[天日].{0,20}景点', message):
            return {'state': 'absent'}
        stated = minimums(message)
        if (len(stated) != 1 or stated != configured
                or re.search(r'取消|不再|不用|改为不|备选|如果|假如|考虑|是否|能否|[?？]', message)):
            return {'state': 'unknown'}
        try:
            start, end = (date.fromisoformat(request[key]) for key in ('start_date', 'end_date'))
        except (KeyError, ValueError, TypeError):
            return {'state': 'unknown'}
        span = (end - start).days
        if not 0 <= span <= 366:
            return {'state': 'unknown'}
        include, exclude = bool(INCLUDE.search(message)), bool(EXCLUDE.search(message))
        days = [(start + timedelta(days=i)).isoformat() for i in range(span + 1)]
        scoped = DATE_SCOPE.search(message)
        if scoped:
            selected = sorted(set(re.findall(r'\d{4}-\d\d-\d\d', scoped[1])))
            if edge_updates or not set(selected) <= set(days):
                return {'state': 'unknown'}
            return {'state': 'known', 'minimum': next(iter(stated)), 'event_id': event.get('event_id'),
                    'dates': selected, 'uncertain_dates': []}
        # Unsupported date-specific scopes cannot establish an applicable interior.
        if re.search(r'第[一二三四五六七八九十\d]+天|(?:仅在|仅限|只算|仅算|只有)\s*\d', message):
            return {'state': 'unknown'}
        if INCLUDE.search(text) and not include or EXCLUDE.search(text) and not exclude:
            return {'state': 'unknown'}
        both = True if include and not exclude else False if exclude and not include else None
        edges = {}
        for index, token in ((0, FIRST), (-1, LAST)):
            one = edge_scope(message, token)
            applicable = edge_updates.get(index, both if one is None else one)
            day = days[index]
            if day in edges and edges[day] is not applicable:
                applicable = None
            edges[day] = applicable
        return {'state': 'known', 'minimum': next(iter(stated)), 'event_id': event.get('event_id'),
                'dates': sorted([*days[1:-1], *(day for day, value in edges.items() if value is True)]),
                'uncertain_dates': sorted(day for day, value in edges.items() if value is None)}
    return {'state': 'unknown' if configured or DAILY_TOPIC.search(text) else 'absent'}


def local_time(value):
    if not isinstance(value, str) or 'T' not in value and ' ' not in value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return (parsed.astimezone(ZoneInfo('Asia/Shanghai')).replace(tzinfo=None)
            if parsed.tzinfo is not None else parsed)


def intervals_overlap(first, second):
    return first[0] < second[1] and second[0] < first[1]


def schedule_rows(result):
    days = result.get('days')
    if not isinstance(days, list):
        return [], set(), False
    rows, malformed, seen_dates = [], set(), set()
    for day in days:
        if not isinstance(day, dict) or not isinstance(day.get('date'), str):
            malformed.add(None)
            continue
        day_date = day['date']
        activities = day.get('activities', day.get('timeline'))
        if day_date in seen_dates or not isinstance(activities, list):
            malformed.add(day_date)
            continue
        seen_dates.add(day_date)
        for item in activities:
            if not isinstance(item, dict):
                malformed.add(day_date)
            elif item.get('status') not in tuple(NON_SCHEDULED):
                rows.append((day_date, item))
    return rows, malformed, True


def time_range(day, item):
    start, end = local_time(item.get('start')), local_time(item.get('end'))
    if start is None or end is None or start >= end or start.date().isoformat() != day:
        return None
    return start, end


def overlap_facts(rows, malformed, complete):
    entries, ids, duplicate = [], {}, set()
    unknown = not complete or bool(malformed)
    for index, (day, item) in enumerate(rows):
        timing = time_range(day, item)
        if timing is None:
            unknown = True
        entries.append(timing)
        identifier = item.get('activity_id')
        if isinstance(identifier, str) and identifier:
            key = day, identifier
            if key in ids:
                duplicate.add(key)
            ids[key] = index

    ancestors, uncertain = [], set()
    for index, (day, item) in enumerate(rows):
        visited, current = set(), index
        while (parent := rows[current][1].get('parent_activity_id')) is not None:
            key = (day, parent) if isinstance(parent, str) else None
            target = ids.get(key)
            child_time = entries[current]
            parent_time = entries[target] if target is not None else None
            if (key in duplicate or target in visited or target == index or not child_time or not parent_time
                    or not parent_time[0] <= child_time[0] < child_time[1] <= parent_time[1]):
                uncertain.add(index)
                break
            visited.add(target)
            current = target
        ancestors.append(visited)
    # Sweep top-level and nested rows by timestamp, so overnight activities are comparable.
    active, first_conflict = [], None
    for index in sorted((i for i, timing in enumerate(entries) if timing), key=lambda i: entries[i][0]):
        timing = entries[index]
        active = [other for other in active if entries[other][1] > timing[0]]
        for other in active:
            if (index not in uncertain and other not in uncertain and index not in ancestors[other]
                    and other not in ancestors[index] and intervals_overlap(timing, entries[other])):
                first_conflict = {'activity_ordinals': [other + 1, index + 1],
                                  'date': timing[0].date().isoformat()}
                break
        if first_conflict:
            break
        active.append(index)
    return {'conflict': first_conflict, 'incomplete': unknown or bool(uncertain),
            'scheduled': len(rows), 'timed': sum(timing is not None for timing in entries)}


def daily_facts(context, rows, malformed, complete):
    if not isinstance(context, dict) or context.get('state') != 'known':
        return {'state': context.get('state', 'unknown') if isinstance(context, dict) else 'unknown'}
    by_date = defaultdict(list)
    for day, item in rows:
        by_date[day].append(item)
    minimum, applicable, uncertain = (context.get(key) for key in ('minimum', 'dates', 'uncertain_dates'))
    if (type(minimum) is not int or minimum <= 0 or not isinstance(applicable, list)
            or not isinstance(uncertain, list) or any(not isinstance(day, str) for day in applicable + uncertain)):
        return {'state': 'unknown'}
    dates = []
    for day in applicable:
        places, unknown = [], 0
        for item in by_date[day]:
            category = item.get('category')
            if isinstance(category, str) and category in OTHER:
                continue
            name = item.get('name')
            identity = unicodedata.normalize('NFKC', name).casefold().strip() if isinstance(name, str) else ''
            candidate = item.get('candidate_id')
            candidate = candidate if isinstance(candidate, str) and candidate else None
            if (not isinstance(category, str) or category not in ATTRACTION or not identity or not time_range(day, item)):
                unknown += 1
                continue
            tokens = {('name', identity)}
            if candidate:
                tokens.add(('candidate', candidate))
            matches = [place for place in places if not place.isdisjoint(tokens)]
            places = [place for place in places if place not in matches]
            places.append(tokens.union(*matches))
        count = len(places)
        unknown += sum(max(0, sum(kind == 'candidate' for kind, _ in place) - 1) for place in places)
        status = ('insufficient' if not complete or day in malformed or None in malformed else
                  'pass' if count >= minimum else 'insufficient' if count + unknown >= minimum else 'hit')
        dates.append({'date': day, 'confirmed': count, 'uncertain_activities': unknown, 'status': status})
    return {'state': 'known', 'minimum': minimum, 'event_id': context.get('event_id'),
            'days': dates, 'uncertain_dates': uncertain}


def local_transfer_scope(result):
    transport = result.get('transport')
    notes = transport.get('notes') if isinstance(transport, dict) else None
    clauses = [
        clause for clause in re.split(r'[。！？；;\n]+', notes if isinstance(notes, str) else '')
        if LOCAL_TRANSFER.search(clause) and TRANSFER_DEPENDENCY.search(clause)
        and TRANSFER_DETAIL.search(clause) and not re.search(r'跨城|返程|不依赖|并非|是否', clause)
    ]
    if not clauses:
        return {'status': 'not_applicable', 'reason': 'user_arranges_local_transport'}

    # Only explicitly referenced local sources in this version can be eligible for later review.
    routes = []
    sources = result.get('evidence')
    for item in sources if isinstance(sources, list) else ():
        if not isinstance(item, dict):
            continue
        reference, data = item.get('id'), item.get('data')
        if (isinstance(reference, str) and reference and isinstance(data, dict)
                and data.get('mode') in ('walking', 'transit')):
            routes.append((rf'(?<![\w-]){re.escape(reference)}(?![\w-])', data))
    for clause in clauses:
        needs_service = bool(re.search(r'班次|搭乘|赶上|[0-9０-９]+\s*(?:路|号线)|[0-9０-９]+[:：]', clause))
        if not any(re.search(pattern, clause, re.ASCII)
                   and (isinstance(data.get('departure'), str) and data['mode'] == 'transit' if needs_service
                        else type(data.get('duration_minutes')) is int and data['duration_minutes'] >= 0)
                   for pattern, data in routes):
            return {'status': 'insufficient', 'reason': 'no_local_transfer_evidence_in_saved_version'}
    return {'status': 'deferred', 'reason': 'conditional_local_transfer_review_deferred'}


def itinerary_facts(version):
    result = version.get('result')
    facts = {'number': version['number']}
    if not isinstance(result, dict):
        return {**facts, 'missing': True}
    if result.get('status') in ('conflict', 'no_match', 'no_plan'):
        return {**facts, 'outside': True}
    rows, malformed, complete = schedule_rows(result)
    return {**facts, 'overlap': overlap_facts(rows, malformed, complete),
            'daily': daily_facts(version.get('evaluation_daily'), rows, malformed, complete),
            'local_transfer': local_transfer_scope(result)}


def assess_itinerary(rule, facts):
    plans = [plan for plan in facts['itineraries'] if not plan.get('outside')]
    unknown = not facts['version_history_complete'] or any(plan.get('missing') for plan in plans)
    if rule == 'independent_activity_overlap':
        checks = [plan['overlap'] for plan in plans if 'overlap' in plan]
        if any(check['conflict'] for check in checks):
            return 'hit', 'overlapping_independent_activities'
        if unknown or any(check['incomplete'] for check in checks):
            return 'insufficient', 'incomplete_activity_schedule'
        if any(check['scheduled'] > 1 for check in checks):
            return 'pass', 'no_independent_overlap'
        return 'not_applicable', 'no_activity_pair'
    daily = [plan['daily'] for plan in plans if 'daily' in plan]
    days = [day for entry in daily for day in entry.get('days', [])]
    if any(day['status'] == 'hit' for day in days):
        return 'hit', 'daily_attraction_shortfall'
    if (unknown or any(entry['state'] == 'unknown' or entry.get('uncertain_dates') for entry in daily)
            or any(day['status'] == 'insufficient' for day in days)):
        return 'insufficient', 'unverified_daily_attraction_evidence'
    if days:
        return 'pass', 'daily_attraction_minimum_met'
    return 'not_applicable', 'no_applicable_daily_minimum'
