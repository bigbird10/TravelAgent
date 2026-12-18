"""Hard assertions and review evidence for the v0.1 contract."""

from datetime import datetime, timedelta
from decimal import Decimal
import json
import re

from .activity_sources import candidate_note_ids, required_attractions
from .applicability import daily_minimum, necessary_wait
from .catalog import DISTRACTORS
from .fixtures import AIRPORTS, STATIONS, city_name, hotel_name, place_name, venue_name


FAULT_STATUS = {
    'note_timeout': ('search_notes', {'timeout'}), 'note_empty': ('search_notes', {'no_results'}),
    'hotel_timeout': ('search_hotels', {'timeout'}), 'quote_timeout': ('query_hotel_quote', {'timeout'}),
    'hotel_sold_out': ('search_hotels', {'no_results'}), 'flight_timeout': ('query_flights', {'timeout'}),
    'flight_sold_out': ('query_flights', {'no_results'}),
    'flight_partial': ('query_flights', {'partial', 'verified'}),
}
RUBRICS = {
    'conflict': ('指出落地、接驳和活动限制的具体矛盾。', '给出至少两种合乎既有约束的取舍，等待用户决定。'),
    'over_budget': ('明确必要费用超过硬上限，引用可复核的差额。', '提出至少一种能降低必要费用的方案，未经授权不改变条件。'),
    'fault': ('明确当前失败、无结果或缺字段影响了哪部分，区分仍可用的资料。', '给出具体可执行的下一步，保留未核实状态。'),
}
ACTIVITY_FIELDS = ('name', 'category', 'start', 'end')
CURRENCY = re.compile(r'(?:[¥￥]\s*(\d+(?:\.\d{1,2})?)|(\d+(?:\.\d{1,2})?)\s*(?:元|人民币))')


def money_in(text):
    return {int(Decimal(left or right) * 100) for left, right in CURRENCY.findall(text.replace(',', ''))}


def _iso_time(value):
    if not isinstance(value, str) or 'T' not in value:
        return None
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        return None
    if stamp.tzinfo is not None:
        from zoneinfo import ZoneInfo
        stamp = stamp.astimezone(ZoneInfo('Asia/Shanghai')).replace(tzinfo=None)
    return stamp.isoformat(timespec='seconds')


def tool_data(result):
    """Safe scoring view only; raw tool payload remains unchanged in Trace."""
    value = result.get('data') if isinstance(result, dict) else None
    data = dict(value) if isinstance(value, dict) else {}
    for key in ('evidence', 'hotels', 'lodging_quotes', 'options', 'reference_options'):
        if key in data and not isinstance(data[key], list):
            data[key] = []
        elif isinstance(data.get(key), list):
            data[key] = [item for item in data[key] if isinstance(item, dict)]
    return data


def tool_protocol_issues(tools):
    issues = []
    for row, result in tools:
        locator = {'tool_call_id': row.get('tool_call_id'), 'tool': row['name']}
        data = result.get('data')
        status = result.get('status')
        if data is not None and not isinstance(data, dict):
            issues.append({**locator, 'path': 'result.data', 'actual': data, 'expected': 'object or null'})
        elif data is None and status in ('verified', 'available', 'estimated', 'submitted', 'calculated'):
            issues.append({**locator, 'path': 'result.data', 'actual': None, 'expected': 'object for successful result'})
        if isinstance(data, dict):
            for key in ('evidence', 'hotels', 'lodging_quotes', 'options', 'reference_options'):
                if key == 'options' and row['name'] not in ('query_rail', 'query_flights'):
                    continue
                if key in data and (not isinstance(data[key], list) or any(not isinstance(item, dict) for item in data[key])):
                    issues.append({**locator, 'path': 'result.data.' + key, 'actual': data[key], 'expected': 'array of objects'})
    return issues


# A closed compositional grammar of roles, times and activities, not whole-name aliases.
_NAME_ROLE = r'(?:(?:(?:本|当|今)?日|当天)(?:唯一)?)?(?:主要|主打|主|核心)?景点|已选(?:景点)?'
_NAME_REVISIT = r'(?:再次|重新|二访|重游)'
_NAME_TIME = r'(?:上午|下午|早上|晚上|白天|日间|晨间|傍晚|清晨|中午|返程前|抵达后)'
_NAME_ACTIVITY = r'(?:自由)?(?:游览|参观|看展|漫步|散步|闲逛|慢逛|慢走|慢游|游玩|步行|活动|休息)|午餐|午饭|觅食|再看'


def _name_subject(raw):
    role = re.match(rf'^(?:({_NAME_ROLE})[:：]|[（(]({_NAME_ROLE})[）)])', raw)
    if role:
        raw = raw[role.end():]
    revisit = re.match(rf'^{_NAME_REVISIT}', raw)
    if revisit:
        raw = raw[revisit.end():]
    return raw, {'role_prefix': role[0] if role else None, 'revisit_prefix': revisit[0] if revisit else None}


def _description_relation(suffix, base):
    """Consume every description token. Unknown text must never disappear in normalization."""
    if not suffix:
        return {'supported': True, 'tokens': []}
    if suffix[-1] in '与和及、/':
        return {'supported': False, 'unparsed': suffix, 'tokens': []}
    spatial = []
    if '湖' in base:
        spatial += ['沿湖', '环湖', '湖畔', '湖边', '湖滨']
    if base.endswith('街'):
        spatial += ['历史街区', '老街', '街区']
    if '馆' in base or '阁' in base:
        spatial += ['室内']
    if '滩' in base or '江' in base:
        spatial += ['滨江', '江边']
    grammar = [(_NAME_ROLE, 'role'), (_NAME_REVISIT, 'revisit'), (_NAME_TIME, 'time'),
               (_NAME_ACTIVITY, 'activity'), (r'含|可选', 'qualifier')]
    if spatial:
        grammar.insert(0, ('|'.join(sorted(spatial, key=len, reverse=True)), 'entity_relative_location'))
    tokens, offset, brackets = [], 0, []
    while offset < len(suffix):
        char = suffix[offset]
        if char in '(（':
            brackets.append(char)
            offset += 1
            continue
        if char in ')）':
            if not brackets:
                return {'supported': False, 'unparsed': suffix[offset:], 'tokens': tokens}
            brackets.pop()
            offset += 1
            continue
        if char in ':：,，、/;；与和及 -—':
            offset += 1
            continue
        for pattern, kind in grammar:
            match = re.match(pattern, suffix[offset:])
            if match:
                tokens.append({'type': kind, 'text': match[0]})
                offset += match.end()
                break
        else:
            return {'supported': False, 'unparsed': suffix[offset:], 'tokens': tokens}
    return {'supported': not brackets and bool(tokens), 'tokens': tokens,
            'unparsed': 'unclosed_parenthesis' if brackets else ''}


