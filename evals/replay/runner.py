"""Run synthetic cases through the authenticated HTTP and Agent Loop boundaries."""

import asyncio
from contextlib import closing, ExitStack
from dataclasses import asdict
from datetime import datetime, timedelta
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from platform import python_version
import sqlite3
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from fastapi.testclient import TestClient

from scripts.inspect_run_trace import read_run_traces
from travelagent.agent_context import HISTORICAL_RESULT_MAX_CHARS, session_view
from travelagent.context_offload import CONTEXT_SOFT_LIMIT_PERCENT, MIN_NOTE_OFFLOAD_CHARS
from travelagent.note_context import NOTE_BODY_PAGE_CHARS, NOTE_COMMENT_PAGE_ITEMS
from travelagent.auth import AccountAuth
from travelagent.config import HarnessConfig, MultiUserConfig
from travelagent.harness import Harness
from travelagent.contracts.sessions import CreateSessionRequest
from travelagent.http import create_multi_user_app
from travelagent.main import _agent_model
from travelagent.providers.insights import InsightSources, NoteSearch
from travelagent.providers.flight_price_compare import FlightPriceCompare
from travelagent.providers.rail import Rail
from travelagent.providers.rollinggo import RollingGo
from travelagent.providers.variflight import VariFlight
from travelagent.runtime import TRAVEL_SYSTEM_PROMPT
from travelagent.session import CONTEXT_RETENTION_SECONDS, MultiUserStore, copy_database
from travelagent.telemetry import observation_fields
from travelagent.tools import PREFERENCE_TOOL_SPECS, TRAVEL_TOOL_SPECS

from .fixed_model import FixedModel
from .replay import MATCH_RULE_VERSION, Replay, canonical
from .scoring import rule_version, score
from .scenarios import LongNotesModel, ScenarioModel, seed_history
from .suite_scenarios import PlanningPathModel, ProviderFaultModel


LOGIN = {'login_name': 'phase4-evaluator', 'password': 'synthetic fixture password'}
OTHER_LOGIN = {'login_name': 'phase4-other', 'password': 'synthetic second password'}
ORIGIN = 'http://127.0.0.1:8000'
HEADERS = {'Origin': ORIGIN}
REPORT_VERSION = 1


class CaseClock:
    def __init__(self, instant):
        self.instant = instant

    def epoch(self):
        return self.instant.timestamp()

    def advance(self, seconds):
        self.instant += timedelta(seconds=seconds)

    def patch_sources(self, stack):
        clock = self

        class FixedDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                if tz is None:
                    return clock.instant.replace(tzinfo=None)
                return clock.instant.astimezone(tz)

        for module in ('providers.adapters', 'providers.rail', 'providers.rollinggo', 'tools'):
            stack.enter_context(patch(f'travelagent.{module}.datetime', FixedDateTime))


class RunMetrics:
    """Collect already projected telemetry locally, with no Langfuse client."""

    def __init__(self):
        self.runs = {}

    def publish(self, trace, root):
        self.runs[trace.run_id] = {
            'run': observation_fields(root.fields),
            'generations': [observation_fields(item.fields) for item in trace.observations
                            if item.kind == 'generation'],
            'budget': [observation_fields(item.fields) for item in trace.observations if item.kind == 'budget'],
            'tool_reuses': sum(item.kind == 'tool' and item.fields.get('reuse') in {'saved', 'reference'}
                               for item in trace.observations),
            'evidence_read_calls': sum(item.kind == 'tool' and item.name == 'read_evidence'
                                       for item in trace.observations),
            **({'tools_by_agent': [
                {'name': item.name, **observation_fields(item.fields)}
                for item in trace.observations if item.kind == 'tool'
            ]} if any(item.fields.get('agent_role') for item in trace.observations) else {}),
        }


def _client(app):
    return TestClient(app, base_url=ORIGIN, client=('127.0.0.1', 1234))


def _json(response, status=200):
    if response.status_code != status:
        raise ValueError(f'Case HTTP response {response.status_code}, expected {status}')
    return response.json()


