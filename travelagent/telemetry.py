"""Record bounded provider operations without collecting request data."""

import asyncio
import logging
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from math import isfinite
from re import fullmatch
from time import perf_counter


request_id_context = ContextVar("travelagent_request_id", default="-")
logger = logging.getLogger(__name__)
run_id_context = ContextVar('agent_run_id', default='-')
event_id_context = ContextVar('agent_event_id', default='-')
tool_id_context = ContextVar('agent_tool_id', default='-')


def execution_fields():
    return f'run_id={run_id_context.get()} event_id={event_id_context.get()} tool_call_id={tool_id_context.get()}'


def log_run(status, duration_ms, error_type='-'):
    logger.info('request_id=%s %s scope=run status=%s duration_ms=%.1f error_type=%s',
                request_id_context.get(), execution_fields(), status, duration_ms, error_type)

STATUSES = frozenset({
    "ok", "verified", "unknown", "no_results", "no_inventory", "unauthorized",
    "unavailable", "rate_limited", "timeout", "cancelled", "model_output",
    "model_unavailable", "ambiguous", "unsupported_dates", "station_required",
    "outside_presale_window", "quote_mismatch", "partial", "error",
})


@dataclass
class Outcome:
    status: str = "ok"


def log_model_call(operation, number, started, first_content, status, finished=None):
    reason = getattr(finished, "finished_reason", None)
    if reason not in ("completed", "interrupted"):
        reason = "-"
    logger.info(
        "request_id=%s scope=model_call source=model operation=%s call=%d status=%s "
        "first_content_ms=%s duration_ms=%.1f input_tokens=%s output_tokens=%s finished_reason=%s %s",
        request_id_context.get(), operation, number, status,
        "-" if first_content is None else f"{(first_content - started) * 1000:.1f}",
        (perf_counter() - started) * 1000,
        "-" if finished is None else finished.input_tokens,
        "-" if finished is None else finished.output_tokens,
        reason, execution_fields(),
    )


@contextmanager
def provider_operation(scope, source, operation):
    started = perf_counter()
    outcome = Outcome()
    try:
        yield outcome
    except TimeoutError:
        outcome.status = "timeout"
        raise
    except asyncio.CancelledError:
        outcome.status = "cancelled"
        raise
    except Exception as error:
        outcome.status = getattr(error, "status", "error")
        raise
    finally:
        status = outcome.status
        if not isinstance(status, str) or status not in STATUSES:
            status = "error"
        logger.info(
            "request_id=%s scope=%s source=%s operation=%s status=%s duration_ms=%.1f %s",
            request_id_context.get(), scope, source, operation, status,
            (perf_counter() - started) * 1000, execution_fields(),
        )


# Only structured, explicitly constructed observations enter the export queue.
trace_context = ContextVar('travelagent_trace', default=None)
tool_observation_context = ContextVar('travelagent_tool_observation', default=None)
agent_role_context = ContextVar('travelagent_agent_role', default=None)


class Observation:
    def __init__(self, kind, name, **fields):
        self.kind, self.name, self.fields = kind, name, fields
        role = agent_role_context.get()
        if role is not None:
            self.fields['agent_role'] = role
        self.started_at = datetime.now(timezone.utc)
        self.started = perf_counter()
        self.trace = trace_context.get()
        self.parent = tool_observation_context.get()
        self.tool_id = tool_id_context.get()

    def finish(self, *, first_content=None, **fields):
        self.ended_at = datetime.now(timezone.utc)
        self.fields.update(fields, duration_ms=round((perf_counter() - self.started) * 1000, 3))
        if first_content is not None:
            self.fields['first_content_ms'] = round((first_content - self.started) * 1000, 3)
        fields = observation_fields(self.fields)
        logger.info('request_id=%s %s scope=%s operation=%s metrics=%s',
                    request_id_context.get(), execution_fields(), self.kind, self.name, fields)
        if self.trace is not None:
            self.trace.observations.append(self)


def observation(kind, name, **fields):
    return Observation(kind, name, **fields)


def record_observation(kind, name, **fields):
    observation(kind, name, **fields).finish()


