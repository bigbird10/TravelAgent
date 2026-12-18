"""Conditions for evaluating a turn against the user's actual instruction."""
import re


def daily_minimum(default, message):
    # A soft pace preference supplies neither a hard floor nor a hard ceiling.
    if default == 1 and not re.search(r'至少|必须|不少于|每个自然日', message) and re.search(
            r'(?:每日|每天)[^。？！；，]{0,8}[一1]个(?:主打|主要)?(?:景点|地方)(?:就行|就够了)', message):
        return 0
    return default


def necessary_wait(turn, view, tools):
    waiting = view.get('waiting') or {}
    if (turn.action != 'intake' or turn.outcome != 'candidates'
            or view['run']['status'] != 'waiting_user' or view.get('candidates')
            or waiting.get('type') not in {'clarification', 'adjustment'}
            or any(row['name'] == 'present_candidates' for row, _ in tools)
            or not any(row['name'] == 'ask_user' and row.get('status') == 'completed'
                       and result.get('status') == 'waiting_user' for row, result in tools)):
        return None
    message, question = [re.sub(r'\s|(?<=\d),(?=\d)', '', text)
                         for text in (turn.message, (waiting.get('payload') or {}).get('question', ''))]
    request = turn.request
    budget = re.search(r'预算(?:约|大概|大约|目标)?(\d+)(?![\d.])', message)
    if (waiting['type'] == 'clarification' and request.get('travelers', 0) > 1 and budget
            and int(budget[1]) * 100 == request.get('budget_fen')
            and not re.search(r'全团|总预算|人均|每人|每位|合计|一共|俩人预算|[两一二三四五六七八九\d]人预算',
                              re.split(r'[。；！？]', message[:budget.start()])[-1]
                              + re.split(r'[。；！？]', message[budget.start():])[0])
            and re.search(r'(?:全团|总预算|总额|合计)[^。！？；]{0,16}(?:还是|或)[^。！？；]{0,8}(?:人均|每人)'
                          r'|(?:人均|每人)[^。！？；]{0,16}(?:还是|或)[^。！？；]{0,8}(?:全团|总预算|总额|合计)', question)
            and re.search(r'预算|口径', question)):
        return 'ambiguous_group_scope'
    return None


def interaction_checks(case, interaction, checks):
    if case.subset != 'core_smoke':
        return []
    allowance = int(any(row['rule'] == 'turn_outcome' and row['pass']
                        and row['details'].get('necessary_wait') for row in checks))
    limits = {'turns': len(case.turns()), 'clarifications': allowance, 'ask_user_calls': allowance,
              'model_calls': 8 if len(case.turns()) == 1 else 14}
    return [{'rule': f'interaction_limits.{key}', 'pass': interaction[key] <= limit,
             'details': {'maximum': limit, 'actual': interaction[key]}} for key, limit in limits.items()]


def link_turns(turns):
    """Only identical losses on adjacent turns share the earlier failure."""
    previous = {}
    for index, turn in enumerate(turns):
        current = {row['rule']: row for row in turn['checks']}
        outcome = previous.get('turn_outcome', {}).get('details', {})
        binding = current.get('selection_binding')
        if (binding and outcome.get('necessary_wait')
                and binding['details'].get('waiting_type') == outcome['actual_waiting_type']):
            binding['details'].update(classification='scenario_precondition',
                                      reason='awaiting_budget_decision')
        req = current.get('inherited_request')
        before = previous.get('inherited_request')
        if (req and before and not req['pass'] and not before['pass']
                and req['details'].get('mismatched_fields')
                and req['details']['mismatched_fields'] == before['details']['mismatched_fields']):
            req.update(failure_role='cascade', caused_by='inherited_request', caused_by_turn=index - 1)
        previous = current


def scenario_blocked(checks):
    # A script cannot select from a clarification. Never turn that wait into a completed case.
    unresolved = [row for row in checks if row['pass'] is not True]
    return bool(unresolved) and all(
        (row['rule'] == 'selection_binding' and row.get('details', {}).get('classification') == 'scenario_precondition')
        or (row['rule'] == 'grounded_candidates' and row['pass'] is None
            and row['details'].get('classification') == 'not_applicable')
        for row in unresolved)
