"""Execute TravelAgent through the normal Harness in an isolated memory store."""

from contextlib import closing, contextmanager
from datetime import datetime
import os
import sqlite3
from time import perf_counter
from uuid import uuid4

from travelagent.auth import AccountAuth
from travelagent.config import HarnessConfig
from travelagent.contracts.sessions import CreateSessionRequest
from travelagent.harness import Harness
from travelagent.main import _agent_model
from travelagent.providers.insights import NoteSearch
from travelagent.session import MultiUserStore

from .applicability import interaction_checks, link_turns, scenario_blocked
from .checks import check_turn, annotate_failures, root_categories, tool_data
from .fixed import FixedPlanner
from .fixtures import Fixtures, venue_name


class MemoryStore(MultiUserStore):
    def _connect(self):
        return sqlite3.connect(self.path, uri=True)


@contextmanager
def sandbox(as_of):
    uri = f'file:eval-v01-{uuid4().hex}?mode=memory&cache=shared'
    with closing(sqlite3.connect(uri, uri=True)):
        yield MemoryStore(uri, clock=lambda: as_of.timestamp(), provider_credential_environment='eval-v01')


def model_for(config, direct=False):
    if not direct:
        return _agent_model(config)
    from agentscope.credential import AnthropicCredential
    from anthropic import DefaultAsyncHttpxClient
    from httpx2 import AsyncHTTPTransport
    from travelagent.model_usage import ObservedAnthropicChatModel
    credential = AnthropicCredential(api_key=os.environ['LLM_API_KEY'], base_url=os.environ['ANTHROPIC_BASE_URL'])
    transport = AsyncHTTPTransport(trust_env=False)
    statuses = []

    async def record_status(response):
        statuses.append(response.status_code)

    model = ObservedAnthropicChatModel(
        credential=credential, model=os.environ['MODEL_ID'],
        parameters=ObservedAnthropicChatModel.Parameters(thinking_mode='disabled'),
        max_retries=0, client_kwargs={'max_retries': 0, 'timeout': config.model_timeout,
                                      'http_client': DefaultAsyncHttpxClient(transport=transport, trust_env=False,
                                                                            follow_redirects=False,
                                                                            event_hooks={'response': [record_status]},
                                                                            timeout=config.model_timeout)},
    )
    model.v01_http_statuses = statuses
    return model


def _payload(case, turn, view):
    payload = {'message': turn.message}
    waiting = (view.get('waiting') or {}) if view else {}
    binding_error = None
    if turn.action == 'selection':
        candidates = {}
        for row in (view or {}).get('candidates', []):
            if isinstance(row.get('id'), str) and row['id']:
                candidates.setdefault(venue_name(row.get('name', ''), case), []).append(row['id'])
        missing = [name for name in turn.names if not candidates.get(name)]
        ambiguous = {name: candidates[name] for name in turn.names if len(candidates.get(name, [])) > 1}
        if missing or ambiguous or waiting.get('type') != 'candidates':
            binding_error = {'waiting_type': waiting.get('type'), 'missing_names': missing,
                             'ambiguous_candidates': ambiguous}
        else:
            payload.update(candidate_ids=[candidates[name][0] for name in turn.names],
                           candidate_version=view['candidate_version'])
    return payload, waiting.get('waiting_id') if turn.action == 'selection' else None, binding_error


def _trace_tool(row, result):
    name = row['name']
    arguments = row.get('arguments', {})
    trace = {
        'name': name, 'status': result.get('status'), 'execution_status': row.get('status'),
        'arguments': {key: value for key, value in arguments.items()
                      if key not in {'reference', 'evidence', 'candidates', 'result'}},
    }
    if name == 'submit_itinerary':
        trace['submission'] = arguments.get('result')
    elif name == 'present_candidates':
        trace['arguments']['candidates'] = [
            {'id': card.get('id'), 'name': card.get('name'), 'category': card.get('category'),
             'evidence_ids': [ref.get('id') for ref in card.get('evidence', [])]}
            for card in arguments.get('candidates', [])
        ]
    elif name == 'read_note':
        trace['returned_evidence_ids'] = result.get('evidence_ids', [])
    return trace


def _request_evidence(turn, state):
    request = state.get('request', {})
    return {**{key: request[key] for key in turn.request if key in request},
            'preferences': request.get('preferences', [])}