def _bound_payload(event, view):
    waiting = view.get('waiting') or {}
    versions = view.get('versions', [])
    values = {
        '$waiting_id': waiting.get('waiting_id'),
        '$candidate_version': view.get('candidate_version'),
        '$candidate_ids': [candidate['id'] for candidate in view.get('candidates', [])],
        '$parent': versions[-1]['number'] if versions else None,
    }
    payload = {}
    for key, value in event['payload'].items():
        if isinstance(value, str) and value.startswith('$'):
            value = values[value]
            if value is None or value == []:
                raise ValueError(f'Missing prior event binding: {key}')
        payload[key] = value
    if names := event.get('select_candidate_names'):
        ids = []
        for name in names:
            matches = [item['id'] for item in view.get('candidates', []) if name in item['name']]
            if len(matches) != 1:
                raise ValueError(f'Expected one candidate matching {name}, got {len(matches)}')
            ids.extend(matches)
        if len(set(ids)) != len(names):
            raise ValueError('Selected candidate names resolve to duplicate IDs')
        payload['candidate_ids'] = ids
    return {**payload, 'revision': view['revision']}


def _report_request(case, view):
    request = view.get('request', {})
    fields = tuple(case.spec['trip'])
    if case.spec['assertions'].get('profile') in {'external_note_instruction', 'preference_intake_resume'}:
        fields += ('budget_input_fen',)
    return {key: request[key] for key in fields if key in request}


def _drive(client, session_id, case, clock, harness, replay, metrics):
    root = f'/sessions/{session_id}'
    view = _json(client.get(root))
    steps, http_checks = [], {}
    for index, event in enumerate(case.spec['events'], 1):
        clock.advance(event.get('advance_seconds', 0))
        harness.today = clock.instant.date()
        try:
            body = _bound_payload(event, view)
        except ValueError as error:
            steps.append({'event': event['type'], 'http_status': None, 'blocked': str(error)})
            break
        route = f"{root}/{event['type']}"
        headers = {**HEADERS, 'Idempotency-Key': f'phase4-step-{index}'}
        started = perf_counter()
        response = client.post(route, headers=headers, json=body)
        http_ms = (perf_counter() - started) * 1000
        if response.status_code != 200:
            steps.append({'event': event['type'], 'http_status': response.status_code, 'http_ms': http_ms})
            break
        view = response.json()
        run = view['run']
        steps.append({'event': event['type'], 'http_status': response.status_code, 'status': run['status'],
                      'http_ms': http_ms,
                      'error_type': run['error_type'], 'versions': len(view.get('versions', [])),
                      'waiting_type': (view.get('waiting') or {}).get('type'),
                      'request': _report_request(case, view),
                      'usage': {key: value for key, value in run['usage'].items() if key != 'waiting_run_id'},
                      'metrics': metrics.runs.get(run['run_id'], {}), '_diagnostic_run_id': run['run_id']})
        if case.spec['assertions'].get('profile') in {
            'family_compare', 'external_note_instruction', 'venue_evidence_scope', 'hard_budget_boundary',
            'preference_intake_resume', 'hotel_branch_quote', 'daily_attraction_gap',
        }:
            steps[-1].update(run_id=run['run_id'], reply=view.get('agent_reply', ''))
        if case.spec['assertions'].get('clarify_conflict'):
            steps[-1]['waiting_question'] = (view.get('waiting') or {}).get('payload', {}).get('question')
        if case.spec['assertions'].get('profile') == 'preference_intake_resume':
            snapshot = _json(client.get('/account/preferences', headers=HEADERS))
            category = case.spec['assertions']['preference']['category']
            steps[-1]['account_preference'] = snapshot['preferences'].get(category)
        if event.get('replay_event'):
            attempts = len(replay.attempts)
            replayed = client.post(route, headers=headers, json=body)
            http_checks['event_idempotency'] = (replayed.status_code == 200
                                               and replayed.json()['run']['run_id'] == run['run_id']
                                               and replayed.json()['revision'] == view['revision']
                                               and len(replay.attempts) == attempts)
    http_checks['http_case_completed'] = len(steps) == len(case.spec['events']) and all(
        step['http_status'] == 200 for step in steps
    )
    return _json(client.get(root)), steps, http_checks


