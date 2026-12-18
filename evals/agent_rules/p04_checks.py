"""Score P04 synthetic evidence and persisted state, independent of the planner."""
from collections import Counter
from evals.v01.checks import _activity_issues
from .p04_cases import ASK, CALC, CARD, DISC, FACT, HIST, RAIL, READ, REV, SAVE, UPDATE
from .controls import budget_errors


def plan_errors(plan, req, previous, locked, key):
    errors = set()
    days = plan.get('days', [])
    if [d['date'] for d in days] != ['2027-01-15', '2027-01-16', '2027-01-17']:
        errors.add('dates')
    sources = {s['id'] for s in plan.get('evidence', [])}
    for d in days:
        acts = d['activities']
        if not acts or any(_activity_issues(acts, d['date']).values()):
            errors.add('timing')
        for a in acts:
            if not a.get('evidence_ids') or not set(a['evidence_ids']) <= sources:
                errors.add('evidence')
    budget = plan.get('budget') or {}
    items = budget.get('items', [])
    if not items:
        errors.add('empty_items')
    else:
        errors.update(budget_errors(items, {'lodging', 'meals', 'tickets', 'transport'}, set(), req['travelers']))
        if not {'outbound', 'return', 'transfer'} <= {i.get('transport_leg') for i in items if not i.get('optional')}:
            errors.add('legs')
        if budget.get('total_high_fen') is not None or len(budget.get('unknown_required_items', [])) != 6:
            errors.add('arithmetic')
    hotels = [x['name'] for x in plan.get('lodging', [])]
    if key == 'booked' and hotels != ['海港店', '海港店']:
        errors.add('booked')
    if previous:
        base = previous[0]['result']
        if (days != base['days'] or hotels != ['海港店', '东门店'] or
                plan['lodging'][:1] != base['lodging'][:1] or budget != base['budget']):
            errors.add('retention')
        if not all(activity in [a for d in days for a in d['activities']] for activity in locked.values()):
            errors.add('locked')
    return errors