async def run_case(case, mode, config=None, *, direct=False, trace=None):
    started = perf_counter()
    config = config or (HarnessConfig.from_env() if mode == 'real' else HarnessConfig())
    fixture = Fixtures(case)
    moment = datetime.fromisoformat(case.as_of)
    with sandbox(moment) as store:
        owner = AccountAuth(store).create_account('v01-evaluator', 'synthetic v01 password')
        session = store.create_session(owner, CreateSessionRequest())['session_id']
        scope = store.resolve_session(owner, session)
        model = model_for(config, direct) if mode == 'real' else FixedPlanner(case, store, session, fixture)
        if trace is not None:
            parameters = getattr(model, 'parameters', None)
            configured = parameters.model_dump(exclude_none=True) if parameters is not None else {}
            trace.update(model=model.model, sampling={key: configured.get(key) for key in (
                'temperature', 'top_p', 'top_k', 'seed', 'max_tokens', 'thinking_mode')},
                fixture_version=case.fixture_version, fixture_as_of=case.as_of, fixture_fault=fixture.fault)
        harness = Harness.from_model(store, model, config=config, today=moment.date(), insights=fixture,
                                     notes=NoteSearch(store, fixture.notes_query))
        try:
            view, rows, observed_evidence = None, [], {}
            prior_tools = []
            prior_messages = []
            for turn in case.turns():
                previous = store.load(session)
                payload, waiting_id, binding_error = _payload(case, turn, view)
                scene = None
                if trace is not None:
                    scene = {'action': turn.action, 'input': payload,
                             'expected': {'outcome': turn.outcome, 'request': turn.request, 'names': turn.names,
                                          'daily': turn.daily, 'meal': turn.meal, 'required_tools': turn.required,
                                          'forbidden_tools': turn.forbidden},
                             'state_before': {key: previous.get(key) for key in (
                                 'request', 'candidates', 'candidate_version', 'selected', 'versions')}}
                    scene['state_before']['saved_preferences'] = store.saved_preferences_for_session(session, scope)
                    trace['turns'].append(scene)
                if binding_error is not None:
                    binding_error['classification'] = ('scenario_precondition' if
                        binding_error.get('waiting_type') == 'candidates' and binding_error.get('missing_names')
                        and not binding_error.get('ambiguous_candidates') else 'interaction_binding')
                    rows.append({'action': turn.action, 'status': 'blocked',
                                 'checks': [{'rule': 'selection_binding', 'pass': False, 'details': binding_error}]})
                    if scene is not None:
                        scene.update(status='blocked', checks=rows[-1]['checks'])
                    break
                cursor = len(fixture.calls)
                fixture.start_turn(turn)
                if mode == 'fixed':
                    model.start_turn(turn)
                turn_started = perf_counter()
                try:
                    view = await harness.handle_event(session, turn.action, payload, expected_revision=previous['revision'],
                                                      waiting_id=waiting_id, session_scope=scope)
                except Exception:
                    if scene is not None:
                        scene['replay'] = [{**call, 'response': response} for call, response in
                                           zip(fixture.calls[cursor:], fixture.replies[cursor:], strict=True)]
                    raise
                run = view['run']
                state = store.load(session)
                tools = [(row, store.read_agent_tool_result(session, row['result_reference'])
                          if row.get('result_reference') else None) for row in store.tool_records(session, run['run_id'])]
                tools = [(row, result or {}) for row, result in tools]
                observed_evidence.update({source['id']: source for _, result in tools
                                          for source in tool_data(result).get('evidence', []) if source.get('id')})
                calls = fixture.calls[cursor:]
                if scene is not None:
                    checkpoint = store.checkpoint(session) or {}
                    agent_state = checkpoint.get('agent_state') or {}
                    scene.update(run_id=run['run_id'], status=run['status'], error_type=run.get('error_type'),
                                 visible_model_steps=agent_state.get('model_steps', []),
                                 reply=view.get('agent_reply', ''), waiting=view.get('waiting'),
                                 tools=[{'tool_call_id': record.get('tool_call_id'), 'name': record['name'],
                                         'arguments': record.get('arguments', {}), 'result': result,
                                         'error_type': record.get('error_type'), 'status': record['status'],
                                         'expires_at': record.get('expires_at')}
                                        for record, result in tools],
                                 replay=[{**call, 'response': response} for call, response in
                                         zip(calls, fixture.replies[cursor:], strict=True)],
                                 state_after={key: state.get(key) for key in (
                                     'request', 'candidates', 'candidate_version', 'selected', 'versions')})
                    scene['state_after']['saved_preferences'] = store.saved_preferences_for_session(session, scope)
                checks, review = check_turn(case, turn, view, state, previous.get('versions', []), tools, calls,
                                             {key: value['venues'] for key, value in fixture.notes.items()}, observed_evidence, prior_tools=prior_tools, prior_messages=prior_messages)
                prior_tools.extend(tools)
                prior_messages.append(turn.message)
                turn_wall_ms = (perf_counter() - turn_started) * 1000
                if scene is not None:
                    scene.update(checks=checks, review=review, usage=run.get('usage', {}), wall_ms=turn_wall_ms)
                rows.append({'action': turn.action, 'expected': turn.outcome, 'status': run['status'],
                             'waiting_type': (view.get('waiting') or {}).get('type'), 'error_type': run.get('error_type'),
                             'usage': run.get('usage', {}), 'wall_ms': turn_wall_ms,
                             'tools': [_trace_tool(row, result) for row, result in tools],
                             'reply': view.get('agent_reply', ''),
                             'waiting_question': ((view.get('waiting') or {}).get('payload') or {}).get('question'),
                             'request_state': {'expected': turn.request, 'before': _request_evidence(turn, previous),
                                               'after': _request_evidence(turn, state)},
                             'selected_candidates': [{key: item.get(key) for key in ('id', 'name', 'category')}
                                                     for item in state.get('selected', [])],
                             'checks': checks, 'review': review})
                if run['status'] not in {'waiting_user', 'completed'}:
                    break
            state = store.load(session)
        finally:
            if mode == 'real':
                await model.client.close()

    executed = [row for row in rows if row['status'] != 'blocked']
    usage = [row['usage'] for row in executed]
    interaction = {'turns': len(executed),
                   'clarifications': sum(row['waiting_type'] in {'clarification', 'adjustment'} for row in executed),
                   'model_calls': sum(row.get('model_calls', 0) for row in usage),
                   'tool_calls': sum(row.get('tool_calls', 0) for row in usage),
                   'ask_user_calls': sum(tool['name'] == 'ask_user' for row in executed for tool in row['tools'])}
    checks = [check for row in rows for check in row['checks']]
    link_turns(rows)
    limits = interaction_checks(case, interaction, checks)
    if limits:
        checks.extend(limits)
        interaction['limits'] = {row['rule'].split('.')[-1]: row['details']['maximum'] for row in limits}

    timing = (perf_counter() - started) * 1000
    failed_run = next((row for row in rows if row.get('error_type')), None)
    statuses = getattr(model, 'v01_http_statuses', [])
    if failed_run:
        if 'Model' in failed_run['error_type']:
            outcome = 'model_rate_limited' if statuses and statuses[-1] == 429 else 'model_failure'
        else:
            outcome = 'runtime_failure'
    elif any(row['status'] == 'unmatched' for row in fixture.calls):
        outcome = 'replay_failure'
    elif any(row['rule'] == 'tool_result_protocol' and not row['pass'] for row in checks):
        outcome = 'tool_protocol_failure'
    elif scenario_blocked(checks):
        outcome = 'scenario_blocked'
    elif len(rows) != len(case.turns()) or not all(row['pass'] for row in checks):
        outcome = 'quality_failure'
    else:
        outcome = 'pass'
    annotate_failures(checks)
    if trace is not None:
        trace.update(checks=checks, model_http_statuses=statuses, interaction=interaction, wall_ms=timing)
    return {'case_id': case.id, 'subset': case.subset, 'stage': case.spec['stage'], 'severity': case.spec['severity'],
            'guarded_rules': case.spec['guarded_rules'], 'fixture_version': case.fixture_version, 'outcome': outcome,
            'model': model.model, 'model_http_statuses': statuses, 'wall_ms': timing, 'interaction': interaction,
            'tokens': {key: sum(values) if mode == 'real' and values and all(type(value) is int for value in values)
                       else None for key in ('input_tokens', 'output_tokens')
                       for values in [[row.get(key) for row in usage]]},
            'turns': rows, 'checks': checks, 'root_cause_categories': root_categories(checks), 'fixture_calls': fixture.calls, 'versions': state.get('versions', [])}