def _verify_source_http(app, client, session_id, records, clock, final_view):
    path = f'/sessions/{session_id}'
    references = [record['result_reference'] for record, _ in records]
    checks = {'http_sources_readable': bool(references) and all(
        client.get(f'{path}/context/{reference}').status_code == 200 for reference in references
    )}
    if not references:
        return checks
    reference = references[0]
    route = f'{path}/context/{reference}'
    with _client(app) as other:
        _json(other.post('/auth/login', headers=HEADERS, json=OTHER_LOGIN))
        other_id = _json(other.post('/sessions', headers=HEADERS), 201)['session_id']
        checks['http_source_isolation'] = (
            other.get(route).status_code == 404 and
            other.get(f'/sessions/{other_id}/context/{reference}').status_code == 404
        )
    clock.advance(CONTEXT_RETENTION_SECONDS)
    _json(client.post('/auth/login', headers=HEADERS, json=LOGIN))
    after = _json(client.get(path))
    checks['http_source_expiry_and_history'] = (
        client.get(route).status_code == 404 and after.get('versions', []) == final_view.get('versions', [])
    )
    return checks


def manifest_for(case, mode, model, config):
    modules = ('runner.py', 'replay.py', 'scoring.py', 'scenarios.py') + (('fixed_model.py',) if mode == 'fixed' else ())
    modules += ('suite_checks.py',) + (('suite_scenarios.py',) if mode == 'fixed' else ())
    harness_modules = ('harness.py', 'run_events.py', 'runtime.py', 'agent_context.py', 'tools.py', 'session.py', 'http.py', 'main.py',
                       'auth.py', 'config.py', 'model_usage.py', 'telemetry.py', 'note_context.py', 'context_offload.py',
                       'intake.py', 'suggestion.py', 'providers/adapters.py', 'providers/insights.py',
                       'providers/mcp.py', 'providers/rail.py', 'providers/rollinggo.py', 'providers/variflight.py', 'index.html')
    source_root = Path(__file__).resolve().parents[2] / 'travelagent'
    paths = [Path(__file__).with_name(name) for name in (*modules, 'baseline.py')]
    paths.extend([Path(__file__).with_name('cli.py'), *(source_root / name for name in harness_modules)])
    paths.extend(sorted((source_root / 'contracts').glob('*.py')))
    implementation = sha256(b'\0'.join(path.read_bytes() for path in paths)).hexdigest()
    model_parameters = getattr(model, 'parameters', None)
    return {
        'case_id': case.id, 'case_version': case.spec['case_version'], 'case_sha256': case.case_sha256,
        'fixture_version': case.fixture_version, 'fixtures_sha256': case.fixtures_sha256,
        'expanded_fixtures_sha256': sha256(canonical(case.entries).encode()).hexdigest(),
        'match_rule_version': (MATCH_RULE_VERSION + '+note-keyword-pattern-v1'
                               if any('note_keyword_pattern' in entry for entry in case.entries)
                               else MATCH_RULE_VERSION),
        'score_rule_version': rule_version(case), 'implementation_sha256': implementation,
        'prompt_sha256': sha256(TRAVEL_SYSTEM_PROMPT.encode()).hexdigest(),
        'tool_schema_sha256': sha256(canonical({**TRAVEL_TOOL_SPECS, **PREFERENCE_TOOL_SPECS}).encode()).hexdigest(),
        'clock': case.spec['clock'], 'entry': 'authenticated_http', 'compression': 'l0+l2', 'model_mode': mode,
        'historical_result_max_chars': HISTORICAL_RESULT_MAX_CHARS,
        'historical_result_projection': 'above_context_soft_limit',
        'note_body_page_chars': NOTE_BODY_PAGE_CHARS, 'note_comment_page_items': NOTE_COMMENT_PAGE_ITEMS,
        'context_soft_limit_percent': CONTEXT_SOFT_LIMIT_PERCENT, 'min_note_offload_chars': MIN_NOTE_OFFLOAD_CHARS,
        'model': model.model, 'model_stream': model.stream, 'model_window': model.context_size,
        'effective_input_limit': config.input_token_limit or int(model.context_size * 0.8),
        'effective_output_limit': (model_parameters.max_tokens or 8192) if model_parameters else None,
        'model_parameters': model_parameters.model_dump(exclude_none=True) if model_parameters else {},
        'source_mode': 'fixed_replay', 'sdk_model_retries': 0, 'model_client_retries': 0,
        'provider_cache': 'service_default' if mode == 'real' else 'fixture',
        'harness_fallback_timeout': config.run_timeout + 1,
        'source_credential_environment': 'synthetic-phase4', 'model_service': 'configured-anthropic-compatible' if mode == 'real' else 'local-fixture',
        'dependencies': {'python': python_version(), 'agentscope': version('agentscope'),
                         'anthropic': version('anthropic')},
        'budgets': asdict(config),
    }