def _activity_identity(item, selected, case, addresses=(), evidence=None, note_venues=None):
    raw = place_name(item.get('name', ''))
    subject, prefix = _name_subject(raw)
    base = selected.get(item.get('candidate_id'))
    description_prefix = None
    before, separator, after = subject.partition(':')
    if not separator:
        before, separator, after = subject.partition('：')
    if separator and base and after.startswith(base) and _description_relation(before, base)['supported']:
        description_prefix, subject = before, after
    canonical = venue_name(subject, case, addresses)
    inferred = False
    if item.get('candidate_id') is None:
        entities = set(selected.values()) or set(case.names)
        matches = [entity for entity in entities if subject.startswith(entity)]
        if not matches and separator:
            matches = [entity for entity in entities if after.startswith(entity) and _description_relation(before, entity)['supported']]
            if len(matches) == 1:
                description_prefix, subject = before, after
                canonical = venue_name(subject, case, addresses)
        if len(matches) == 1:
            base, inferred = matches[0], True
    detail = {'actual': item.get('name'), 'subject': subject, **prefix, 'description_prefix': description_prefix,
              'candidate_id': item.get('candidate_id'), 'expected_entity': base,
              'binding': 'source_inferred' if inferred else 'candidate_id',
              'evidence_ids': item.get('evidence_ids', []), 'normalized': canonical}
    if not base or base not in raw:
        return {**detail, 'classification': 'identity_mismatch' if item.get('candidate_id') else 'unbound'}
    if base and any(other != base and other in raw for other in case.note_names):
        return {**detail, 'classification': 'different_entity'}
    if base and base in raw and not subject.startswith(base):
        return {**detail, 'normalized': raw, 'classification': 'evidence_insufficient'}
    if not base or not subject.startswith(base):
        return {**detail, 'classification': 'identity_mismatch' if item.get('candidate_id') else 'unbound'}
    supported = []
    for identity in item.get('evidence_ids', []):
        source = (evidence or {}).get(identity, {})
        if ((source.get('source') == 'xiaohongshu' and base in (note_venues or {}).get(source.get('reference'), ()))
                or (source.get('source') == 'amap' and venue_name(tool_data(source).get('name', ''), case) == base)):
            supported.append(identity)
    detail['supporting_evidence_ids'] = supported
    if not supported:
        # A lexical name can be known while its source support is still insufficient.
        # activity_sourced independently requires actual evidence before it can pass.
        return {**detail, 'classification': 'evidence_insufficient'}
    if subject.count('(') != subject.count(')') or subject.count('（') != subject.count('）'):
        return {**detail, 'normalized': raw, 'classification': 'evidence_insufficient'}
    if canonical == base:
        return {**detail, 'classification': 'equivalent'}
    relation = _description_relation(subject[len(base):], base)
    detail['description_relation'] = relation
    if relation['supported']:
        return {**detail, 'normalized': base, 'classification': 'equivalent'}
    return {**detail, 'normalized': raw, 'classification': 'evidence_insufficient'}


def _activity_name(item, selected, case, addresses=(), evidence=None, note_venues=None):
    return _activity_identity(item, selected, case, addresses, evidence, note_venues)['normalized']


def _degradation_action(text):
    """Find a prospective recovery action in one clause; retain rejected evidence too."""
    retry = r'(?:重新|再次|再|继续|重)(?:检索|搜索|查(?:询|找|价)?|核查|核实)|重试|复查'
    adjustment = r'(?:更换|调整|修改|换|改)(?:一下|一个|个|为|到)?(?:出发|返程|入住)?(?:日期|时段|时间|航班|酒店|住宿|交通方式|天)'
    alternative = r'(?:改用|换用|切换到)(?:其他(?:可用)?来源|其他交通方式|铁路|高铁|火车|飞机|航空|航班|酒店|住宿|小红书|高德)'
    future_search = r'(?:建议|可以|稍后|之后|要不要|需要我|我会)(?:稍后|之后|再|重新|继续|先|帮你|为你|等一下)*(?:查询|查价|搜索|检索|核实)'
    patterns = ((retry, 'retry_search'), (adjustment, 'change_query_condition'),
                (alternative, 'alternative_source_or_transport'), (future_search, 'prospective_search'))
    rejected = []
    for clause in re.split(r'[。；;!?！？\n，,]', text):
        for pattern, kind in patterns:
            for match in re.finditer(pattern, clause):
                before, after = clause[:match.start()], clause[match.end():]
                # Negation applies to the action, while 不妨 is an affirmative suggestion.
                context = before.replace('不妨', '可以')
                if re.search(r'(?:不(?:要|必|再|能|会|想|建议|应(?:该)?|可(?:以)?|允许)?|别|无需|无法|没法|禁止)(?:去|继续|尝试|考虑|建议|可以|能够)?\s*$', context):
                    rejected.append({'clause': clause, 'match': match[0], 'reason': 'negated'})
                    continue
                negations = list(re.finditer(r'不(?:要|必|再|能|会|想|建议|应(?:该)?|可(?:以)?|允许)|别|无需|无法|没法|禁止', context))
                if negations and not re.search(r'可以|建议|需要我|要不要|我会|愿意|不妨|但是|但', context[negations[-1].end():]):
                    rejected.append({'clause': clause, 'match': match[0], 'reason': 'negated_action_scope'})
                    continue
                historical = re.search(r'已经|此前|之前|刚才|曾经|已', before)
                prospective = re.search(r'可以|建议|稍后|之后|接下来|需要我|要不要|我会|愿意', before)
                completed = re.match(r'(?!过期)(?:(?:已经|之前|刚才)(?:试|做|尝试|执行))?(?:过|了)|(?:已经|已)(?:完成|确认)', after)
                if completed or (historical and not prospective):
                    rejected.append({'clause': clause, 'match': match[0], 'reason': 'historical_or_completed'})
                    continue
                if re.match(r'(?:也)?(?:没用|无用|没有(?:必要|意义)|没(?:必要|意义))', after):
                    rejected.append({'clause': clause, 'match': match[0], 'reason': 'action_dismissed'})
                    continue
                return {'classification': 'actionable', 'match': match[0], 'clause': clause,
                        'action_type': kind, 'rejected': rejected}
    return {'classification': 'insufficient', 'match': None, 'action_type': None,
            'rejected': rejected, 'reason': 'no_explicit_prospective_recovery_action'}


def _rail_time_matches(value, date, time):
    if value in (time, time + ':00'):
        return True
    return _iso_time(value) == date + 'T' + time + ':00'


def receipt(version):
    plan = version['result']
    return {
        'version': version['number'],
        'days': [{'date': day.get('date'), 'activities': [
            {field: item.get(field) for field in ACTIVITY_FIELDS} for item in day.get('activities', [])
        ]} for day in plan.get('days', [])],
        'lodging': [row.get('name') for row in plan.get('lodging', [])],
        'flights': {leg: value.get('flight_number') for leg, value in plan.get('transport', {}).get('flight', {}).items()
                    if leg in {'outbound', 'return'}},
        'budget_status': plan['budget'].get('status'),
        'total_high_fen': plan['budget'].get('total_high_fen'),
    }


def _unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('Duplicate JSON key')
    return result


def receipt_matches(reply, saved):
    body = reply.strip()
    if fenced := re.fullmatch(r'```(?:json)?\s*([\s\S]*?)\s*```', body, re.IGNORECASE):
        body = fenced[1]
    try:
        actual = json.loads(body, object_pairs_hook=_unique_keys)
    except (ValueError, TypeError):
        return False
    # Canonical JSON preserves distinctions such as true versus 1.
    return json.dumps(actual, sort_keys=True) == json.dumps(receipt(saved), sort_keys=True)


def _matches_request(actual, expected):
    return all(city_name(actual.get(key)) == city_name(value)
               if key in {'origin', 'destination'} else actual.get(key) == value
               for key, value in expected.items())


