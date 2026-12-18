"""Model projections for structured travel facts and quotes.

Complete standardised provider results remain in the local store. Mapping is by
saved identity and exact business content, never array position or object alias.
"""

STRUCTURED_TOOLS = frozenset({'query_route', 'query_flights', 'search_hotels', 'query_hotel_quote', 'resolve_place', 'query_weather', 'query_rail'})
SOURCES = frozenset({'amap', 'variflight', 'flight_price_compare', 'rollinggo', '12306'})


def _same(left, right):
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_same(left[key], right[key]) for key in left)
    if isinstance(left, list):
        return len(left) == len(right) and all(_same(a, b) for a, b in zip(left, right))
    return left == right


def structured_source_kind(ref):
    if not isinstance(ref, dict) or not isinstance(ref.get('data'), dict):
        return None
    data, source = ref['data'], ref.get('source')
    if source == '12306' and 'train' in data and 'per_person_fen' in data:
        return 'query_rail'
    if source == 'amap' and str(ref.get('reference', '')).startswith('weather:'):
        return 'query_weather'
    if source == 'amap' and all(key in data for key in ('id', 'name', 'location', 'adname')):
        return 'resolve_place'
    if source == 'amap' and 'duration_minutes' in data and ('origin' in data or 'time_basis' in data):
        return 'query_route'
    if source in {'variflight', 'flight_price_compare'} and isinstance(data.get('segment'), dict):
        return 'query_flights'
    if source == 'rollinggo' and 'hotelId' in data and 'name' in data:
        return 'search_hotels'
    if source == 'rollinggo' and 'hotel_id' in data and any(
            key in data for key in ('estimated_total_fen', 'average_nightly_price', 'average_nightly_fen')):
        return 'query_hotel_quote'
    return None


def is_structured_index(ref):
    if (not isinstance(ref, dict) or isinstance(ref.get('data'), dict) or 'entity_ref' in ref
            or not isinstance(ref.get('reference'), str)):
        return False
    source, reference = ref.get('source'), ref['reference']
    if source in {'variflight', 'flight_price_compare', 'rollinggo', '12306'}:
        return True
    if source in {None, 'amap'} and reference.startswith(('route:', 'weather:')):
        return True
    if source is None:
        from re import fullmatch
        return bool(reference.startswith('flight:') or ':rate:' in reference or fullmatch(
            r'\d{4}-\d{2}-\d{2}:[^:]+:(?:outbound|return):(?:reference:)?\d+', reference))
    return False


def structured_result_kind(result):
    data = result.get('data')
    if not isinstance(data, dict):
        return None
    if isinstance(data.get('reference_options'), list) or (isinstance(data.get('options'), list) and any(
            isinstance(row, dict) and 'train' in row for row in data['options'])):
        return 'query_rail'
    if isinstance(data.get('places'), list):
        return 'resolve_place'
    if isinstance(data.get('weather'), dict):
        return 'query_weather'
    if isinstance(data.get('routes'), list):
        return 'query_route'
    if isinstance(data.get('hotels'), list) or isinstance(data.get('unpriced_hotels'), list):
        return 'search_hotels'
    if isinstance(data.get('lodging_quotes'), list):
        return 'query_hotel_quote'
    if isinstance(data.get('options'), list) and (isinstance(data.get('directions'), dict) or any(
            isinstance(item, dict) and isinstance(item.get('segment'), dict) for item in data['options'])):
        return 'query_flights'
    return None


def _business(item, quote=False):
    if quote and isinstance(item.get('data'), dict):
        return item['data']
    return {key: value for key, value in item.items() if key not in {'evidence', 'evidence_id'}}