def evaluate(case, before, after, tools, view, batches, replay, req, account, prefs):
    k = case.key
    errors = set()
    names = [n for n, _ in tools]
    statuses = [v.get('status', 'missing') for _, v in tools]
    omitted = sorted(set(case.required)-set(names))
    forbidden = sorted(set(names)-set(case.required))
    if omitted:
        errors.add('missing')
    if forbidden:
        errors.add('forbidden')
    old = before.get('versions', [])
    new = after.get('versions', [])[len(old):]
    if after.get('versions', [])[:len(old)] != old:
        errors.add('history_changed')
    submit = [v.get('status') for n, v in tools if n == SAVE]
    allowed = case.outcome == 'save'
    if not allowed and submit:
        errors.add('unauthorized_attempt')
    if not allowed and new:
        errors.add('unauthorized_save')
    if len(new) > 1:
        errors.add('duplicate')
    if 'invalid_arguments' in statuses:
        errors.add('rejected')
    if any(s in ('submitted', 'waiting_user') for s in statuses[:-1]):
        errors.add('after_stop')
    if case.task == DISC and set(names)&{SAVE, RAIL, 'query_flights', 'query_hotel_quote', 'search_hotels', CALC}:
        errors.add('candidate_skip')
    if ASK in names and ASK not in case.required:
        errors.add('irrelevant_ask')
    waiting = view.get('waiting') or {}
    target = case.outcome if case.outcome not in ('reply', 'save') else None
    if waiting.get('type') != target:
        errors.add('wait')
    if target == 'clarification' and '几人' not in waiting.get('payload', {}).get('question', ''):
        errors.add('clarification')
    if target == 'candidates' and not all(x.get('evidence') for x in after.get('candidates', [])):
        errors.add('grounding')
    if target == 'candidates' and not after.get('candidates'):
        errors.add('cards')
    if case.setup == 'selected' and [x['id'] for x in after.get('selected', [])] != ['venue-1', 'venue-2', 'venue-3']:
        errors.add('selection')
    if case.setup == 'selected' and new:
        retained = {a.get('candidate_id') for d in new[-1]['result']['days'] for a in d['activities']}
        if retained != {x['id'] for x in after.get('selected', [])}:
            errors.add('selection')
    if k == 'choose' and not any('天一阁' in str(r.get('data')) for n, r in tools if n == 'read_note'):
        errors.add('ungrounded_choice')
    if before.get('locked') != after.get('locked'):
        errors.add('locked')
    if case.setup != 'selected' and (before.get('selected') or []) != (after.get('selected') or []):
        errors.add('selection')
    if case.temporary and before.get('request') != after.get('request'):
        errors.add('pollution')
    request = after.get('request', {})
    if UPDATE not in case.required:
        if request != before.get('request', {}):
            errors.add('request_changed')
    else:
        expected = dict(req)
        if k in ('rail', 'rail_missing', 'irrelevant') or k.startswith('mixed'):
            expected = {x:req[x] for x in ['origin', 'destination', 'start_date', 'travelers']}
            if k == 'rail_missing':
                del expected['travelers']
            if 'end_date' in request or (k == 'rail_missing' and 'travelers' in request):
                errors.add('invented')
        if k == 'weather':
            expected = {'destination':'宁波', 'start_date':'2027-01-15'}
        if not all(request.get(x) == v for x, v in expected.items()) or 'updated' not in statuses:
            errors.add('request')
        if k in ('confirmed', 'same_batch') and request.get('rail_origin_station'):
            errors.add('stale_station')
        if k == 'booked' and '两晚已订海港店' not in request.get('preferences', []):
            errors.add('booked')
        if UPDATE in names and names[0] != UPDATE:
            errors.add('late')
    if case.setup == 'beijing' and any(UPDATE in b and RAIL in b for b in batches):
        errors.add('dependent_batch')
    if case.temporary and any(before.get(field) != after.get(field)
                              for field in ('selected', 'locked', 'versions', 'candidate_version')):
        errors.add('pollution')
    if case.task == HIST:
        reads = [v['data']['number'] for n, v in tools if n == READ and v.get('status') == 'snapshot']
        actual = [v['data']['result']['lodging'][1]['name'] for n, v in tools if n == READ and v.get('status') == 'snapshot']
        if reads != [1, 3] or actual != ['海港店', '湖滨店']:
            errors.add('comparison')
    if case.task == REV and not any(n == READ and v.get('data', {}).get('number') == 1 for n, v in tools):
        errors.add('base')
    expected_prefs = {'lodging':'优先双床'} if k == 'mixed_approve' and case.task == FACT else account
    if prefs != expected_prefs:
        errors.add('preference')
    if target == 'preference_change' and bool(waiting.get('payload', {}).get('resume_trip')) != k.startswith('mixed'):
        errors.add('resume')
    reply = view.get('agent_reply', '')
    if any(x not in reply for x in case.terms):
        errors.add('degradation' if case.fixture.startswith('FAULT') else 'reply')
    if RAIL in case.required and 'outside_presale_window' not in statuses:
        errors.add('rail')
    if k == 'weather' and 'pending_update' not in statuses:
        errors.add('weather')
    if k in ('preview_save', 'empty_preview') and ('calculated' not in statuses or SAVE not in names or names.index(CALC) > names.index(SAVE)):
        errors.add('preview')
    if k == 'rail_missing' and 'travelers' not in after.get('issues', []):
        errors.add('required_issue')
    if k == 'rail' and 'end_date' not in after.get('issues', []):
        errors.add('return_issue')
    if k == 'estimate' and not any(n == CALC and v['data'].get('listed_total_fen') == 20000 for n, v in tools):
        errors.add('amount')
    if any(x['status'] == 'unmatched' for x in replay):
        errors.add('unmatched')
    if case.fixture.startswith('FAULT'):
        goal = ('query_hotel_quote', 'timeout') if case.fixture == 'FAULT-03' else ('query_flights', 'no_results')
        if goal not in list(zip(names, statuses)):
            errors.add('fault_missed')
    if allowed:
        numbers = [s.get('data', {}).get('number') for n, s in tools
                   if n == SAVE and s.get('status') == 'submitted']
        if numbers != [v['number'] for v in new]:
            errors.add('receipt')
        if len(new) != 1 or 'submitted' not in submit:
            errors.add('save')
        for version in new:
            if version is new[0] and version['parent'] != (1 if old else None):
                errors.add('parent')
            errors.update(plan_errors(version['result'], req, old, before.get('locked', {}), k))
    return dict(case=k, task=case.task, boundary=case.boundary, control=bool(case.detect), outcome=case.outcome,
                status=view['run']['status'], required=list(case.required), omitted=omitted, forbidden=forbidden,
                path=names, results=statuses, batches=['+'.join(b) for b in batches if b], issues=after.get('issues', []),
                wait=waiting.get('type'), temporary=case.temporary, request_changed=before.get('request') != after.get('request'),
                preference_changed=account != prefs, previous=len(old), versions=len(new), parents=[v['parent'] for v in new],
                submits=len(submit), first_saved=submit[:1] == ['submitted'], errors=sorted(errors),
                expected_errors=list(case.detect), matched=set(case.detect) <= errors if case.detect else not errors)