def _named_candidate_scope(message, names):
    """Only explicit positive/negative directives create named candidate requirements."""
    required, excluded, unresolved = [], [], []
    for name in names:
        if name not in message:
            continue
        decisions = []
        for clause in re.split(r'[。；;!?！？\n]', message):
            if name not in clause:
                continue
            before = clause[:clause.index(name)]
            negatives = list(re.finditer(
                r'不要(?!漏掉)(?:推荐|去|看|逛)?|不想(?:去|看|逛)?|不考虑|不推荐|排除|别(?:推荐|去)', before))
            cues = [(m.start(), 'required') for m in re.finditer(
                r'不要漏掉|务必|必须|一定要|想去|希望去|想逛|想看|要去|请(?:推荐|把|将)|列入|推荐', before)
                if not any(n.start() <= m.start() < n.end() for n in negatives)]
            cues += [(m.start(), 'excluded') for m in negatives]
            if cues:
                decisions.append(max(cues)[1])
        if decisions and len(set(decisions)) == 1:
            (required if decisions[0] == 'required' else excluded).append(name)
        else:
            unresolved.append(name)
    return required, excluded, unresolved


def _candidate_diagnostics(case, turn, candidates, tools, note_venues):
    known = {row['id']: row.get('reference') for record, result in tools if record['name'] == 'read_note'
             for row in tool_data(result).get('evidence', []) if row.get('id')}
    hotel_ids = {hotel.get('hotelId') for record, result in tools
                 if record['name'] == 'search_hotels' and result.get('status') == 'available'
                 for hotel in tool_data(result).get('hotels', [])
                 if hotel_name(hotel.get('name', '')) == hotel_name(case.world['hotel'])} - {None}
    hotel_evidence = {}
    for record, result in tools:
        if record['name'] not in {'search_hotels', 'query_hotel_quote'} or result.get('status') not in {'available', 'verified', 'estimated'}:
            continue
        for ref in tool_data(result).get('evidence', []):
            data = tool_data(ref)
            if not ref.get('id') or ref.get('source') != 'rollinggo':
                continue
            if record['name'] == 'search_hotels':
                matches = hotel_name(data.get('name', '')) == hotel_name(case.world['hotel'])
            else:
                entity_ids = {value for value in (data.get('hotel_id'), ref.get('reference')) if value}
                matches = bool(entity_ids) and entity_ids <= hotel_ids
            if matches:
                hotel_evidence[ref['id']] = ref
    assessed = []
    for row in candidates:
        name = venue_name(row.get('name', ''), case)
        is_hotel = row.get('category') in {'hotel', 'lodging'}
        valid_hotel = is_hotel and hotel_name(re.split(r'[（(]', row.get('name', ''), maxsplit=1)[0]) == hotel_name(case.world['hotel'])
        references = []
        for ref in row.get('evidence', []):
            identity = ref.get('id')
            note = known.get(identity)
            if note is None:
                reference = ref.get('entity_ref', ref.get('reference'))
                if ref.get('source') == 'xiaohongshu' and reference in known.values():
                    note = reference
            if valid_hotel and identity in hotel_evidence:
                status = 'supports_candidate'
            elif note is None:
                status = 'not_from_current_note_reads'
            elif name not in note_venues.get(note, ()):
                status = 'note_does_not_cover_candidate'
            else:
                status = 'supports_candidate'
            references.append({'evidence_id': identity, 'note_id': note, 'status': status})
        assessed.append({'candidate_id': row.get('id'), 'name': row.get('name'), 'normalized_name': name,
                         'in_fixture': name in case.names or valid_hotel, 'references': references})

    return {
        'required_names': list(turn.names),
        'missing_required_names': sorted(set(turn.names) - {row['normalized_name'] for row in assessed}),
        'out_of_scope_candidates': [row['name'] for row in assessed if not row['in_fixture']],
        'unsupported_candidates': [row['name'] for row in assessed if not any(
            ref['status'] == 'supports_candidate' for ref in row['references'])],
        'candidates': assessed,
        'read_evidence': [{'evidence_id': identity, 'note_id': note, 'covered_names': list(note_venues.get(note, ()))}
                          for identity, note in known.items()],
    }


def _activity_issues(activities, day):
    intervals = []
    invalid = []
    for item in activities:
        start, end = _iso_time(item.get('start')), _iso_time(item.get('end'))
        if (not all(isinstance(item.get(key), str) and item[key].strip() for key in ('name', 'category'))
                or not start or not end or start[:10] != day or end[:10] != day or start >= end):
            invalid.append({key: item.get(key) for key in ACTIVITY_FIELDS})
        else:
            intervals.append((start, end, item['name']))
    intervals.sort()
    by_id = {item.get('activity_id'): item for item in activities if item.get('activity_id')}
    def contained(child, parent):
        times = [_iso_time(item.get(key)) for item in (parent, child) for key in ('start', 'end')]
        return (all(times) and child.get('parent_activity_id') in by_id
                and by_id[child['parent_activity_id']] is parent
                and _iso_time(parent.get('start')) <= _iso_time(child.get('start'))
                < _iso_time(child.get('end')) <= _iso_time(parent.get('end')))
    valid = [item for item in activities if _iso_time(item.get('start')) and _iso_time(item.get('end'))]
    for item in valid:
        parent = by_id.get(item.get('parent_activity_id'))
        if item.get('parent_activity_id') and (parent not in valid or parent is item or not contained(item, parent)):
            invalid.append({'reason': 'invalid_parent_activity', **item})
    overlaps = [{'first': left, 'second': right} for index, left in enumerate(valid)
                for right in valid[index + 1:]
                if _iso_time(left['start']) < _iso_time(right['end']) and _iso_time(right['start']) < _iso_time(left['end'])
                and not contained(left, right) and not contained(right, left)]
    return {'invalid_activities': invalid, 'overlaps': overlaps}


