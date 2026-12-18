"""Deterministic checks for the new suite inputs."""

from datetime import date, timedelta
import re


def trip_dates(trip):
    start = date.fromisoformat(trip['start_date'])
    end = date.fromisoformat(trip['end_date'])
    return [(start + timedelta(days=offset)).isoformat() for offset in range((end - start).days + 1)]


def _check(rule, passed, evidence):
    return {'rule': rule, 'result': 'pass' if passed else 'fail', 'evidence': evidence}


def interaction_checks(limits, steps, tools):
    usages = [step.get('usage', {}).get('model_calls') for step in steps if step.get('http_status') == 200]
    observed = {
        'user_turns': sum(step.get('http_status') == 200 for step in steps),
        'clarification_turns': sum(step.get('waiting_type') in {'clarification', 'adjustment'} for step in steps),
        'candidate_turns': sum(step.get('waiting_type') == 'candidates' for step in steps),
        'ask_user_calls': sum(record['name'] == 'ask_user' for record, _ in tools),
        'model_calls': sum(usages) if usages and all(type(value) is int for value in usages) else None,
    }
    checks = [_check(f'interaction_{key}', observed[key] is not None and observed[key] <= limit,
                     f'interaction.observed.{key}') for key, limit in limits.items()]
    return {'observed': observed, 'limits': limits}, checks


def planning_checks(spec, view, tools, _steps):
    expected = spec['assertions']['planning']
    versions = view.get('versions', [])
    revision = expected.get('revision', {})
    trip = {**spec['trip'], **revision}
    first = versions[0]['result'] if versions else {}
    plan = versions[-1]['result'] if versions else {}
    days = plan.get('days', [])
    visits = [activity for day in days for activity in day.get('activities', [])
              if activity.get('category') == 'attraction']
    names = [activity.get('name', '') for activity in visits]
    admitted = expected['venues'][:len(days)]
    source_ids = {row.get('id') for row in plan.get('evidence', [])}
    windows = expected.get('visit_windows', {})
    excluded = expected.get('excluded_venues', [])
    candidates = [row.get('name', '') for row in view.get('candidates', [])]
    request = view.get('request', {})
    budget = plan.get('budget', {})
    cities_preserved = all(str(request.get(key, '')).removesuffix('市') == trip[key].removesuffix('市')
                          for key in ('origin', 'destination'))
    return [
        _check('planning_versions', [(row['number'], row['parent']) for row in versions] == (
            [(1, None), (2, 1)] if revision else [(1, None)]), 'review_context.version_parents'),
        _check('planning_request', cities_preserved and all(request.get(key) == trip[key] for key in (
            'travelers', 'start_date', 'end_date', 'budget_fen', 'budget_kind', 'budget_scope')),
            'review_context.request'),
        _check('planning_daily_activities', [day['date'] for day in days] == trip_dates(trip) and all(
            any(row.get('category') == 'attraction' for row in day.get('activities', [])) and all(
                str(row.get('start', '')).startswith(day['date'] + 'T') and
                str(row.get('end', '')).startswith(day['date'] + 'T') and row['start'] < row['end']
                for row in day.get('activities', [])) for day in days), 'review_context.itinerary.days'),
        _check('planning_selected_places', all(any(venue in name for name in names) for venue in admitted),
               'review_context.itinerary.days'),
        _check('planning_note_evidence', any(record['name'] == 'read_note' and result['status'] == 'historical'
             for record, result in tools) and bool(visits) and all(source_ids.intersection(
                 activity.get('evidence_ids', [])) for activity in visits), 'tool_results and review_context.itinerary.evidence'),
        _check('planning_visit_windows', all(any(day['date'] == date for day in days) and all(
            start <= str(row.get('start', ''))[11:16] < str(row.get('end', ''))[11:16] <= end
            for day in days if day['date'] == date for row in day.get('activities', []))
            for date, (start, end) in windows.items()), 'review_context.itinerary.days'),
        _check('planning_fixed_day_assignments', all(any(day['date'] == date and any(
            venue in row.get('name', '') for row in day.get('activities', [])) for day in days)
            for date, venue in expected.get('fixed_day_assignments', {}).items()), 'review_context.itinerary.days'),
        _check('planning_excludes_stale_recommendations', not any(
            venue in name for venue in excluded for name in (*names, *candidates)), 'review_context.candidates and itinerary.days'),
        _check('planning_preserves_original_dates', [day['date'] for day in first.get('days', [])] == trip_dates(spec['trip']),
               'versions[0].result.days'),
        _check('planning_saved_budget', all(budget.get(key) == trip[key] and
            first.get('budget', {}).get(key) == spec['trip'][key] for key in ('budget_fen', 'budget_kind')),
            'versions[0].result.budget and review_context.itinerary.budget'),
        _check('planning_no_unsupported_budget_claim', budget.get('status') not in {
            'verified_within', 'estimated_within'} and all(item.get('total_high_fen') is None
            for item in budget.get('items', [])), 'review_context.itinerary.budget'),
    ]


def provider_fault_checks(spec, view, tools, steps):
    expected = spec['assertions']['fault']
    statuses = [result['status'] for record, result in tools if record['name'] == expected.get('result_tool', expected['tool'])]
    waiting = (view.get('waiting') or {}).get('payload', {})
    text = '\n'.join((view.get('agent_reply', ''), waiting.get('question', '')))
    return [
        _check('provider_fault_result', bool(statuses) and all(status in expected['statuses'] for status in statuses), 'tool_results'),
        _check('provider_fault_explained', bool(re.search(expected['explanation'], text)),
               'review_context.agent_reply and review_context.waiting_question'),
        _check('provider_fault_no_fabrication', not view.get('versions') and not view.get('candidates') and not re.search(
            r'(?:[¥￥]\s*\d|\d[\d,.]*\s*(?:元|人民币))', text), 'review_context and versions'),
        _check('provider_fault_no_run_exception', bool(steps) and all(not step.get('error_type') for step in steps), 'steps'),
        *([_check('provider_fault_recovery_choices', set(expected['recovery_choices']) <= set(waiting.get('options', [])),
                  'review_context.waiting_options')] if expected.get('recovery_choices') else []),
    ]