def _tool_summary(results):
    entries = []
    note_references = set()
    for record, result in results:
        data = result.get('data', {})
        entry = {'name': record['name'], 'tool_status': record['status'], 'result_status': result['status'],
                 'evidence_count': len(result.get('evidence_ids', []))}
        if record['name'] == 'search_notes':
            entry['scope'] = {key: result['scope'][key] for key in ('city', 'keywords', 'preferences', 'page')
                              if key in result['scope']}
            notes = data.get('notes', [])
            entry['note_count'] = len(notes)
            note_references.update(item['reference'] for item in notes)
        elif record['name'] == 'read_note':
            entry['from_prior_search'] = result['scope'].get('reference') in note_references
        elif record['name'] == 'query_weather':
            entry['scope'] = {key: result['scope'][key] for key in ('city', 'dates') if key in result['scope']}
            entry['date_statuses'] = {day: forecast.get('status') for day, forecast in data.get('weather', {}).items()}
        elif record['name'] == 'query_rail':
            entry['scope'] = {key: result['scope'][key] for key in (
                'date', 'origin_station', 'destination_station', 'travelers', 'direction',
                'departure_from', 'departure_until',
            ) if key in result['scope']}
            entry['coverage'] = data.get('coverage')
            entry['options'] = [{key: option.get(key) for key in (
                'train', 'date', 'departure', 'arrival', 'seat', 'travelers', 'per_person_fen',
            )} for option in data.get('options', [])]
        elif record['name'] == 'query_flights':
            entry['scope'] = {key: result['scope'][key] for key in (
                'origin', 'destination', 'origin_kind', 'destination_kind', 'origin_city_code',
                'destination_city_code', 'departure_date', 'return_date', 'adults', 'children',
            ) if key in result['scope']}
            entry['directions'] = data.get('directions', {})
            entry['options'] = [{key: option.get(key) for key in (
                'direction', 'segment', 'status', 'fuel_surcharge_fen',
            )}
                                for option in data.get('options', [])]
        elif record['name'] == 'read_itinerary_version':
            entry['scope'] = {key: result['scope'][key] for key in ('version', 'section') if key in result['scope']}
        elif record['name'] in {'search_hotels', 'query_hotel_quote'}:
            entry['scope'] = {key: result['scope'][key] for key in (
                'city', 'name', 'hotel_id', 'check_in', 'check_out', 'adults', 'rooms',
                'brands', 'chain_only', 'max_nightly_price_fen',
            ) if key in result['scope']}
            if record['name'] == 'search_hotels':
                for group in ('hotels', 'unpriced_hotels'):
                    entry[group] = [{key: item.get(key) for key in (
                        'hotelId', 'address', 'city', 'brand', 'matched_chain_tags',
                        'reference_nightly_price_fen',
                    )}
                                    for item in data.get(group, [])]
            else:
                entry['quotes'] = [{key: quote['data'].get(key) for key in (
                    'hotel_id', 'check_in', 'check_out', 'adults', 'rooms', 'estimated_total_fen',
                )} for quote in data.get('lodging_quotes', [])]
        elif record['name'] == 'read_evidence':
            if 'section' in result['scope']:
                entry['section'] = result['scope']['section']
            if 'result' in data:
                entry['read_kind'] = 'tool_result'
            elif 'evidence' in data:
                entry['read_kind'] = 'evidence'
            if 'version' in data:
                entry['version'] = data['version']
        elif record['name'] == 'update_trip_request':
            entry['patch_fields'] = sorted(result['scope']['patch'])
            entry['issues'] = data['issues']
        elif record['name'] in {'ask_user', 'present_candidates'}:
            entry['waiting_type'] = result['waiting']['type']
            if entry['waiting_type'] == 'candidates':
                entry['candidate_version'] = data['candidate_version']
                entry['candidate_count'] = len(data['candidates'])
        elif record['name'] == 'submit_itinerary':
            if 'number' in data:
                entry['version'] = data['number']
                entry['parent'] = data['parent']
            elif result['status'] == 'invalid_arguments':
                entry['field'] = data['field']
        entries.append(entry)
    return entries