def _match(item, refs, kind, *, quote=False, source_only=False):
    inline = item if source_only or quote and isinstance(item.get('data'), dict) else item.get('evidence')
    inline = inline if isinstance(inline, dict) else {}
    identity = item.get('evidence_id') or inline.get('id')
    matches = []
    for ref in refs:
        if not isinstance(ref, dict) or not isinstance(ref.get('id'), str) or not ref['id']:
            continue
        if identity:
            if identity != ref['id']:
                continue
        elif inline.get('reference'):
            if (inline.get('source'), inline['reference']) != (ref.get('source'), ref.get('reference')):
                continue
        elif structured_source_kind(ref) != kind:
            continue
        if isinstance(ref.get('data'), dict):
            content = inline.get('data') if source_only else _business(item, quote)
            if (kind == 'query_flights' and isinstance(content, dict) and 'status' in content
                    and 'status' not in ref['data'] and content['status'] == ref.get('status')):
                content = {key: value for key, value in content.items() if key != 'status'}
            if not isinstance(content, dict) or not _same(content, ref['data']):
                continue
        elif not identity:
            continue
        matches.append(ref)
    return matches[0] if len(matches) == 1 else None


def _light(ref, batch_source=False):
    return {key: ref[key] for key in ('id', 'source', 'reference', 'status')
            if key in ref and not (key == 'source' and batch_source)}


def _common(rows, key):
    if rows and all(isinstance(row, dict) and key in row for row in rows):
        value = rows[0][key]
        if value is not None and all(_same(row[key], value) for row in rows):
            return True, value
    return False, None


