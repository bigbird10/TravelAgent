"""Event-driven host for a single logical travel agent session."""

import asyncio
from copy import deepcopy
from time import perf_counter

from .config import HarnessConfig
from .telemetry import (
    event_id_context, log_run, logger, observation, request_id_context, run_id_context, trace_context,
)
from .trace_export import RunTrace

from .agent_context import build_agent_context, session_view
from .run_events import RunEvents
from .session import RequestConflict, StaleState
from .tools import ApplicationToolHost


class Harness:
    def __init__(self, store, runtime, *, notes=None, insights=None, today=None, config=None, trace_exporter=None):
        self.store, self.runtime = store, runtime
        self.notes, self.insights = notes, insights
        self.today = today
        self.trace_exporter = trace_exporter
        self.config = config or HarnessConfig()
        self._locks = {}
        self._admission = {}
        self._tasks = {}
        self._tool_hosts = {}
        self._cancellation_reasons = {}
        self.run_events = RunEvents()

    @classmethod
    def from_model(cls, store, model, *, config=None, **sources):
        config = config or HarnessConfig.from_env()
        return cls(store, config.runtime(model), config=config, **sources)

    def view(self, session_id):
        run = self.store.run(session_id)
        state = self.store.load(session_id)
        evidence_ids = {entry['id'] for item in state.get('candidates', []) for entry in item.get('evidence', [])
                        if entry.get('source') in (None, 'xiaohongshu') and isinstance(entry.get('id'), str)}
        note_sources = self.store.candidate_note_sources(session_id, evidence_ids)
        view = session_view(state, run, self.store.checkpoint(session_id), note_sources=note_sources)
        host = self._tool_hosts.get(session_id)
        if host and run and run['status'] == 'running' and run['run_id'] == host.run_id and host.note_search_progress:
            view['note_search_progress'] = host.note_search_progress
        return view

    def stream_snapshot(self, session_id, run=None):
        run = run if run is not None else self.store.run(session_id)
        state = self.store.load(session_id)
        waiting = None
        if run and run['status'] == 'waiting_user':
            checkpoint = self.store.checkpoint(session_id) or {}
            if checkpoint.get('run_id') == run['run_id']:
                waiting = checkpoint.get('waiting')
        versions = state.get('versions', [])
        return self.run_events.snapshot(session_id, run, state['revision'], waiting,
                                        versions[-1]['number'] if versions else None)

    async def handle_event(self, session_id, event_type, payload, *, expected_revision,
                           idempotency_key=None, request_id=None, waiting_id=None, session_scope=None):
        async with self._admission.setdefault(session_id, asyncio.Lock()):
            self.store.check_event_scope(session_id, session_scope)
            if idempotency_key is not None:
                previous = next((e for e in self.store.events(session_id)
                                 if e['idempotency_key'] == idempotency_key), None)
                if previous is not None:
                    if (previous['type'], previous['payload'], previous['waiting_id']) != (event_type, payload, waiting_id):
                        raise RequestConflict('Event key already used for different content')
                    if previous['run_id'] is not None:
                        return self.view(session_id)
            if self.store.load(session_id)['revision'] != expected_revision:
                raise StaleState('Session revision does not match')
            if event_type == 'reply':
                decision = payload.get('preference_decision')
                current_run = self.store.run(session_id)
                waiting = ((self.store.checkpoint(session_id) or {}).get('waiting') or {}
                           if current_run and current_run['status'] == 'waiting_user' else {})
                is_preference_wait = waiting.get('type') == 'preference_change'
                if 'preference_decision' in payload:
                    if (session_scope is None or not is_preference_wait or waiting_id != waiting.get('waiting_id')
                            or decision not in ('approve', 'reject')):
                        raise RequestConflict('Preference confirmation no longer pending')
                elif is_preference_wait:
                    raise RequestConflict('Use the preference confirmation controls')
            elif 'preference_decision' in payload:
                raise RequestConflict('Unexpected preference confirmation')
            active = self._tasks.get(session_id)
            if active is not None and not active.done():
                if event_type not in {'intake', 'replacement', 'lodging', 'pace', 'reselect', 'compare', 'cancel'}:
                    raise RequestConflict('Session is already executing')
                self._cancellation_reasons[active] = 'user' if event_type == 'cancel' else 'replaced'
                active.cancel()
                try:
                    await active
                except asyncio.CancelledError:
                    pass
                expected_revision = self.store.load(session_id)['revision']
            task = asyncio.create_task(self._execute_event(
                session_id, event_type, payload, expected_revision=expected_revision,
                idempotency_key=idempotency_key, request_id=request_id, waiting_id=waiting_id,
                session_scope=session_scope))
            self._tasks[session_id] = task
        try:
            return await task
        finally:
            self._cancellation_reasons.pop(task, None)
            if self._tasks.get(session_id) is task:
                self._tasks.pop(session_id, None)

    async def _execute_event(self, session_id, event_type, payload, *, expected_revision,
                           idempotency_key=None, request_id=None, waiting_id=None, session_scope=None):
        lock = self._locks.setdefault(session_id, asyncio.Lock())
        if lock.locked():
            raise RequestConflict('Session is already executing')
        async with lock:
            event = self.store.enqueue_event(session_id, expected_revision, event_type, payload,
                                              idempotency_key=idempotency_key, request_id=request_id,
                                              waiting_id=waiting_id, session_scope=session_scope)
            if event['run_id'] is not None:
                return self.view(session_id)
            checkpoint = self.store.checkpoint(session_id)
            previous_run = self.store.run(session_id)
            if previous_run and previous_run['status'] in {'failed', 'cancelled', 'interrupted'}:
                checkpoint = None
            run = self.store.start_run(session_id, event['event_id'], self.store.load(session_id)['revision'])
            self.run_events.started(session_id, run['run_id'], run['revision'])
            started = perf_counter()
            correlation = [(request_id_context, request_id_context.set(request_id or '-')),
                           (event_id_context, event_id_context.set(event['event_id'])),
                           (run_id_context, run_id_context.set(run['run_id']))]
            trace = RunTrace(session_id, run['run_id'], event['event_id'], request_id,
                             project_tool_io=getattr(self.trace_exporter, 'project_tool_io', None))
            root = observation('run', 'travelagent_run', event_type=event_type)
            correlation.append((trace_context, trace_context.set(trace)))
            preference_decision = payload.get('preference_decision')
            continuation = None
            if preference_decision:
                proposal = (checkpoint or {}).get('waiting', {}).get('payload', {})
                if proposal.get('resume_trip') or any(
                    record['name'] == 'update_trip_request' and record['status'] == 'completed'
                    and record['arguments'].get('patch')
                    for record in self.store.tool_records(session_id, previous_run['run_id'])
                ):
                    continuation = {'event_id': previous_run['event_id']}
            elif event_type == 'continue':
                continuation = self.store.load(session_id).get('pending_preference_trip')
            receipt = continuation.get('receipt', '') if continuation else ''
            waiting_metrics = {}
            if previous_run and previous_run['status'] == 'waiting_user':
                waiting = (checkpoint or {}).get('waiting') or {}
                waiting_id = event.get('waiting_id')
                linked = (waiting_id == waiting.get('waiting_id')
                          and (waiting_id is not None or event_type in {'reply', 'selection', 'delegation'}))
                if linked or event_type in {'cancel', 'intake', 'replacement', 'lodging', 'pace',
                                             'reselect', 'compare'}:
                    waiting_metrics = {
                        'waiting_ms': max(0, run['started_at'] - previous_run['updated_at']) * 1000,
                        'waiting_run_id': previous_run['run_id'],
                        'waiting_outcome': ('cancelled' if event_type == 'cancel' else
                                            'resumed' if linked else 'replaced'),
                    }
            host = ApplicationToolHost(self.store, session_id, run['run_id'], notes=self.notes,
                                        insights=self.insights, today=self.today, timeout=self.config.tool_timeout,
                                        read_note_timeout=self.config.read_note_timeout, session_scope=session_scope,
                                        run_deadline=started + self.config.run_timeout,
                                        allow_preference_changes=continuation is None,
                                        on_progress=lambda stage, **details: self.run_events.progress(
                                            session_id, run['run_id'], stage, **details))
            self._tool_hosts[session_id] = host
            if previous_run and previous_run['status'] == 'waiting_user' and event_type == 'reply':
                waiting = (checkpoint or {}).get('waiting') or {}
                if waiting.get('waiting_id') and event.get('waiting_id') == waiting['waiting_id']:
                    host.resume_note_discovery(waiting, payload.get('message'))
            try:
                if preference_decision:
                    state = self.store.load(session_id)
                    if continuation is not None:
                        state = self.store.commit_run(session_id, run['run_id'], state['revision'],
                                                      preference_decision=(session_scope, waiting_id, preference_decision),
                                                      state={'generation_failure': None,
                                                             'pending_preference_trip': continuation})
                        continuation = state['pending_preference_trip']
                        receipt = continuation['receipt']
                    else:
                        self.store.commit_run(session_id, run['run_id'], state['revision'], status='completed',
                                              preference_decision=(session_scope, waiting_id, preference_decision),
                                              state={'generation_failure': None},
                                              usage={**waiting_metrics,
                                                     'execution_ms': (perf_counter() - started) * 1000})
                        return self.view(session_id)
                if event_type == 'cancel':
                    state = self.store.load(session_id)
                    self.store.commit_run(session_id, run['run_id'], state['revision'], status='cancelled',
                                          usage={**waiting_metrics, 'cancel_reason': 'user',
                                                 'execution_ms': (perf_counter() - started) * 1000})
                    return self.view(session_id)
                state = self.store.load(session_id)
                versions = state.get('versions', [])
                parent = payload.get('parent', payload.get('version', versions[-1]['number'] if versions else None))
                patch = {'generation_failure': None, 'agent_reply': '', 'revision_context': {
                    'operation': event_type, 'changes': deepcopy(payload), 'parent': parent,
                    'allow_reschedule': payload.get('allow_reschedule', False),
                }}
                if state.get('pending_preference_trip') and continuation is None:
                    patch['pending_preference_trip'] = None
                if event_type in {'selection', 'delegation'}:
                    # Preserve the event verbatim. Selection semantics remain agent instructions,
                    # not a pre-query business permission gate.
                    ids = payload.get('candidate_ids', [])
                    patch.update(selection=deepcopy(payload), selected=[item for item in state.get('candidates', [])
                                                                      if item['id'] in ids])
                    if event_type == 'delegation':
                        patch['delegation'] = deepcopy(payload)
                if event_type == 'replacement':
                    replacement = next((item for item in state.get('candidates', [])
                                        if item['id'] == payload.get('candidate_id')), None)
                    if replacement is not None:
                        patch['selected'] = [deepcopy(replacement) if item['id'] == payload.get('replace_id') else item
                                             for item in state.get('selected', [])]
                elif event_type == 'lodging' and payload.get('name'):
                    patch['selected'] = [item for item in state.get('selected', [])
                                         if item.get('category') not in {'hotel', 'lodging', 'accommodation'}]
                    patch['selected'].append({'id': 'user-hotel-' + event['event_id'], 'name': payload['name'],
                                              'category': 'hotel', 'reason': '用户提供', 'evidence': []})
                events = self.store.events(session_id)
                original = event
                if continuation:
                    original = next(item for item in events if item['event_id'] == continuation['event_id'])
                else:
                    self.store.commit_run(session_id, run['run_id'], state['revision'], state=patch)
                context = build_agent_context(self.store.load(session_id), original,
                                               tool_records=self.store.tool_records(session_id),
                                               auxiliary=self.store.context(session_id))
                context['user_events'] = events
                if continuation:
                    context.update(user_event=event, operation=original['type'], preference_trip_continuation={
                        'original_event': {key: original[key] for key in ('event_id', 'type', 'payload')},
                    })
                elif previous_run and previous_run['status'] == 'waiting_user':
                    context['waiting'] = (checkpoint or {}).get('waiting')
                if self.today is not None:
                    context['today'] = self.today.isoformat()
                # The SDK runtime owns its deadline and needs time to export the
                # cancellation checkpoint before the harness fallback fires.
                from .runtime import TravelAgentRuntime
                outer_timeout = self.config.run_timeout
                if isinstance(self.runtime, TravelAgentRuntime):
                    outer_timeout = max(outer_timeout, self.runtime.timeout_seconds) + 1
                async with asyncio.timeout(outer_timeout):
                    turn = await self.runtime.execute(context, checkpoint=(checkpoint or {}).get('agent_state'), tools=host)
                turn['usage']['execution_ms'] = (perf_counter() - started) * 1000
                turn['usage'].update(waiting_metrics)
                state = self.store.load(session_id)
                final_state = {'agent_reply': '\n\n'.join(part for part in (receipt, turn.get('reply')) if part)}
                if continuation:
                    final_state['pending_preference_trip'] = None
                question = (turn['waiting'] or {}).get('payload', {})
                if question.get('note_source_issue'):
                    final_state.update(phase='clarification', question=question)
                self.store.commit_run(session_id, run['run_id'], state['revision'],
                                      status=turn['status'], waiting=turn['waiting'],
                                      agent_state=turn['agent_state'], usage=turn['usage'],
                                      state=final_state)
            except BaseException as error:
                from .runtime import ModelTimeoutError
                failure_metrics = dict(waiting_metrics)
                if isinstance(error, asyncio.CancelledError):
                    failure_metrics['cancel_reason'] = self._cancellation_reasons.get(asyncio.current_task(), 'external')
                elif isinstance(error, ModelTimeoutError):
                    failure_metrics['deadline'] = 'model'
                elif isinstance(error, TimeoutError):
                    failure_metrics['deadline'] = 'run' if hasattr(error, 'usage') else 'harness'
                state = self.store.load(session_id)
                try:
                    self.store.commit_run(session_id, run['run_id'], state['revision'],
                                          status='cancelled' if isinstance(error, asyncio.CancelledError) else 'failed',
                                          agent_state=getattr(error, 'agent_state', None),
                                          usage={**getattr(error, 'usage', {}), **failure_metrics,
                                                 'execution_ms': (perf_counter() - started) * 1000},
                                          error_type=type(error).__name__,
                                          state={'agent_reply': receipt, 'generation_failure': {'error_type': type(error).__name__}})
                except StaleState:
                    pass
                if isinstance(error, (asyncio.CancelledError, KeyboardInterrupt, SystemExit)):
                    raise
            finally:
                self._tool_hosts.pop(session_id, None)
                latest = self.store.run(session_id, run['run_id'])
                self.run_events.finished(session_id, self.stream_snapshot(session_id, latest))
                log_run(latest['status'], (perf_counter() - started) * 1000, latest.get('error_type') or '-')
                try:
                    try:
                        self.store.save_run_diagnostics(session_id, run['run_id'], trace.diagnostics())
                    except Exception:
                        logger.warning('scope=run_diagnostics status=write_failed')
                    resumed_run = (previous_run['run_id'] if previous_run and event_type == 'continue'
                                   and previous_run['status'] in {'interrupted', 'failed', 'cancelled'}
                                   else None)
                    root.finish(status=latest['status'], error_type=latest['error_type'],
                                resumed_run_id=resumed_run, **latest['usage'])
                    if self.trace_exporter is not None:
                        self.trace_exporter.publish(trace, root)
                except Exception:
                    logger.warning('scope=trace_export status=projection_failed')
                finally:
                    for variable, token in reversed(correlation):
                        variable.reset(token)
            return self.view(session_id)