def run_case(case, mode='fixed', *, frozen_manifest=None, fixed_model_factory=None, runtime_factory=None,
             snapshot_path=None):
    if mode not in {'fixed', 'real'}:
        raise ValueError('Unsupported model mode')
    replay, clock, metrics = Replay(case.entries), CaseClock(case.clock), RunMetrics()
    config = HarnessConfig.from_env() if mode == 'real' else HarnessConfig()
    model = _agent_model(config) if mode == 'real' else None

    class FixtureRailClient:
        query = staticmethod(replay.client('12306'))

        def __init__(self, _executable):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            pass

    with ExitStack() as stack:
        clock.patch_sources(stack)
        stack.enter_context(patch('travelagent.providers.rail.RailStdio', FixtureRailClient))
        workspace = Path(stack.enter_context(TemporaryDirectory(prefix='travelagent-eval-')))
        path = workspace / 'evaluation.db'
        store = MultiUserStore(path, clock=clock.epoch, provider_credential_environment='synthetic-phase4',
                               capture_evaluation_facts=snapshot_path is not None)
        auth = AccountAuth(store)
        owner = auth.create_account(**LOGIN)
        auth.create_account(**OTHER_LOGIN)
        providers = {entry['provider'] for entry in case.entries}
        supplement = None
        if 'flight_price_compare' in providers:
            airports = case.spec['assertions']['flight_airports']
            supplement = FlightPriceCompare(case.spec['assertions']['flight_cities'], airports)
            supplement._query = replay.client('flight_price_compare')
        insights = InsightSources(replay.client('amap'), rail=Rail('synthetic'),
                                  rollinggo=RollingGo(replay.client('rollinggo')),
                                  flight=VariFlight(replay.client('variflight'), supplement=supplement)
                                  if 'variflight' in providers else None)
        session, initial = None, {}
        if 'initial_state' in case.spec:
            session = store.create_session(owner, CreateSessionRequest())['session_id']
            scope = store.resolve_session(owner, session)
            replay.phase = 'seed'
            store = asyncio.run(seed_history(case, store, session, scope, insights, clock))
            replay.phase = 'measured'
            auth = AccountAuth(store)
            initial = store.load(session)
            initial['versions'] = session_view(initial)['versions']
            initial['run_status'] = store.run(session)['status']
            initial['event_count'] = len(store.events(session))
        if model is None:
            profile = case.spec['assertions'].get('profile')
            model_class = {'same_turn_long_notes': LongNotesModel, 'planning_path': PlanningPathModel,
                           'provider_fault': ProviderFaultModel}.get(profile, ScenarioModel if profile else FixedModel)
            model = (fixed_model_factory or model_class)(case, store)
        runtime = runtime_factory(model, config) if runtime_factory is not None else config.runtime(model)
        harness = Harness(store, runtime, config=config, today=clock.instant.date(), insights=insights,
                          notes=NoteSearch(store, replay.client('xiaohongshu')), trace_exporter=metrics)
        deployment = MultiUserConfig(mode='local', origin=ORIGIN, listen_host='127.0.0.1', listen_port=8000,
                                     trusted_proxies=(), db_path=path, provider_credential_environment='synthetic-phase4')
        app = create_multi_user_app(auth, deployment, harness=harness)
        manifest = manifest_for(case, mode, model, config)
        if frozen_manifest is not None and manifest != frozen_manifest:
            raise RuntimeError('Run configuration differs from the frozen manifest')
        with _client(app) as client:
            try:
                _json(client.post('/auth/login', headers=HEADERS, json=LOGIN))
                if session is None:
                    session = _json(client.post('/sessions', headers=HEADERS), 201)['session_id']
                if isinstance(model, FixedModel):
                    model.session_id = session
                view, steps, checks = _drive(client, session, case, clock, harness, replay, metrics)
                run_ids = [step.get('_diagnostic_run_id') for step in steps] if snapshot_path is not None else None
                diagnostics_query_ms = None
                if any('_diagnostic_run_id' in step for step in steps):
                    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as conn:
                        diagnostics = read_run_traces(conn, session_id=session)
                    diagnostics_query_ms = diagnostics['query_ms']
                    by_run = {run['run_id']: run['summary'] for run in diagnostics['runs']}
                    for step in steps:
                        if '_diagnostic_run_id' in step:
                            step['diagnostics'] = by_run.get(step.pop('_diagnostic_run_id'))
                results = [(record, saved) for record in store.tool_records(session)
                           if (saved := store.read_agent_tool_result(session, record['result_reference'])) is not None]
                checks.update(_verify_source_http(app, client, session, results, clock, view))
            finally:
                if mode == 'real':
                    client.portal.call(model.client.close)

        replay_report = replay.report()
        verdict = score(case, view, results, replay_report, steps, checks, initial=initial)
        versions = view.get('versions', [])
        last = versions[-1]['result'] if versions else {}
        waiting_payload = (view.get('waiting') or {}).get('payload', {})
        report = {
            'schema_version': REPORT_VERSION, 'manifest': manifest,
            'steps': steps, 'tool_results': _tool_summary(results), 'replay': replay_report, 'http_checks': checks, 'verdict': verdict,
            'diagnostics_query_ms': diagnostics_query_ms,
            'review_context': {
                'seed_history': {'versions': len(initial.get('versions', [])),
                                 'events': initial.get('event_count', 0),
                                 'run_status': initial.get('run_status')},
                'version_parents': [{'number': item['number'], 'parent': item['parent']} for item in versions],
                'agent_reply': view.get('agent_reply', ''),
                'waiting_question': waiting_payload.get('question'),
                **({'waiting_options': waiting_payload['options']} if waiting_payload.get('options') else {}),
                'version': versions[-1]['number'] if versions else None,
                'request': _report_request(case, view),
                'itinerary': {key: last[key] for key in (
                    'overview', 'days', 'lodging', 'transport', 'budget', 'weather', 'missing', 'conflicts', 'evidence', 'lodging_quotes'
                ) if key in last},
            },
        }
        if interaction := verdict.get('interaction'):
            report['interaction'] = interaction
        if isinstance(model, LongNotesModel):
            report['model_input_notes'] = model.note_inputs
        if case.spec['assertions'].get('profile') in {'same_turn_long_notes', 'external_note_instruction',
                                                     'multiday_note_discovery'}:
            report['review_context']['candidates'] = [
                {'id': item['id'], 'name': item['name'], 'category': item['category'],
                 'note_sources': [source.get('reference') for source in item['evidence']
                                  if source.get('source') == 'xiaohongshu']}
                for item in view.get('candidates', [])
            ]
        if snapshot_path is not None:
            target = Path(snapshot_path)
            copy_database(path, target, lambda _: None)
            with target.open('rb') as snapshot:
                digest = sha256()
                for block in iter(lambda: snapshot.read(1 << 20), b''):
                    digest.update(block)
            report['run_snapshot'] = {
                'origin': 'controlled_replay', 'file': target.name, 'sha256': digest.hexdigest(),
                'session_id': session, 'step_run_ids': run_ids,
            }
        return report, replay.diagnostics