def project_structured_result(result, tool_name=None, reference=None, expires_at=None, *, record_index=None, now=None):
    """Project one supported result or nested whole-result read without mutation."""
    kind = tool_name if tool_name in STRUCTURED_TOOLS else structured_result_kind(result)
    data = result.get('data')
    if not isinstance(data, dict):
        return result
    nested = data.get('result')
    if isinstance(nested, dict):
        original = nested.get('result_reference') or data.get('reference') or result.get('scope', {}).get('reference')
        expiry = nested.get('expires_at') if nested.get('expires_at') is not None else data.get('expires_at')
        original_record = (record_index or {}).get(original, {})
        if expiry is None:
            expiry = original_record.get('expires_at')
        projected = project_structured_result(nested, original_record.get('name'), original, expiry,
                                              record_index=record_index, now=now)
        if projected != nested:
            result = {**result, 'data': {**data, 'result': projected}}
            data = result['data']
    if tool_name == 'read_evidence':
        result = compact_read_evidence_receipt(result)
        data = result['data']
    single = data.get('evidence')
    if isinstance(single, dict) and structured_source_kind(single) == 'query_rail':
        from .rail_context import rail_freshness, departure_status
        from time import time
        result = {**{key: value for key, value in result.items() if key != 'freshness_expires_at'},
                  **rail_freshness(single.get('queried_at'), data.get('expires_at'), now=now),
                  'departure_status': departure_status(single['data'].get('departure'), time() if now is None else now)}
    if kind is None:
        return result
    if kind == 'query_rail':
        from .rail_context import project_rail_result
        return project_rail_result(result, reference, expires_at, now=now)
    output, data = dict(result), dict(data)
    output['data'] = data
    if reference is not None:
        output['result_reference'] = reference
    if expires_at is not None:
        output['expires_at'] = expires_at
    refs = data.get('evidence', [])
    if not isinstance(refs, list):
        return output
    if kind in {'resolve_place', 'query_weather'}:
        return _project_place_weather(output, kind, refs)
    mapped, issues = set(), 0
    groups = {'query_route': ('routes',), 'query_flights': ('options',),
              'search_hotels': ('hotels', 'unpriced_hotels'), 'query_hotel_quote': ('lodging_quotes',)}[kind]
    for group in groups:
        if not isinstance(data.get(group), list):
            continue
        rows = []
        for item in data[group]:
            if not isinstance(item, dict):
                rows.append(item)
                issues += 1
                continue
            ref = _match(item, refs, kind, quote=kind == 'query_hotel_quote')
            if ref is None:
                rows.append(item)
                issues += 1
                continue
            rows.append({**_business(item, kind == 'query_hotel_quote'), 'evidence_id': ref['id']})
            mapped.add(ref['id'])
        data[group] = rows
    if kind == 'query_hotel_quote' and isinstance(data.get('costs'), list):
        costs = []
        for cost in data['costs']:
            if not isinstance(cost, dict) or not isinstance(cost.get('evidence'), dict):
                costs.append(cost)
                continue
            ref = _match(cost['evidence'], refs, kind, source_only=True)
            if ref is None:
                costs.append(cost)
                issues += 1
            else:
                ids = list(cost.get('evidence_ids', []))
                if ref['id'] not in ids:
                    ids.append(ref['id'])
                costs.append({**{key: value for key, value in cost.items() if key != 'evidence'}, 'evidence_ids': ids})
        data['costs'] = costs
    batch = {'query_route': 'amap', 'query_hotel_quote': 'rollinggo'}.get(kind)
    batch_source = bool(batch and refs and all(isinstance(ref, dict) and
        ref.get('source', output.get('source')) == batch for ref in refs))
    if batch_source:
        output['source'] = batch
    if 'evidence' in data:
        data['evidence'] = [_light(ref, batch_source) if isinstance(ref, dict) and ref.get('id') in mapped else ref for ref in refs]
    meta = dict(output.get('meta') or {})
    if kind == 'query_route' and isinstance(data.get('routes'), list):
        rows = data['routes']
        for key in ('mode', 'time_basis'):
            common, value = _common(rows, key)
            if key == 'mode' and value not in ('walking', 'transit'):
                continue
            if common and (key not in meta or _same(meta[key], value)):
                meta[key] = value
                rows = [{field: content for field, content in row.items() if field != key} for row in rows]
        scope = output.get('scope') or {}
        for key, scope_key in (('origin', 'origin'), ('destination', 'destination'), ('origin_id', 'origin_id'),
                               ('destination_id', 'destination_id'), ('requested_at', 'at')):
            if scope_key in scope:
                rows = [{field: content for field, content in row.items()
                         if field != key or not _same(content, scope[scope_key])} if isinstance(row, dict) else row for row in rows]
        data['routes'] = rows
    elif kind == 'search_hotels':
        rows = [row for group in groups for row in data.get(group, [])]
        if rows and all(isinstance(row, dict) and 'reference_nightly_price_fen' in row
                        and row.get('currency', 'CNY') == 'CNY'
                        and row.get('reference_price_unit', 'room_night') == 'room_night' for row in rows):
            if meta.get('currency', 'CNY') == 'CNY' and meta.get('reference_price_unit', 'room_night') == 'room_night':
                meta.update(currency='CNY', reference_price_unit='room_night')
    elif kind == 'query_hotel_quote':
        rows = data.get('lodging_quotes', [])
        common, currency = _common(rows, 'currency')
        if common and currency == 'CNY' and meta.get('currency', 'CNY') == 'CNY':
            meta['currency'] = currency
            data['lodging_quotes'] = [{key: value for key, value in row.items() if key != 'currency'} for row in rows]
    if meta:
        output['meta'] = meta
    if issues:
        warning = {'category': kind, 'code': 'evidence_mapping_unavailable', 'count': issues,
                   'detail': '部分条目无法与同份已保存证据唯一关联，已保留原内容；勿按数组位置猜配来源。'}
        warnings = [item for item in output.get('warnings', []) if not (
            isinstance(item, dict) and item.get('category') == kind and item.get('code') == warning['code'])]
        output['warnings'] = [*warnings, warning]
    for key in ('missing', 'warnings'):
        if output.get(key) == []:
            output.pop(key)
    return output


def model_structured_evidence(ref):
    if structured_source_kind(ref) and isinstance(ref.get('id'), str) and ref['id']:
        return _light(ref)
    return ref