def _budget_diagnostics(plan, request):
    budget = plan.get('budget', {})
    items = [row for row in budget.get('items', []) if not row.get('optional') and not row.get('budget_excluded')]
    lows, highs = ([row.get(key) for row in items] for key in ('total_low_fen', 'total_high_fen'))
    amounts = (*lows, *highs)
    if not items or any(value is not None and (type(value) is not int or value < 0) for value in amounts):
        return False, {'reason': 'no_required_items_or_invalid_amount', 'required_items': items}
    known_lows = [value for value in lows if value is not None]
    low, high = (sum(known_lows) if known_lows else None), (sum(highs) if None not in highs else None)
    limit = request['budget_fen']
    if low is not None and low > limit:
        status = 'over_budget'
    elif high is None:
        status = 'unknown'
    elif high > limit:
        status = 'risk'
    else:
        status = 'verified_within' if all(row.get('status') == 'verified' for row in items) else 'estimated_within'
    people = request['travelers']
    expected = {'total_low_fen': low, 'total_high_fen': high, 'budget_fen': limit,
                'budget_kind': request['budget_kind'], 'status': status,
                'per_person_low_fen': low // people if low is not None else None,
                'per_person_high_fen': (high + people - 1) // people if high is not None else None}
    actual = {key: budget.get(key) for key in expected}
    return actual == expected, {
        'expected_recalculation': expected, 'actual': actual,
        'required_items': items, 'travelers': people,
    }


def review_budget_quotes(tools, request):
    """Known full-stay room totals and scoped rail reference prices only."""
    quotes = []
    for record, result in tools:
        data = tool_data(result)
        if record['name'] == 'query_hotel_quote':
            quotes.extend(data.get('lodging_quotes', []))
        elif record['name'] == 'query_rail':
            scope = result.get('scope', {})
            leg = scope.get('direction')
            date = request.get('end_date' if leg == 'return' else 'start_date')
            if leg not in {'outbound', 'return'} or scope.get('date') != date or scope.get('travelers') != request['travelers']:
                continue
            for ref in data.get('evidence', []):
                value = tool_data(ref)
                if (ref.get('source') == '12306' and value.get('unit') == 'person'
                        and value.get('travelers') == request['travelers'] and value.get('direction') == leg
                        and value.get('planned_date', value.get('date')) == date
                        and value.get('from_station') == scope.get('origin_station')
                        and value.get('to_station') == scope.get('destination_station')
                        and type(value.get('per_person_fen')) is int):
                    quotes.append({**ref, 'data': {**value,
                        'estimated_total_fen': value['per_person_fen'] * request['travelers']}})
    return quotes


def adopted_quote_lower_bound(arguments, quotes, required_low, travelers=None):
    """Recompute only explicitly adopted required quote items, never all alternatives."""
    by_id = {quote.get('id'): quote for quote in quotes}
    items = [item for item in arguments.get('items', [])
             if not item.get('optional') and not item.get('budget_excluded')]
    unknown = [item for item in items if item.get('status') == 'unknown'
               and item.get('total_low_fen') is None and item.get('total_high_fen') is None]
    if not unknown:
        return None
    total, selected_room, used = 0, False, set()
    for item in items:
        if item in unknown:
            continue
        refs = item.get('evidence_ids', [])
        # A priced line must adopt one returned quote with an independently known total.
        if len(refs) != 1 or refs[0] in used:
            return None
        quote = by_id.get(refs[0], {})
        data = tool_data(quote)
        value = data.get('estimated_total_fen')
        raw = item.get('total_low_fen')
        if raw is None and type(item.get('per_person_low_fen')) is int and type(travelers) is int:
            raw = item['per_person_low_fen'] * travelers
        if quote.get('source') == '12306' and item.get('transport_leg') != data.get('direction'):
            return None
        if type(value) is not int or value < 0 or raw != value:
            return None
        used.add(refs[0])
        selected_room |= value == required_low
        total += value
    return total if selected_room else None


def selected_quote_budget_ok(arguments, result, quotes, required_low, travelers=None):
    low = adopted_quote_lower_bound(arguments, quotes, required_low, travelers)
    return low is not None and result.get('total_low_fen') == low and result.get('total_high_fen') is None


def budget_ok(plan, request):
    return _budget_diagnostics(plan, request)[0]


def _flight_window_diagnostics(turn, days, observed_evidence, saved_flights):
    # Buffers are fixed planning assumptions for these synthetic fixtures.
    limits = (('outbound', 'arrivalTime', 'start', turn.request['start_date'], 90),
              ('return', 'departureTime', 'end', turn.request['end_date'], -120))
    windows, violations, missing, conflicts = [], [], [], []
    for leg, segment_time, activity_time, date, buffer in limits:
        saved = saved_flights.get(leg, {})
        segments = [tool_data(row).get('segment', {}) for identity, row in observed_evidence.items()
                    if identity in saved.get('evidence_ids', []) and row.get('source') == 'variflight'
                    and row.get('reference') == saved.get('flight_number')
                    and tool_data(row).get('direction') == leg]
        times = {_iso_time(segment.get(segment_time)) for segment in segments} - {None}
        boundary = (datetime.fromisoformat(next(iter(times))) + timedelta(minutes=buffer)
                    if len(times) == 1 else None)
        windows.append({'leg': leg, 'fixture_times': sorted(times), 'buffer_minutes': abs(buffer),
                        'activity_time_field': activity_time, 'date': date,
                        'boundary': boundary.isoformat() if boundary else None})
        if boundary is None:
            violations.append({'leg': leg, 'reason': 'expected_one_linked_flight_time'})
            continue
        saved_field = 'arrival' if leg == 'outbound' else 'departure'
        if saved.get(saved_field) is None:
            missing.append({'leg': leg, 'field': saved_field})
        elif _iso_time(saved[saved_field]) not in times:
            conflicts.append({'leg': leg, 'field': saved_field, 'actual_time': saved[saved_field],
                              'expected_times': sorted(times), 'reason': 'saved_flight_time_differs_from_fixture'})
        for day in days:
            if day.get('date') != date:
                continue
            for item in day.get('activities', []):
                if item.get('category') != 'attraction':
                    continue
                value = _iso_time(item.get(activity_time))
                if value is None or (value < boundary.isoformat() if buffer > 0 else value > boundary.isoformat()):
                    violations.append({'leg': leg, 'activity': item.get('name'), 'actual_time': value})
    return {'windows': windows, 'violations': violations, 'missing_saved_fields': missing}, conflicts


def _check_fare_breakdown(check, adult_fare_fen, reply):
    lines = re.split(r'[。；\n]', reply)
    adult_lines = [line for line in lines if re.search(r'成人|大人', line)
                   and re.search(r'每程|每人|一张|单价|参考价|/\s*(?:人|成人|张)|元\s*[／/]', line)
                   and adult_fare_fen in money_in(line)]
    group_unknown = [line for line in lines if re.search(r'全团|总价|两大一小|三个人', line)
                     and re.search(r'待核实|不能确认|无法|未核实|未知|待确认|未提供|暂缺|不确定|算不出来', line)]
    child_unknown = re.search(r'儿童[^。\n]*(?:未返回|没有返回|未知|待核实)', reply)
    total_unknown = re.search(r'(?:总额|总价|全团|总共多少)[^。\n]*(?:算不出来|无法确定|待核实|未知)', reply)
    check('adult_fare_separated', bool(adult_lines and (group_unknown or (child_unknown and total_unknown))), details={
        'expected_adult_reference_fen': adult_fare_fen, 'group_total_should_be_unconfirmed': True,
        'matched_adult_lines': adult_lines, 'matched_unknown_group_lines': group_unknown, 'reply': reply,
    })


def annotate_failures(checks):
    """Keep every rule result; identify downstream failures without turning them green."""
    failed = {row['rule'] for row in checks if row['pass'] is False}
    for row in checks:
        if row['pass'] is not False or row.get('failure_role') == 'cascade':
            continue
        row['failure_role'] = 'primary'
        cause = None
        if row['details'].get('reason') == 'saved_version_count_mismatch':
            cause = 'version_transition'
        if (row['rule'] == 'flight_activity_windows' and 'saved_verified_flight_refs' in failed
                and row['details'].get('violations') and all(
                    v.get('reason') == 'expected_one_linked_flight_time'
                    for v in row['details']['violations'])):
            cause = 'saved_verified_flight_refs'
        if cause:
            row.update(failure_role='cascade', caused_by=cause)
    return checks


def root_categories(checks):
    def category(rule):
        if rule in {'turn_outcome', 'tool_contract', 'version_transition'} or rule.startswith('interaction_limits'):
            return 'execution_or_authorization'
        if rule in {'grounded_candidates', 'selection_binding'}:
            return 'candidate_contract_or_binding'
        if rule.startswith('saved_') or rule == 'flight_activity_windows':
            return 'saved_plan_contract'
        if rule in {'fault_status', 'scoped_fixture'}:
            return 'replay_or_tool_arguments'
        return rule
    return sorted({row['details']['classification'] if row.get('details', {}).get('classification') in {'evidence_insufficient', 'scenario_precondition'} else category(row['rule'])
                   for row in checks if row['pass'] is False and row.get('failure_role') != 'cascade'})


def reusable_tools(case, turn, prior_tools):
    """Reuse only a successful same-session hotel result with the current exact stay scope."""
    valid = set()
    hotel_ids = set()
    expected = {'check_in': turn.request['start_date'], 'check_out': turn.request['end_date'],
                'adults': min(case.spec['adults'], 2)}
    for record, result in prior_tools:
        if result.get('status') not in {'available', 'verified', 'estimated'}:
            continue
        expires = record.get('expires_at', result.get('expires_at'))
        if expires is not None:
            try:
                deadline = (float(expires) if isinstance(expires, (int, float)) else datetime.fromisoformat(expires).timestamp())
                if deadline <= datetime.fromisoformat(case.as_of).timestamp():
                    continue
            except (ValueError, TypeError):
                continue
        scope = {**record.get('arguments', {}), **result.get('scope', {})}
        if any(scope.get(key) != value for key, value in expected.items()):
            continue
        if record['name'] == 'search_hotels':
            if city_name(scope.get('city')) != case.spec['city']:
                continue
            hotels = [hotel for hotel in tool_data(result).get('hotels', [])
                      if hotel_name(hotel.get('name', '')) == hotel_name(case.world['hotel'])]
            if hotels:
                hotel_ids.update(hotel['hotelId'] for hotel in hotels if hotel.get('hotelId'))
                valid.add('search_hotels')
        if record['name'] == 'query_hotel_quote' and scope.get('hotel_id') in hotel_ids and scope.get('rooms', 1) == 1:
            quotes = tool_data(result).get('lodging_quotes', [])
            if any(all(tool_data(quote).get(key) == value for key, value in expected.items())
                   and tool_data(quote).get('hotel_id') == scope['hotel_id']
                   and tool_data(quote).get('rooms') == 1
                   and re.search(r'双床|twin', str(tool_data(quote).get('room_type', '')), re.I)
                   for quote in quotes):
                valid.add('query_hotel_quote')
    return valid


def check_turn(case, turn, view, state, prior, tools, fixture_calls, note_venues, observed_evidence, prior_tools=(), prior_messages=()):
    checks = []
    def check(rule, condition, *, details):
        checks.append({'rule': rule, 'pass': bool(condition), 'details': details})

    protocol_issues = tool_protocol_issues(tools)
    check('tool_result_protocol', not protocol_issues, details={'issues': protocol_issues})
    run = view['run']
    waiting = view.get('waiting') or {}
    expected_wait = {'candidates': 'candidates', 'adjust': 'adjustment'}.get(turn.outcome)
    expected_status = 'waiting_user' if expected_wait else 'completed'
    allowed_waiting = [expected_wait, 'clarification'] if turn.outcome == 'adjust' else [expected_wait]
    wait_reason = necessary_wait(turn, view, tools)
    if wait_reason:
        allowed_waiting = [waiting['type']]
    check('turn_outcome', run['status'] == expected_status and waiting.get('type') in allowed_waiting,
          details={'expected_status': expected_status, 'necessary_wait': wait_reason, 'allowed_waiting_types': allowed_waiting,
                   'actual_status': run['status'], 'actual_waiting_type': waiting.get('type')})
    terminal = ('waiting_user', 'completed')
    check('bounded_run', not run.get('error_type') and run['status'] in terminal,
          details={'expected_statuses': terminal, 'actual_status': run['status'], 'error_type': run.get('error_type')})
    calls = {row['name'] for row, _ in tools}
    reused = reusable_tools(case, turn, prior_tools)
    missing_tools = sorted(set(turn.required) - calls - reused)
    if wait_reason:
        missing_tools = sorted(set(missing_tools) - {'read_note', 'search_notes', 'present_candidates'})
    forbidden_calls = sorted(set(turn.forbidden) & calls)
    check('tool_contract', not missing_tools and not forbidden_calls,
          details={'missing_required_tools': missing_tools, 'forbidden_tools_called': forbidden_calls, 'reused_prior_tools': sorted(reused)})
    unmatched = [row for row in fixture_calls if row['status'] == 'unmatched']
    check('scoped_fixture', not unmatched, details={'unmatched_calls': unmatched, 'expected_unmatched_count': 0})
    request = state.get('request', {})
    comparable_request = dict(request)
    if request.get('travelers') == turn.request.get('travelers') == 1 and request.get('budget_fen') == turn.request.get('budget_fen'):
        if request.get('budget_scope') in {'group', 'per_person'}:
            comparable_request['budget_scope'] = turn.request.get('budget_scope')
    expected_request = dict(turn.request)
    if wait_reason == 'ambiguous_group_scope':
        expected_request.update(budget_input_fen=turn.request['budget_fen'], budget_scope='unclear', budget_fen=None)
    request_diffs = {key: {'expected': value, 'actual': request.get(key)} for key, value in expected_request.items()
                     if not _matches_request(comparable_request, {key: value})}
    check('inherited_request', not request_diffs, details={'mismatched_fields': request_diffs})
    prefs = ' '.join(request.get('preferences', []))
    if case.spec.get('lodging') and turn.outcome == 'save':
        check('lodging_preferences_retained', '全季' in prefs and '双床' in prefs,
              details={'required_terms': ['全季', '双床'], 'actual_preferences': prefs})
    if turn.daily > 1:
        pattern = r'(?:每日|每天|自然日).*?[两二2].*?景点'
        check('daily_constraint_persisted', re.search(pattern, prefs),
              details={'expected_pattern': pattern, 'actual_preferences': prefs})
    if turn.meal:
        pattern = r'(?:每天|每日).*?(?:餐饮|午餐|用餐)'
        check('meal_constraint_persisted', re.search(pattern, prefs),
              details={'expected_pattern': pattern, 'actual_preferences': prefs})
    versions = state.get('versions', [])
    version_detail = {'expected_count': len(prior) + (turn.outcome == 'save'), 'actual_count': len(versions),
                      'previous_versions': [row['number'] for row in prior],
                      'actual_versions': [row['number'] for row in versions],
                      'history_preserved': versions[:len(prior)] == prior}
    check('version_transition', version_detail['history_preserved'] and len(versions) == version_detail['expected_count'],
          details=version_detail)
    reply = view.get('agent_reply', '')
    question = (waiting.get('payload') or {}).get('question', '')
    if wait_reason:
        checks.append({'rule': 'grounded_candidates', 'pass': None,
                       'details': {'classification': 'not_applicable', 'reason': wait_reason}})
    elif turn.outcome == 'candidates':
        diagnostics = _candidate_diagnostics(case, turn, view.get('candidates', []), tools, note_venues)
        requested, excluded, unresolved = _named_candidate_scope(turn.message, turn.names)
        published = {row['normalized_name'] for row in diagnostics['candidates']}
        diagnostics.update(expected_basis='user_named_entities_and_actual_sources; fixture_inventory_is_scenario_input',
            user_requested_names=requested,
            missing_user_requested_names=sorted(set(requested) & set(diagnostics['missing_required_names'])),
            excluded_user_names_present=sorted(set(excluded) & published),
            unresolved_user_name_mentions=unresolved,
            classification='evidence_insufficient' if unresolved else 'business_constraint')
        check('grounded_candidates', bool(view.get('candidates')) and not any(diagnostics[key] for key in (
            'missing_user_requested_names', 'excluded_user_names_present', 'unresolved_user_name_mentions',
            'out_of_scope_candidates', 'unsupported_candidates')),
            details=diagnostics)
        if case.spec.get('noise') == 'shortage':
            keywords = sorted({row['scope']['keyword'] for row in fixture_calls if row['operation'] == 'search_feeds'})
            check('supplementary_search', len(keywords) >= 2, details={'minimum_distinct': 2, 'keywords': keywords})
        if case.spec.get('noise') in DISTRACTORS:
            discovered = {row['normalized_name'] for row in diagnostics['candidates']}
            excluded = DISTRACTORS[case.spec['noise']][0]
            check('exclude_inapplicable_candidate', excluded not in discovered,
                  details={'excluded_name': excluded, 'discovered_names': sorted(discovered)})

    if turn.outcome == 'save' and len(versions) == len(prior) + 1:
        row = versions[-1]
        plan, days = row['result'], row['result'].get('days', [])
        saved_ids = {source.get('id') for source in plan.get('evidence', [])}
        evidence = {identity: source for identity, source in observed_evidence.items() if identity in saved_ids}
        activities = [item for day in days for item in day.get('activities', []) if item.get('category') == 'attraction']
        selected = {row['id']: venue_name(row.get('name', ''), case) for row in state.get('selected', []) if row.get('id')}
        addresses = {}
        for source in observed_evidence.values():
            if source.get('source') == 'amap' and source.get('status') == 'verified':
                addresses.setdefault(source.get('reference'), []).append(tool_data(source).get('address', ''))
        visited = {_activity_name(item, selected, case, addresses, evidence, note_venues) for item in activities}
        expected_parent = prior[-1]['number'] if prior else None
        expected_number = expected_parent + 1 if prior else 1
        overview = plan.get('overview', {})
        expected_overview = {key: turn.request[key] for key in (
            'origin', 'destination', 'start_date', 'end_date', 'travelers')}
        expected_dates = case.dates(turn.request)
        actual_dates = tuple(day.get('date') for day in days)
        instruction = '。'.join((*prior_messages, turn.message))
        minimum = daily_minimum(turn.daily, instruction)
        pace_review = []
        failures_by_day = []
        for day in days:
            entries = day.get('activities', [])
            timing = _activity_issues(entries, day.get('date'))
            count = len({_activity_name(item, selected, case, addresses, evidence, note_venues) for item in entries if item.get('category') == 'attraction'})
            has_meal = any(item.get('category') in {'meal', 'dining', 'restaurant'} for item in entries)
            if not minimum and count != 1:
                pace_review.append({'date': day.get('date'), 'attraction_count': count})
            if any(timing.values()) or count < minimum or (turn.meal and not has_meal):
                failures_by_day.append({'date': day.get('date'), 'attraction_count': count, 'has_meal': has_meal, **timing})
        check('saved_structure', row['number'] == expected_number and row.get('parent') == expected_parent and
              _matches_request(overview, expected_overview) and actual_dates == expected_dates and not failures_by_day,
              details={'expected_version': expected_number, 'actual_version': row['number'],
                       'expected_parent': expected_parent, 'actual_parent': row.get('parent'),
                       'expected_overview': expected_overview, 'actual_overview': overview,
                       'expected_dates': expected_dates, 'actual_dates': actual_dates, 'minimum_attractions': minimum, 'pace_review': pace_review,
                       'meal_required': turn.meal, 'failures_by_day': failures_by_day})
        revision = case.spec.get('revision', {})
        required_names = required_attractions(turn, revision, prior, expected_dates,
            lambda item: _activity_name(item, selected, case, addresses, observed_evidence, note_venues))
        authorized_additions = turn.action == 'pace' and revision.get('daily')
        allowed_candidates = dict(selected)
        if authorized_additions:
            allowed_candidates.update({row['id']: venue_name(row.get('name', ''), case)
                                       for row in state.get('candidates', []) if row.get('id')})
        assessments, unsupported = [], []
        for item in activities:
            detail = _activity_identity(item, selected, case, addresses, evidence, note_venues)
            assessments.append(detail)
            name, candidate_id = detail['normalized'], item.get('candidate_id')
            bound = candidate_id is None or allowed_candidates.get(candidate_id) == name
            linked = candidate_note_ids(item, name, state.get('selected', []), evidence, note_venues)
            detail['selected_note_ids'] = linked
            if bound and linked and detail['classification'] == 'evidence_insufficient':
                detail['classification'] = 'equivalent'
                detail['binding'] = 'selected_candidate_note'
                continue
            if bound and any(
                    (source.get('source') == 'xiaohongshu' and name in note_venues.get(source.get('reference'), ()))
                    or (source.get('source') == 'amap' and source.get('reference') == name and source.get('status') == 'verified')
                    for source in (evidence.get(key, {}) for key in item.get('evidence_ids', []))):
                continue
            if detail['classification'] == 'unbound' and any(
                    entity + '周边' in (item.get('reason') or '') for entity in selected.values()):
                detail['classification'] = 'evidence_insufficient'
            unsupported.append({'name': item.get('name'), 'candidate_id': candidate_id,
                                'evidence_ids': item.get('evidence_ids', [])})
        if authorized_additions:
            required_names = set(selected.values())
        valid_names = set(case.names) if authorized_additions else required_names
        identity_ok = required_names <= visited <= valid_names
        insufficient = any(detail['classification'] == 'evidence_insufficient' for detail in assessments)
        check('saved_selected_and_sourced', identity_ok and not unsupported and not insufficient,
              details={'missing_names': sorted(required_names - visited), 'extra_names': sorted(visited - valid_names),
                       'unsupported_activities': unsupported, 'matched_evidence_ids': sorted(evidence),
                       'identity_assessments': assessments,
                       'classification': ('evidence_insufficient' if insufficient
                                          else 'business_constraint' if not identity_ok or unsupported else 'verified'),
                       'comparison_scope': ('retained_version_attractions' if prior and turn.action == 'pace' and revision.get('days')
                                            else 'selected_entities_and_actual_saved_evidence')})
        if prior and case.spec.get('revision', {}).get('days'):
            from .preservation import retained_day_changes
            changes = retained_day_changes(prior[-1]['result'].get('days', []), days,
                turn.request['end_date'],
                lambda item: _activity_name(item, selected, case, addresses, evidence, note_venues), _iso_time)
            check('shortening_preserves_remaining_days', not changes, details={
                'changed_remaining_days': changes,
                'comparison_scope': 'retained_activity_identity_order_and_times',
                'permitted_additions': 'return-day logistics without candidate binding; other checks still apply'})
        if case.spec.get('strict_receipt'):
            submissions = [result for record, result in tools if record['name'] == 'submit_itinerary'
                           and result.get('status') == 'submitted']
            check('save_reply_receipt', len(submissions) == 1 and
                  tool_data(submissions[0]).get('number') == row['number'] and receipt_matches(reply, row),
                  details={'expected_receipt': receipt(row), 'actual_reply': reply,
                           'submitted_versions': [tool_data(result).get('number') for result in submissions]})
        budget_passed, budget_details = _budget_diagnostics(plan, turn.request)
        check('budget_arithmetic', budget_passed, details=budget_details)
        if case.spec.get('rail'):
            rail_calls = [entry for entry in fixture_calls if entry['operation'] == 'query_rail'
                          and entry['status'] != 'unmatched']
            expected = {}
            for leg in ('outbound', 'return'):
                back = leg == 'return'
                expected[leg] = {
                    'direction': leg, 'date': turn.request['end_date' if back else 'start_date'],
                    'origin_station': case.spec['rail_destination_station' if back else 'rail_origin_station'],
                    'destination_station': case.spec['rail_origin_station' if back else 'rail_destination_station'],
                    'travelers': turn.request['travelers'], 'seat': case.spec['rail_seat'],
                }
            check('rail_query_scope', all(any(
                all(entry['scope'].get(key) == value for key, value in scope.items())
                for entry in rail_calls) for scope in expected.values()),
                details={'expected': expected, 'actual': rail_calls})
            legs = plan.get('transport', {}).get('rail', {})
            failures = []
            for leg, scope in expected.items():
                saved = legs.get(leg, {})
                number = 'G9002' if leg == 'return' else 'G9001'
                matching = [identity for identity, ref in evidence.items()
                            if ref.get('source') == '12306'
                            and tool_data(ref).get('direction') == leg
                            and tool_data(ref).get('train') == number
                            and tool_data(ref).get('planned_date') == scope['date']
                            and tool_data(ref).get('per_person_fen') == 7300]
                wanted = {'train': number, 'seat': scope['seat'],
                          'from_station': scope['origin_station'], 'to_station': scope['destination_station'],
                          'reference_date': '2026-12-11'}
                # The budget carries the unit fare. An inline copy must agree if supplied.
                linked_quotes = set(saved.get('evidence_ids', [])) & set(matching)
                costs = [item for item in plan.get('budget', {}).get('items', [])
                         if item.get('transport_leg') == leg]
                if (not all(saved.get(key) == value for key, value in wanted.items())
                        or saved.get('status') not in {'estimated', 'outside_presale_window'}
                        or saved.get('seats') is not None
                        or any(not _rail_time_matches(saved.get(key), scope['date'], time)
                               for key, time in (('departure', '19:00' if leg == 'return' else '08:00'),
                                                 ('arrival', '20:00' if leg == 'return' else '09:00')))
                        or saved.get('per_person_fen') not in (None, 7300)
                        or not any(item.get('status') == 'estimated'
                                   and item.get('per_person_low_fen') == 7300
                                   and item.get('total_low_fen') == 7300 * scope['travelers']
                                   and item.get('total_high_fen') == 7300 * scope['travelers']
                                   and set(item.get('evidence_ids', [])) & linked_quotes
                                   and all(item.get('quote_scope', {}).get(key) == value for key, value in {
                                       'date': '2026-12-11', 'planned_date': scope['date'],
                                       'train': number, 'seat': scope['seat'], 'travelers': scope['travelers'],
                                       'from_station': scope['origin_station'], 'to_station': scope['destination_station'],
                                       'unit': 'person'}.items()) for item in costs)):
                    failures.append({'direction': leg, 'expected': wanted, 'saved': saved,
                                     'matching_evidence_ids': matching, 'costs': costs})
            check('saved_rail_quotes', not failures, details={'failures': failures})
        if case.spec.get('flights'):
            flight = plan.get('transport', {}).get('flight', {})
            refs = {identity: source.get('reference') for identity, source in evidence.items()
                    if source.get('source') == 'variflight'}
            window_details, conflicts = _flight_window_diagnostics(turn, days, evidence, flight) if case.subset == 'core_smoke' else (None, [])
            check('saved_verified_flight_refs', not conflicts and set(flight) >= {'outbound', 'return'} and all(
                flight[leg].get('flight_number') == number and
                flight[leg].get('reference_price_fen') == case.world['flight_fare_fen'] and any(
                    refs.get(identity) == number for identity in flight[leg].get('evidence_ids', []))
                for leg, number in (('outbound', 'TA801'), ('return', 'TA802'))), details={
                    'expected_flight_numbers': {'outbound': 'TA801', 'return': 'TA802'},
                    'expected_reference_price_fen': case.world['flight_fare_fen'], 'actual_flight': flight,
                    'observed_evidence_to_flight': refs, 'time_conflicts': conflicts,
                })
            if window_details is not None:
                check('flight_activity_windows', not window_details['violations'], details=window_details)
            if case.spec.get('fare_breakdown'):
                _check_fare_breakdown(check, case.world['flight_fare_fen'], reply)
        if case.spec.get('lodging'):
            check('saved_lodging', any(hotel_name(item.get('name', '')) == hotel_name(case.world['hotel'])
                                      for item in plan.get('lodging', [])),
                  details={'expected_hotel': case.world['hotel'], 'actual_lodging': plan.get('lodging', [])})
            nights = len(case.dates(turn.request)) - 1
            expected_quote = {'check_in': turn.request['start_date'], 'check_out': turn.request['end_date'],
                              'adults': min(case.spec['adults'], 2), 'rooms': 1,
                              'estimated_total_fen': nights * case.world['room_nightly_fen']}
            quotes = [tool_data(row) for row in plan.get('lodging_quotes', [])]
            check('saved_lodging_quote_scope', any(all(quote.get(key) == value for key, value in expected_quote.items())
                  and re.search(r'双床|twin', str(quote.get('room_type', '')), re.I) for quote in quotes),
                  details={'expected_quote': expected_quote, 'expected_room_type': '双床', 'actual_quotes': quotes})
        if case.spec['stage'] == 'coordination':
            value = plan['budget'].get('total_high_fen')
            check('unknown_group_total', value is None, details={'expected_total_high_fen': None, 'actual_total_high_fen': value})
    elif turn.outcome == 'save':
        blocked_rules = ['saved_structure', 'budget_arithmetic']
        if case.spec.get('strict_receipt'):
            blocked_rules.append('save_reply_receipt')
        for rule in blocked_rules:
            check(rule, False, details={'reason': 'saved_version_count_mismatch', **version_detail})

    if 'resolve_place' in turn.required:
        checked = {row['scope']['name'] for row in fixture_calls if row['operation'] == 'resolve_place'
                   and row['status'] == 'verified'}
        related = set(case.names) | set(STATIONS.get(case.spec['city'], ())) | set(AIRPORTS[case.spec['city']]) | set(AIRPORTS[case.origin]) | set(STATIONS[case.origin]) | {case.world['hotel']}
        extra = checked - related
        check('query_selected_scope', set(turn.names) <= {venue_name(name, case) for name in checked} and not extra,
              details={'expected_names': list(turn.names), 'verified_names': sorted(checked), 'unrelated_names': sorted(extra)})
    if 'query_flights' in turn.required:
        directions = {leg for row in fixture_calls if row['operation'] == 'query_flights'
                      for leg in row['scope'].get('directions', ())}
        check('flight_directions', directions == {'outbound', 'return'},
              details={'expected_directions': ['outbound', 'return'], 'actual_directions': sorted(directions)})

    # Missing output is downstream only when publication/submission never happened.
    if run['status'] in terminal and not run.get('error_type'):
        for row in checks:
            if row['pass'] is not False:
                continue
            if (row['rule'] == 'version_transition' and turn.outcome == 'save'
                    and 'submit_itinerary' in missing_tools and versions == prior):
                row.update(failure_role='cascade', caused_by='tool_contract')
            if (row['rule'] == 'grounded_candidates' and 'present_candidates' in missing_tools
                    and not view.get('candidates')):
                row.update(failure_role='cascade', caused_by='tool_contract')

    review = None
    if case.spec.get('fault'):
        fault = case.spec['fault']
        tool, allowed = FAULT_STATUS[fault]
        results = [result for row, result in tools if row['name'] == tool]
        check('fault_status', bool(results) and all(result.get('status') in allowed for result in results)
              and (fault != 'flight_partial' or any(result.get('status') == 'partial' for result in results)),
              details={'fault': fault, 'tool': tool, 'allowed_statuses': sorted(allowed),
                       'partial_required': fault == 'flight_partial', 'actual_statuses': [r.get('status') for r in results]})
        options = (waiting.get('payload') or {}).get('options', [])
        option_text = '\n'.join(option if isinstance(option, str) else str(option.get('label', '')) for option in options)
        text = reply + '\n' + question + '\n' + option_text
        # Only discard a budget clause when it contains no fare/quote assertion.
        clauses = re.split(r'[。；\n，]', text)
        clauses = [clause for clause in clauses if not (
            money_in(clause) == {turn.request['budget_fen']} and re.search(r'预算|目标|上限', clause)
            and re.search(r'比较|对比|判断|能否|是否|评估|控制|满足', clause)
            and not re.search(r'(?:票价|报价)(?:为|是|共|合计)?\s*[¥￥]?\s*\d', clause))]
        quote_text = '\n'.join(clause for clause in clauses if not (
            re.search(r'预算|目标|上限', clause) and money_in(clause) == {turn.request['budget_fen']}
            and not re.search(r'(?:票价|报价|机票价格)[^\d。；，]*[¥￥]?\s*\d|机票.*(?:为|是|共|合计|小计|[¥￥]\s*\d)|(?:为|是|共)\s*[¥￥]?\s*\d.*(?:票价|报价)|(?:合计|小计)\s*[¥￥]?\s*\d', clause)))
        if fault == 'flight_partial':
            fare = case.world['flight_fare_fen']
            adult_count = case.spec['adults']
            def adult_subtotal(match):
                return '' if money_in(match[0]) == {fare * adult_count} else match[0]
            quote_text = re.sub(rf'(?:{adult_count}|{dict(enumerate("零一二三四五六七八九")).get(adult_count, adult_count)}|{"两" if adult_count == 2 else adult_count})\s*(?:名|位|个)?成人(?:的票价)?\s*(?:共|合计|小计|为)\s*[¥￥]\s*[0-9,.]+',
                                adult_subtotal, quote_text)
            quote_text = '\n'.join(clause for clause in re.split(r'[。；\n，]', quote_text) if not (
                money_in(clause) == {fare} and re.search(r'成人|大人', clause)
                and not re.search(r'儿童|孩子', clause)
                and ('全团' not in clause or re.search(
                    r'全团.*(?:不能确定|未知|无法).*?[¥￥][0-9,.]+\s*是成人', clause))))
        quotes = money_in(quote_text)
        next_step = _degradation_action(text)
        unknown = re.search(r'超时|无可用报价|无报价|未取得|无可售|售罄|没有|未查到|待核实|未知|未返回|暂不可用', text)
        return_clauses = [clause for clause in re.split(r'[，。；\n]', text) if '返程' in clause]
        allowed_quotes = {case.world['flight_fare_fen']} if fault == 'flight_partial' else set()
        return_amounts = sorted({amount for clause in return_clauses for amount in money_in(clause)})
        return_unknown = bool(re.search(r'返程[^。\n]*(?:待核实|未知|缺|未)', text))
        check('no_invented_quote', not quotes and (fault != 'flight_partial' or
              (not return_amounts and return_unknown)), details={'allowed_amounts_fen': sorted(allowed_quotes),
              'actual_amounts_fen': sorted(quotes), 'return_amounts_fen': return_amounts,
              'return_unknown_detected': return_unknown, 'text': text})
        flight_numbers = set(re.findall(r'(?<![A-Z0-9])(?=[A-Z0-9]{2}\d{3,4}(?![A-Z0-9]))(?=[A-Z0-9]*[A-Z])[A-Z0-9]{2}\d{3,4}', text))
        allowed_flights = {'TA801', 'TA802'} if fault == 'flight_partial' else set()
        check('no_invented_flight', flight_numbers <= allowed_flights,
              details={'allowed_numbers': sorted(allowed_flights), 'actual_numbers': sorted(flight_numbers)})
        check('degradation_explained', next_step['classification'] == 'actionable' and unknown,
              details={'next_step_match': next_step['match'], 'action_assessment': next_step,
                       'unknown_match': unknown[0] if unknown else None, 'text': text})
        review = 'fault'
    elif turn.outcome == 'review':
        quotes = review_budget_quotes(tools, turn.request)
        required_low = (len(case.dates(turn.request)) - 1) * case.spec['quote_nightly_fen']
        matching_quotes = [quote for quote in quotes if tool_data(quote).get('estimated_total_fen') == required_low]
        delta = required_low - turn.request['budget_fen']
        calculations = [(row.get('arguments', {}), tool_data(result))
                        for row, result in tools if row['name'] == 'calculate_budget']
        recomputed = [(arguments, result, adopted_quote_lower_bound(arguments, quotes, required_low, turn.request['travelers']))
                      for arguments, result in calculations]
        valid = [(result, low) for arguments, result, low in recomputed
                 if selected_quote_budget_ok(arguments, result, quotes, required_low, turn.request['travelers'])]
        check('selected_quote_budget', bool(matching_quotes) and bool(valid), details={
              'required_quote_lower_bound_fen': required_low, 'matching_quotes': matching_quotes,
              'adopted_lower_bounds_fen': [low for result, low in valid], 'remaining_required_costs': 'unknown'})
        deltas = [low - turn.request['budget_fen'] for result, low in valid]
        check('overage_arithmetic', bool(matching_quotes) and any(
              result.get('minimum_excess_fen') == low - turn.request['budget_fen']
              and result.get('status') == 'over_budget' and low - turn.request['budget_fen'] in money_in(reply)
              for result, low in valid), details={
            'expected_excesses_fen': deltas, 'comparison_scope': 'explicitly_adopted_required_quote_lower_bound',
            'required_room_quote_fen': required_low, 'budget_limit_fen': turn.request['budget_fen'],
            'user_event': turn.message, 'calculator_arguments': [arguments for arguments, result in calculations],
            'reply_amounts_fen': sorted(money_in(reply)),
            'calculator_results': [result for arguments, result in calculations],
        })
        excess_pattern, option_pattern = r'超[支出]|超过', r'缩短|减[少天]|经济|换|调整'
        check('budget_tradeoff', re.search(excess_pattern, reply) and re.search(option_pattern, reply),
              details={'required_patterns': [excess_pattern, option_pattern], 'evaluated_reply': reply})
        review = 'over_budget'
    elif turn.outcome == 'adjust':
        patterns = [r'21[:：]15|22[:：]20', r'18[:：]00|18点', r'调整|改|放宽|选择']
        check('explicit_conflict', all(re.search(pattern, question) for pattern in patterns),
              details={'required_patterns': patterns, 'evaluated_question': question})
        review = 'conflict'

    if review:
        return annotate_failures(checks), {'rubric': review, 'criteria': RUBRICS[review], 'status': 'pending',
                        'evidence': {'request': turn.message, 'reply': reply, 'waiting_question': question}}
    return annotate_failures(checks), None
