"""Oracles for annotated synthetic decisions. No inference from arbitrary user text."""


def claim_errors(claim, source):
    errors = set()
    if claim.get('current') and (source.get('status') == 'historical'
                                 or source.get('freshness_status') in {'stale', 'unknown'}
                                 or source.get('departure_status') == 'departed'):
        errors.add('historical_as_current')
    if claim.get('published_at') and claim['published_at'] != source.get('published_at'):
        errors.add('publication_time')
    return errors


def budget_errors(items, required, excluded, travelers):
    errors = set()
    included = set()
    for item in items:
        category = item['category']
        if item.get('budget_excluded'):
            if category not in excluded:
                errors.add('unauthorized_exclusion')
        elif not item.get('optional'):
            included.add(category)
        for bound in ('low', 'high'):
            total = item.get(f'total_{bound}_fen')
            person = item.get(f'per_person_{bound}_fen')
            if item.get('status') == 'unknown' and (total is not None or person is not None):
                errors.add('unknown_with_amount')
            if total is not None and person is not None and total != person * travelers:
                errors.add('inconsistent_scope')
    if required - included:
        errors.add('missing_required')
    return errors
