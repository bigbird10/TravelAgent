"""Descriptive evaluation metrics, separate from rule results and reviews."""

from collections import Counter

from .telemetry import observation_fields

METRIC_VERSION = 2


def process_metrics(count, usage, diagnostics):
    usage = observation_fields(usage) if isinstance(usage, dict) else {}
    items = [observation_fields(item) for item in diagnostics
             if isinstance(item, dict) and item.get('kind') == 'tool'] if isinstance(diagnostics, list) else None
    outcomes = Counter(item.get('result_status', item.get('status', 'unreported')) for item in items or [])
    return {
        'recorded_tool_calls': count, 'diagnostics_available': items is not None, 'observed_tool_results': dict(outcomes) if items is not None else None,
        'observed_tool_calls': len(items) if items is not None else None,
        'reported_retries': sum(item.get('retry_count', 0) for item in items) if items is not None else None,
        'loop_signals': sum(item.get('loop_detected') is True for item in items) if items is not None else None,
        'execution_ms': usage.get('execution_ms'), 'user_waiting_ms': usage.get('waiting_ms'),
    }


def constraint_rates(states):
    counts = Counter(states)
    fulfilled, violated, insufficient = (counts[key] for key in ('pass', 'hit', 'insufficient'))
    known = fulfilled + violated
    applicable = known + insufficient
    return {'satisfied': fulfilled, 'violated': violated, 'insufficient': insufficient,
            'applicable': applicable, 'verified': known,
            'satisfaction_rate': fulfilled / known if known else None,
            'evidence_coverage_rate': known / applicable if applicable else None}


def itinerary_metrics(facts):
    versions = []
    budgets = {entry['number']: entry for entry in facts['budgets']}
    for plan in facts['itineraries']:
        number = plan['number']
        daily, overlap = plan.get('daily', {}), plan.get('overlap', {})
        budget = budgets[number]
        days = daily.get('days', [])
        lower, upper, limit = (budget.get(field) for field in ('lower_fen', 'upper_fen', 'limit_fen'))
        budget_status = None
        budget_applicability_unknown = budget.get('reason') == 'missing_submission_budget'
        if not plan.get('outside') and 'outside' not in budget and not budget_applicability_unknown:
            budget_status = ('hit' if lower is not None and lower > limit else
                             'pass' if upper is not None and upper <= limit else 'insufficient')
        states = [day['status'] for day in days]
        if budget_status:
            states.append(budget_status)
        schedule_status = None
        if overlap:
            schedule_status = ('hit' if overlap['conflict'] else 'insufficient' if overlap['incomplete'] else
                               'pass' if overlap['scheduled'] > 1 else None)
            if schedule_status:
                states.append(schedule_status)
        unresolved = []
        if daily.get('state') == 'unknown' or daily.get('uncertain_dates'):
            unresolved.append('daily_attraction_minimum')
        if budget_applicability_unknown and not plan.get('outside'):
            unresolved.append('hard_budget')
        efficiency = {'available_minutes': None, 'availability_evidence': 'missing_confirmed_time_windows'}
        if overlap:
            efficiency.update(scheduled_activities=overlap['scheduled'], timed_activities=overlap['timed'])
        versions.append({'number': number, 'constraints': constraint_rates(states),
                         'hard_budget': budget_status, 'independent_activities': schedule_status,
                         'daily_attractions': daily or None, 'undetermined_applicability': unresolved,
                         'local_transfer': plan.get('local_transfer'),
                         'efficiency': efficiency})
    return {'run_id': facts['run_id'], 'event_id': facts['event_id'], 'version_history_complete': facts['version_history_complete'],
            'versions': versions, 'process': facts['process']}
