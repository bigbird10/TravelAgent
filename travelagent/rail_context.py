"""Rail model projection and application review window; never refreshes a quote."""
from datetime import datetime
from time import time

REVIEW_SECONDS = 30 * 60


def _timestamp(value):
    try:
        parsed = datetime.fromisoformat(value)
        return parsed.timestamp() if parsed.tzinfo is not None else None
    except (ValueError, TypeError, OverflowError):
        return None


def rail_freshness(queried_at, expires_at=None, *, now=None):
    now = time() if now is None else now
    original = _timestamp(queried_at)
    if original is None:
        return {'freshness_status': 'unknown'}
    deadline = original + REVIEW_SECONDS
    if isinstance(expires_at, (int, float)):
        deadline = min(deadline, expires_at)
    return {'freshness_expires_at': deadline,
            'freshness_status': 'within_window' if original <= now < deadline else 'unknown' if now < original else 'stale'}


def departure_status(value, now):
    departure = _timestamp(value)
    return 'unknown' if departure is None else 'departed' if departure <= now else 'upcoming'


def project_rail_result(result, reference=None, expires_at=None, *, now=None):
    from .structured_context import _match, _business, _light, _same
    now = time() if now is None else now
    if not isinstance(result, dict) or not isinstance(result.get('data'), dict):
        return result
    output = {**result, 'data': dict(result['data'])}
    data = output['data']
    scope = output.get('scope') if isinstance(output.get('scope'), dict) else {}
    if reference is not None:
        output['result_reference'] = reference
    expiry = expires_at if expires_at is not None else result.get('expires_at')
    if expiry is not None:
        output['expires_at'] = expiry
    output.pop('freshness_expires_at', None)
    output.update(rail_freshness(result.get('queried_at'), expiry, now=now))
    refs = data.get('evidence', [])
    if not isinstance(refs, list):
        return output
    mapped, issues = set(), 0
    batch = bool(refs and all(isinstance(ref, dict) and ref.get('source', output.get('source')) == '12306' for ref in refs))
    if batch:
        output['source'] = '12306'
    meta = dict(output.get('meta') or {})
    all_rows = [row for group in ('options', 'reference_options') for row in (data.get(group) if isinstance(data.get(group), list) else []) if isinstance(row, dict)]
    for key, expected in (('currency', 'CNY'), ('unit', 'person')):
        if all_rows and all(row.get(key, meta.get(key)) == expected for row in all_rows) and meta.get(key, expected) == expected:
            meta[key] = expected
    departed = 0
    for group in ('options', 'reference_options'):
        if not isinstance(data.get(group), list):
            continue
        rows = []
        for item in data[group]:
            if not isinstance(item, dict):
                rows.append(item)
                issues += 1
                continue
            # Already projected rows are identified by their saved ID, not position.
            business = {key: value for key, value in item.items() if key != 'departure_status'}
            ref = _match(business, refs, 'query_rail')
            if ref is None:
                rows.append(item)
                issues += 1
                continue
            card = {**_business(business), 'evidence_id': ref['id']}
            for key in ('currency', 'unit'):
                if key in card and key in meta and _same(card[key], meta[key]):
                    card.pop(key)
            for key in ('direction', 'travelers'):
                if key in card and key in scope and _same(card[key], scope[key]):
                    card.pop(key)
            if group == 'reference_options' and card.get('planned_date') == scope.get('date'):
                card.pop('planned_date', None)
            if batch and card.get('status') == ref.get('status'):
                card.pop('status', None)
            card['departure_status'] = departure_status(card.get('departure'), now)
            departed += card['departure_status'] == 'departed'
            rows.append(card)
            mapped.add(ref['id'])
        data[group] = rows
    if 'evidence' in data:
        data['evidence'] = [_light(ref, batch) if isinstance(ref, dict) and ref.get('id') in mapped else ref for ref in refs]
    if meta:
        output['meta'] = meta
    coverage = data.get('coverage')
    if isinstance(coverage, dict) and any(key in coverage for key in ('departure_from', 'departure_until')):
        compact = {key: value for key, value in coverage.items() if key not in {'departure_from', 'departure_until', 'queried_dates'}
                   and (key not in {'inventory_unknown_trains', 'unavailable_dates', 'fare_errors'} or value)}
        dates = coverage.get('queried_dates')
        if dates and (len(dates) > 1 or coverage.get('unavailable_dates')):
            compact['queried_dates'] = dates
        lower, upper = coverage.get('departure_from'), coverage.get('departure_until')
        # Preserve normalized bounds whenever they cannot be reconstructed exactly.
        expected_lower = f"{scope.get('date')}T{scope.get('departure_from', '00:00')}:00+08:00"
        expected_upper = f"{scope.get('date')}T{scope.get('departure_until', '23:59')}:00+08:00"
        if (lower, upper) != (expected_lower, expected_upper) or not scope.get('departure_from') or not scope.get('departure_until'):
            compact['effective_window'] = {key: value for key, value in (('departure_from', lower), ('departure_until', upper)) if value is not None}
        data['coverage'] = compact
    warnings = [row for row in (output.get('warnings') or []) if not (isinstance(row, dict) and row.get('category') == 'query_rail'
                and row.get('code') in {'evidence_mapping_unavailable', 'quote_review_required', 'departure_passed'})]
    for code, count in (('evidence_mapping_unavailable', issues), ('departure_passed', departed),
                        ('quote_review_required', int(output['freshness_status'] != 'within_window'))):
        if count:
            warnings.append({'category': 'query_rail', 'code': code, 'count': count})
    if warnings:
        output['warnings'] = warnings
    else:
        output.pop('warnings', None)
    if output.get('missing') == []:
        output.pop('missing')
    return output
