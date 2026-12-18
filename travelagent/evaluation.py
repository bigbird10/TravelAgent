"""Local phase-seven evidence and rules. Only projected facts leave the reader."""

import re

FACT_VERSION = 1
RULE_VERSIONS = {
    'history_compare_write': 1,
    'save_claim_without_write': 1,
    'hard_budget_contradiction': 1,
    'preference_trip_stalled': 1,
    'daily_attraction_minimum': 1,
    'independent_activity_overlap': 1,
}
FINISHED = frozenset({'waiting_user', 'completed', 'failed', 'cancelled', 'interrupted'})
WITHIN = frozenset({'verified_within', 'estimated_within'})
BUDGET_STATUSES = WITHIN | {'no_budget', 'unknown', 'risk', 'over_budget'}
SOURCE_FAILURES = {
    'timeout', 'unauthorized', 'rate_limited', 'unavailable', 'error',
    'cancelled',
}
_HISTORY_COMPARE = re.compile(
    r'比较已保存的第([1-9][0-9]{0,8})版和第([1-9][0-9]{0,8})版。'
    r'(?:只回复(?:(?!保存|新增|修改|调整|重排)[^，,。！？\n]){1,80}[，,。])?不保存新版本。?'
)
_SAVE_SENTENCE = re.compile(
    r'(?:已保存|已新增)(?:本轮)?(?:(?:新(?:的)?)?行程)?'
    r'(?:[ 　]*(?:第([1-9][0-9]{0,8})版|[Vv]([1-9][0-9]{0,8})))?[。！!]'
)


def compare_intent(event_type, payload, versions):
    if event_type != 'compare':
        return False
    message = payload.get('message')
    if set(payload) - {'message', 'revision', 'version'}:
        return None
    if isinstance(message, str) and len(message) <= 200:
        match = _HISTORY_COMPARE.fullmatch(message.strip())
        if match:
            numbers = {int(number) for number in match.groups()}
            available = {item['number'] for item in versions
                         if isinstance(item, dict) and type(item.get('number')) is int}
            requested = payload.get('version')
            if (len(numbers) == 2 and numbers <= available
                    and (requested is None or (type(requested) is int and requested in numbers))):
                return True
    return None


def reply_facts(reply, preference_receipt=None):
    if not isinstance(reply, str):
        return {}
    stripped = reply.strip()
    if preference_receipt and stripped == preference_receipt:
        return {'save_claim': False, 'reply_empty': True}
    if preference_receipt and stripped.startswith(preference_receipt + '\n\n'):
        stripped = stripped[len(preference_receipt):].strip()
    first_sentence = re.split(r'(?<=[。！!])|\n', stripped, maxsplit=1)[0]
    match = _SAVE_SENTENCE.fullmatch(first_sentence)
    if match and (any(match.groups()) or '行程' in first_sentence):
        number = next((int(number) for number in match.groups() if number), None)
        return {'save_claim': True, 'claimed_version': number, 'reply_empty': False}
    return {'save_claim': None if re.search(r'保存|新增|已生成', stripped) else False,
            'reply_empty': not stripped}


def budget_context(request):
    """The confirmed budget at submission. The normalized limit is already group-wide."""
    if not isinstance(request, dict):
        return {}
    context = {'version': FACT_VERSION}
    for name in ('budget_fen', 'travelers'):
        if type(request.get(name)) is int and request[name] >= (1 if name == 'travelers' else 0):
            context[name] = request[name]
    kind = request.get('budget_kind')
    context['budget_kind'] = kind if kind in ('hard', 'target') else None
    scope = request.get('budget_scope', 'group')
    context['scope'] = scope if scope in ('group', 'per_person') else None
    context['cny'] = request.get('budget_currency', 'CNY') == 'CNY'
    return context


def quote_applies(scope, travelers, overview):
    if scope is None:
        return True
    if not isinstance(scope, dict):
        return False
    if 'travelers' in scope and (not travelers or scope['travelers'] != travelers):
        return False
    if scope.get('date') and scope.get('planned_date') and scope['date'] != scope['planned_date']:
        return False
    start, end = overview.get('start_date'), overview.get('end_date')
    for field in ('date', 'planned_date', 'check_in', 'check_out'):
        value = scope.get(field)
        if value and not (isinstance(value, str) and isinstance(start, str)
                          and isinstance(end, str) and start <= value <= end):
            return False
    return True