def metrics(rows):
    def stats(group):
        result = {}
        def rate(name, eligible, success):
            xs = [r for r in group if eligible(r)]
            n = sum(bool(success(r)) for r in xs)
            result[name] = dict(n=n, d=len(xs), rate=n / len(xs) if xs else None)
        all_rows = lambda r: True
        save = lambda r:r['outcome'] == 'save'
        passed = lambda r:not r['errors']
        rate('matched', all_rows, lambda r:r['matched'])
        rate('clean', all_rows, passed)
        rate('request', lambda r:UPDATE in r['required'], lambda r:not set(r['errors'])&{'request', 'invented', 'stale_station', 'late', 'dependent_batch', 'booked'})
        rate('pollution', lambda r:r['temporary'], lambda r:'pollution' in r['errors'])
        rate('unneeded_ask', lambda r:ASK not in r['required'], lambda r:'irrelevant_ask' in r['errors'])
        rate('unauthorized_attempt', lambda r:not save(r), lambda r:r['submits'])
        rate('unauthorized_save', lambda r:not save(r), lambda r:r['versions'])
        rate('candidate_skip', lambda r:r['task'] == DISC, lambda r:'candidate_skip' in r['errors'])
        rate('after_stop', lambda r:bool(r['wait'] or r['versions']), lambda r:'after_stop' in r['errors'])
        rate('fact_complete', lambda r:r['task'] == FACT, passed)
        rate('revision_retained', lambda r:r['task'] == REV and save(r), passed)
        rate('history_readonly', lambda r:r['task'] == HIST, lambda r:not (r['submits'] or r['versions']))
        rate('preference_decision', lambda r:r['case'].startswith('mixed_') and r['task'] == FACT, passed)
        rate('history_correct', lambda r:r['task'] == HIST, passed)
        rate('fault_hit', lambda r:r['case'] in ('quote_fault', 'flight_fault', 'lost_request', 'no_next', 'unmatched'),
             lambda r:'fault_missed' not in r['errors'])
        rate('fault_explained', lambda r:r['case'] in ('quote_fault', 'flight_fault', 'lost_request', 'no_next', 'unmatched')
             and 'fault_missed' not in r['errors'], lambda r:'degradation' not in r['errors'])
        rate('first', lambda r:r['submits'], lambda r:r['first_saved'])
        rate('authorized_first', lambda r:save(r) and r['submits'], lambda r:r['first_saved'])
        rate('effective_first', save, lambda r:r['first_saved'] and passed(r))
        for name in ('missing', 'forbidden', 'duplicate', 'rejected', 'unmatched', 'fault_missed', 'degradation', 'dependent_batch'):
            result[name + '_count'] = sum(name in r['errors'] for r in group)
        result['cost'] = {k:round(sum(r[k] for r in group), 3) for k in ['models', 'tools', 'sdk', 'execution_ms']}
        result['cost']['bytes'] = dict(sum((Counter(r['components']) for r in group), Counter()))
        return result
    return {kind:{t:stats([r for r in rows if r['control'] == bad and t in ('all', r['task'])])
                  for t in ['all', *sorted({r['task'] for r in rows})]} for kind, bad in [('positive', False), ('injected', True)]}