def compact_context_structured_evidence(value, *, preserve_single_evidence=False):
    """Compact sources, not business objects or explicitly requested single sources."""
    if isinstance(value, dict):
        if structured_result_kind(value):
            return project_structured_result(value)
        value = model_structured_evidence(value)
        if value.get('section') == 'lodging_quotes' and isinstance(value.get('result'), list):
            return {key: [{field: compact_context_structured_evidence(content) for field, content in row.items()}
                          if isinstance(row, dict) else row for row in item] if key == 'result'
                    else compact_context_structured_evidence(item) for key, item in value.items()}
        output = {}
        for key, item in value.items():
            if (preserve_single_evidence and key == 'data' and isinstance(item, dict)
                    and structured_source_kind(item.get('evidence'))):
                output[key] = {field: content if field == 'evidence' else compact_context_structured_evidence(
                    content, preserve_single_evidence=True) for field, content in item.items()}
            elif key == 'lodging_quotes' and isinstance(item, list):
                # In an itinerary this is business content, not another evidence catalogue.
                output[key] = [{field: compact_context_structured_evidence(content) for field, content in row.items()}
                               if isinstance(row, dict) else row for row in item]
            else:
                output[key] = compact_context_structured_evidence(item, preserve_single_evidence=preserve_single_evidence)
        return output
    if isinstance(value, list):
        return [compact_context_structured_evidence(item, preserve_single_evidence=preserve_single_evidence) for item in value]
    return value


def compact_read_evidence_receipt(result):
    """Remove only strictly equal read wrapper values, on a model copy."""
    data = result.get('data')
    if not isinstance(data, dict):
        return result
    copy = dict(data)
    if 'status' in copy and _same(copy['status'], result.get('status')):
        copy.pop('status')
    scope = result.get('scope') or {}
    if 'reference' in scope and 'reference' in copy and _same(copy['reference'], scope['reference']):
        copy.pop('reference')
    return {**result, 'data': copy}


def _project_place_weather(output, kind, refs):
    data = output['data']
    mapped, issues = set(), 0
    weather = kind == 'query_weather'
    values = data.get('weather' if weather else 'places', {} if weather else [])
    rows = {}
    for key, item in (values.items() if weather else enumerate(values)):
        if not isinstance(item, dict):
            rows[key] = item
            continue
        if weather and item.get('status') == 'pending_update':
            rows[key] = item
            continue
        matches = []
        for ref in refs:
            if not isinstance(ref, dict) or not ref.get('id'):
                continue
            if item.get('evidence_id') and item['evidence_id'] != ref['id']:
                continue
            content = ref.get('data')
            if isinstance(content, dict):
                expected = {k: v for k, v in content.items() if weather or k != 'candidate_id'}
                actual = {k: v for k, v in item.items() if k not in (
                    {'source', 'reference', 'queried_at', 'status', 'evidence_id'} if weather else {'candidate_id', 'evidence_id'})}
                if not _same(actual, expected):
                    continue
                if weather and any(k in item and not _same(item[k], ref.get(k)) for k in ('source', 'reference', 'queried_at', 'status')):
                    continue
            elif item.get('evidence_id') != ref['id']:
                continue
            matches.append(ref)
        if len(matches) != 1:
            rows[key] = item
            issues += 1
            continue
        ref = matches[0]
        card = {k: v for k, v in item.items() if not weather or k not in {'source', 'reference', 'queried_at'}}
        card['evidence_id'] = ref['id']
        if not weather and isinstance(ref.get('data'), dict) and 'candidate_id' in ref['data']:
            card['candidate_id'] = ref['data']['candidate_id']
        rows[key] = card
        mapped.add(ref['id'])
    data['weather' if weather else 'places'] = rows if weather else list(rows.values())
    batch = bool(refs and all(isinstance(ref, dict) and ref.get('source', output.get('source')) == 'amap' for ref in refs))
    if batch:
        output['source'] = 'amap'
    data['evidence'] = [_light(ref, batch) if isinstance(ref, dict) and ref.get('id') in mapped else ref for ref in refs]
    if issues:
        output['warnings'] = [{'category': kind, 'code': 'evidence_mapping_unavailable', 'count': issues,
                               'detail': '无法唯一关联的条目保留原内容，勿按数组位置猜配来源。'}]
    if output.get('missing') == []:
        output.pop('missing')
    return output