def budget_facts(version, *, include_upper=False):
    from .suggestion import ItinerarySubmissionError, calculate_budget

    result = version.get('result')
    context = version.get('evaluation_budget')
    facts = {'number': version['number']}
    if not isinstance(result, dict) or not isinstance(context, dict) or context.get('version') != FACT_VERSION:
        return {**facts, 'reason': 'missing_submission_budget'}
    budget = result.get('budget')
    if not isinstance(budget, dict):
        return {**facts, 'reason': 'missing_submission_budget'}
    if result.get('status') in ('conditional', 'conflict'):
        return {**facts, 'outside': 'conditional_or_conflict'}
    kind, limit = context.get('budget_kind'), context.get('budget_fen')
    if kind != 'hard':
        return {**facts, 'outside': 'no_confirmed_hard_limit'}
    if (type(limit) is not int or limit < 0 or context.get('cny') is not True
            or context.get('scope') not in ('group', 'per_person')
            or (context['scope'] == 'per_person' and not context.get('travelers'))):
        return {**facts, 'reason': 'invalid_budget_basis'}
    status = budget.get('status')
    if not isinstance(status, str) or status not in BUDGET_STATUSES:
        return {**facts, 'reason': 'missing_budget_status'}
    items = budget.get('items')
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        return {**facts, 'reason': 'missing_budget_items'}
    required = [item for item in items if item.get('optional') is not True and item.get('budget_excluded') is not True]
    overview = result.get('overview')
    overview = overview if isinstance(overview, dict) else {}
    if any(item.get('conditions') or item.get('condition')
           or not quote_applies(item.get('quote_scope'), context.get('travelers'), overview)
           for item in required):
        return {**facts, 'reason': 'conditional_cost'}
    try:
        computed = calculate_budget(items, context)
    except ItinerarySubmissionError:
        return {**facts, 'reason': 'invalid_budget_items'}
    low = computed['total_low_fen']
    if low is None or any(item.get('total_low_fen') is None and item.get('per_person_low_fen') is not None
                          and not context.get('travelers') for item in required):
        return {**facts, 'reason': 'unknown_required_lower_bound'}
    # A partial nonnegative lower bound can prove excess. It cannot prove absence of excess.
    incomplete = any(item['total_low_fen'] is None
                     for item in computed['items']
                     if item.get('optional') is not True and item.get('budget_excluded') is not True)
    if include_upper:
        facts['upper_fen'] = computed['total_high_fen']
    return {**facts, 'status': status, 'lower_fen': low, 'limit_fen': limit,
            'scope': context['scope'], 'incomplete': incomplete}


def assess(rule, facts):
    if rule in ('daily_attraction_minimum', 'independent_activity_overlap'):
        from .itinerary_evaluation import assess_itinerary
        return assess_itinerary(rule, facts)
    status, versions = facts['run_status'], facts['versions']
    numbers = {item['number'] for item in versions}
    if rule == 'history_compare_write':
        if facts['event_type'] is None:
            return 'insufficient', 'missing_event'
        if facts['event_type'] != 'compare':
            return 'not_applicable', 'other_event'
        if facts.get('pure_compare') is not True:
            return 'insufficient', 'unverified_compare_intent'
        if versions:
            return 'hit', 'comparison_appended_version'
        if not facts['version_history_complete']:
            return 'insufficient', 'incomplete_version_history'
        return 'pass', 'no_version_appended'

    if rule == 'save_claim_without_write':
        if status != 'completed':
            return 'not_applicable', 'not_completed'
        claim = facts.get('save_claim')
        if claim is None:
            return 'insufficient', 'unverified_save_claim'
        if not claim:
            return 'not_applicable', 'no_save_claim'
        claimed_version = facts.get('claimed_version')
        matching = bool(numbers) if claimed_version is None else claimed_version in numbers
        if matching:
            return 'pass', 'matching_version'
        if not facts['version_history_complete']:
            return 'insufficient', 'incomplete_version_history'
        return 'hit', 'no_matching_write'

    if rule == 'hard_budget_contradiction':
        budgets = facts['budgets']
        if not budgets:
            return (('not_applicable', 'no_version') if facts['version_history_complete']
                    else ('insufficient', 'incomplete_version_history'))
        if any(item.get('status') in WITHIN and item['lower_fen'] > item['limit_fen'] for item in budgets):
            return 'hit', 'lower_bound_exceeds_limit'
        if (not facts['version_history_complete'] or any('reason' in item or (
                item.get('status') in WITHIN and item['incomplete']) for item in budgets)):
            return 'insufficient', 'incomplete_budget_evidence'
        if all('outside' in item for item in budgets):
            return 'not_applicable', 'no_applicable_budget'
        return 'pass', 'no_lower_bound_contradiction'

    if rule == 'preference_trip_stalled':
        if facts['event_type'] is None:
            return 'insufficient', 'missing_event'
        if facts['preference_decision'] != 'approve' or status not in {'completed', 'waiting_user'}:
            return 'not_applicable', 'not_applicable_confirmation'
        if facts.get('preference_outcome') in {'conflict', 'rejected'} or facts.get('trip_pending') is False:
            return 'not_applicable', 'no_successful_mixed_confirmation'
        if facts.get('preference_outcome') != 'applied' or facts.get('trip_pending') is not True:
            return 'insufficient', 'unverified_confirmation_link'
        if versions or facts.get('trip_wait') is True:
            return 'pass', 'travel_progress_committed'
        if facts['source_failure'] is True:
            return 'insufficient', 'source_failure_needs_review'
        if facts['source_failure'] is None:
            return 'insufficient', 'missing_diagnostics'
        if facts.get('reply_empty') is not True or not facts['version_history_complete']:
            return 'insufficient', 'unverified_travel_progress'
        if status != 'completed' or not facts.get('tool_activity_known') or facts['tool_count']:
            return 'insufficient', 'unverified_travel_progress'
        return 'hit', 'confirmation_receipt_only'

    raise ValueError('Unknown evaluation rule')
