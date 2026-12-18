"""Compare retained arrangements independently of new return-day logistics."""

import re


def retained_day_changes(before, after, end_date, identity, timestamp):
    def key(item):
        return (identity(item), item.get('category'), timestamp(item.get('start')),
                timestamp(item.get('end')))

    def return_logistics(item):
        return (not item.get('candidate_id')
                and item.get('category') in {'transfer', 'transport', 'checkout'}
                and bool(re.search(r'退房|返程|回程|前往.*(?:站|机场)|→', item.get('name', ''))))

    old = {day['date']: day.get('activities', []) for day in before}
    changes = {}
    for day in after:
        date = day['date']
        original = [key(item) for item in old.get(date, [])]
        remaining = list(original)
        extra, matched = [], []
        for item in day.get('activities', []):
            item_key = key(item)
            if remaining and item_key == remaining[0]:
                matched.append(remaining.pop(0))
            elif date == end_date and return_logistics(item):
                extra.append({'name': item.get('name'), 'category': item.get('category')})
            else:
                matched.append(item_key)
        if matched != original or remaining:
            changes[date] = {'before': original, 'after_retained': matched,
                             'missing': remaining, 'allowed_return_logistics': extra}
    removed = [date for date in old if date <= end_date and date not in {day['date'] for day in after}]
    for date in removed:
        changes[date] = {'reason': 'retained_date_missing'}
    return changes