_ENUMS = {
    'agent_role': {'supervisor', 'attractions_dining', 'transport_lodging'},
    'status': STATUSES | {'completed', 'failed', 'waiting_user', 'interrupted', 'running',
                          'model_timeout', 'rejected'},
    'result_status': STATUSES | {'expired', 'historical', 'pending_update', 'waiting_user',
                                 'unsupported_pagination', 'location_unconfirmed', 'invalid_arguments',
                                 'fare_unavailable', 'submitted', 'updated', 'available', 'snapshot'},
    'finished_reason': {'completed', 'interrupted'},
    'usage_completeness': {'complete', 'partial', 'unknown'},
    'reuse': {'fresh', 'saved', 'expired', 'reference'},
    'provider': {'xiaohongshu', 'amap', '12306', 'rollinggo', 'variflight', 'flight_price_compare', 'note_vision'},
    'provider_operation': {'initialize', 'notifications/initialized', 'tools/call', 'messages.create'},
    'transport': {'http', 'stdio'},
    'lock': {'mcp', 'amap', 'xhs_pool', 'note_search'},
    'deadline': {'model', 'run', 'harness', 'tool'},
    'retry_reason': {'timeout'},
    'cancel_reason': {'user', 'replaced', 'external'},
    'waiting_outcome': {'resumed', 'replaced', 'cancelled'},
    'error_type': {'ModelTimeoutError', 'TimeoutError', 'CancelledError', 'ContextLimitExceeded',
                   'CallLimitExceeded', 'ModelServiceError', 'ModelOutputError', 'ProcessInterrupted'},
    'event_type': {'intake', 'selection', 'replacement', 'lodging', 'retry', 'reselect',
                   'reply', 'continue', 'cancel', 'compare', 'pace', 'delegation', 'fallback'},
}
_NUMERIC = frozenset({
    'duration_ms', 'execution_ms', 'first_content_ms', 'waiting_ms', 'queue_ms',
    'model_calls', 'tool_calls', 'call', 'model_call', 'budget_input_tokens', 'peak_input_tokens',
    'input_token_limit', 'provider_input_tokens', 'provider_output_tokens',
    'budget_input_tokens_before_compaction', 'budget_input_tokens_before_offload', 'offloaded_note_results',
    'budget_input_tokens_before_history_projection', 'retry_count',
    'provider_cache_read_input_tokens', 'provider_cache_creation_input_tokens',
})


def observation_fields(fields):
    allowed = {key: value for key, value in fields.items()
               if key in _NUMERIC and type(value) in (int, float) and isfinite(value) and value >= 0}
    allowed.update({key: value for key, value in fields.items()
                    if key in _ENUMS and isinstance(value, str) and value in _ENUMS[key]})
    model = fields.get('model')
    if isinstance(model, str):
        if fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,79}', model):
            allowed['model'] = model
    for flag in ('request_started', 'usage_incomplete', 'loop_detected', 'loop_hint_injected', 'blocked'):
        if type(fields.get(flag)) is bool:
            allowed[flag] = fields[flag]
    return allowed


@contextmanager
def measured_request(provider, operation, transport):
    metric = observation('provider_request', operation, provider=provider,
                         provider_operation=operation, transport=transport, request_started=True)
    status = 'ok'
    try:
        yield
    except asyncio.CancelledError:
        status = 'cancelled'
        raise
    except TimeoutError:
        status = 'timeout'
        raise
    except Exception as error:
        outcome = getattr(error, 'status', None)
        status = outcome if isinstance(outcome, str) and outcome in STATUSES else 'error'
        raise
    finally:
        metric.finish(status=status)


@contextmanager
def measured_queue(provider, lock):
    metric = observation('provider_queue', 'provider_lock', provider=provider, lock=lock)
    acquired = False

    def finish():
        nonlocal acquired
        acquired = True
        metric.finish(status='ok', queue_ms=(perf_counter() - metric.started) * 1000)

    try:
        yield finish
    finally:
        if not acquired:
            metric.finish(status='cancelled', queue_ms=(perf_counter() - metric.started) * 1000,
                          request_started=False)
