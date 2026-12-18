"""Local run diagnostics and optional export of sanitized application traces."""

from hashlib import sha256
import hmac
from queue import Empty, Full, Queue
import re
from threading import Event, Thread

from .telemetry import logger, observation_fields


_NOTE_DURATION = re.compile(
    r'(?<![0-9一二两三四五六七八九十])([1-9]|[12][0-9]|3[01]|[一二两三四五六七八九十])'
    r'\s*(?:天(?!气)|日(?=游|行程|路线|线路|攻略|玩法))'
)
_NOTE_DAY_NUMBERS = dict(zip('一二两三四五六七八九十', (1, 2, 2, 3, 4, 5, 6, 7, 8, 9, 10)))
_NOTE_TOPIC_TERMS = {
    'surrounding_area': ('周边', '近郊'),
    'family': ('亲子', '家庭'),
    'spring_festival': ('春节', '过年'),
    'food': ('美食', '餐饮'),
    'attractions': ('景点', '景区'),
    'route': ('路线', '线路', '动线'),
}


def note_query_summary(arguments):
    """Project fixed diagnostic fields, with no copied search text or location."""
    keywords = arguments.get('keywords')
    preferences = arguments.get('preferences')
    parts = [keywords] if isinstance(keywords, str) and keywords.strip() else []
    preference_terms = ([value for value in preferences if isinstance(value, str) and value.strip()]
                        if isinstance(preferences, list) else [])
    parts.extend(preference_terms)
    day_counts = {_NOTE_DAY_NUMBERS[term] if term in _NOTE_DAY_NUMBERS else int(term)
                  for part in parts for term in _NOTE_DURATION.findall(part)}
    multi_day = any(day > 1 for day in day_counts) or any(
        term in part for part in parts for term in ('多日', '多天', '一周'))
    single_day = 1 in day_counts
    duration_scope = {
        (False, False): 'unspecified', (True, False): 'single_day',
        (False, True): 'multi_day', (True, True): 'mixed',
    }[single_day, multi_day]
    return {
        'has_keywords': bool(isinstance(keywords, str) and keywords.strip()),
        'preference_count': len(preference_terms),
        'duration_scope': duration_scope,
        'topics': [topic for topic, terms in _NOTE_TOPIC_TERMS.items()
                   if any(term in part for part in parts for term in terms)],
    }


class RunTrace:
    def __init__(self, session_id, run_id, event_id, request_id, *, project_tool_io=None):
        self.session_id, self.run_id = session_id, run_id
        self.event_id, self.request_id = event_id, request_id
        self.observations = []
        self.project_tool_io = project_tool_io

    def diagnostics(self):
        from .supervisor_workers import DELEGATE_TOOL
        from .tools import PREFERENCE_TOOL_SPECS, TRAVEL_TOOL_SPECS

        calls = {item.tool_id: item.fields.get('model_call') for item in self.observations
                 if item.kind == 'tool' and item.tool_id != '-'}
        rows = []
        for item in self.observations:
            if item.kind == 'tool':
                if item.name not in TRAVEL_TOOL_SPECS and item.name not in PREFERENCE_TOOL_SPECS and item.name != DELEGATE_TOOL:
                    continue
                row = {'kind': item.kind, 'tool': item.name}
            elif item.kind in {'generation', 'budget', 'provider_queue', 'provider_request'}:
                row = {'kind': item.kind}
            else:
                continue
            row.update(observation_fields(item.fields))
            if item.tool_id != '-':
                row['tool_call_id'] = item.tool_id
                call = calls.get(item.tool_id)
                if call is not None:
                    row['model_call'] = call
            row['started_at_ms'] = int(item.started_at.timestamp() * 1000)
            rows.append(row)
        return sorted(rows, key=lambda row: row['started_at_ms'])


class QueuedTraceExporter:
    """Opt-in background sink isolated from application commits."""

    def __init__(self, sink, key, *, capacity=64, close_sink=None, tool_io=False, note_query_summary=False):
        if len(key) < 32 or capacity < 1:
            raise ValueError('Invalid trace exporter settings')
        self.sink, self.key = sink, key
        self.close_sink = close_sink
        self.note_query_summary = note_query_summary
        self.project_tool_io = self._project_tool_io if tool_io else None
        self._queue = Queue(maxsize=capacity)
        self._closed = Event()
        self._worker = Thread(target=self._send, daemon=True, name='travelagent-trace')
        self._worker.start()

    def _id(self, kind, *parts):
        import json

        message = json.dumps([kind, *parts], sort_keys=True, separators=(',', ':')).encode()
        return hmac.new(self.key, message, sha256).hexdigest()[:32]

    def _project_tool_io(self, run_id, name, schema, arguments, result):
        properties = schema.get('properties', {})
        safe_input = {'argument_fields': sorted(properties.keys() & arguments.keys())}
        if name in {'search_notes', 'read_note', 'read_note_image', 'resolve_place', 'query_weather', 'query_route',
                    'query_rail', 'query_flights', 'search_hotels', 'query_hotel_quote'}:
            scope = {key: arguments[key] if key in arguments else prop['default']
                     for key, prop in properties.items() if key in arguments or 'default' in prop}
            safe_input['scope_id'] = self._id('tool_scope', run_id, name, sorted(scope.items()))
        for key in ('direction', 'mode', 'cabin', 'origin_kind', 'destination_kind', 'page'):
            value = arguments.get(key)
            if value is not None and value in properties.get(key, {}).get('enum', ()):
                safe_input[key] = value
        if name == 'query_weather' and isinstance(arguments.get('dates'), list):
            safe_input['date_count'] = len(arguments['dates'])
        if name == 'search_notes' and self.note_query_summary:
            safe_input['query_summary'] = note_query_summary(arguments)
        safe_output = observation_fields({'result_status': result.get('status')})
        for key in ('evidence_ids', 'missing'):
            if isinstance(result.get(key), list):
                safe_output[f'{key}_count'] = len(result[key])
        data = result.get('data') or {}
        for key in ('notes', 'places', 'hotels', 'unpriced_hotels', 'options', 'reference_options', 'weather'):
            if isinstance(data.get(key), (dict, list)):
                safe_output[f'{key}_count'] = len(data[key])
        if name == 'submit_itinerary' and result.get('status') == 'submitted':
            safe_output.update({key: data[key] for key in ('number', 'parent') if type(data.get(key)) is int})
        return {'input': safe_input, 'output': safe_output}

    def publish(self, trace, root):
        from .supervisor_workers import DELEGATE_TOOL
        from .tools import PREFERENCE_TOOL_SPECS, TRAVEL_TOOL_SPECS

        try:
            if self._closed.is_set():
                return
            children = []
            indexes = {}
            for item in trace.observations:
                if item.kind == 'tool' and (item.name in TRAVEL_TOOL_SPECS or item.name in PREFERENCE_TOOL_SPECS
                                           or item.name == DELEGATE_TOOL):
                    indexes[item] = len(children)
                    children.append({**self._row(item), **getattr(item, 'tool_io', {})})
            for item in trace.observations:
                if item.kind not in {'generation', 'budget', 'provider_queue', 'provider_request'}:
                    continue
                row = self._row(item)
                if item.parent in indexes:
                    row['parent'] = indexes[item.parent]
                children.append(row)
            for item, index in indexes.items():
                if item.tool_id != '-':
                    children[index]['fields']['tool_call_id'] = self._id('tool', trace.run_id, item.tool_id)
            record = {
                'trace_id': self._id('run', trace.run_id),
                'session_id': self._id('session', trace.session_id),
                'event_id': self._id('event', trace.event_id),
                'root': self._row(root),
                'children': children,
            }
            for key in ('waiting_run_id', 'resumed_run_id'):
                if root.fields.get(key):
                    record['root']['fields'][key] = self._id('run', root.fields[key])
            if trace.request_id and trace.request_id != '-':
                record['request_id'] = self._id('request', trace.request_id)
            self._queue.put_nowait(record)
        except Full:
            logger.warning('scope=trace_export status=queue_full')
        except Exception:
            logger.warning('scope=trace_export status=projection_failed')

    @staticmethod
    def _row(item):
        name = item.name if item.kind == 'tool' else item.kind
        fields = observation_fields(item.fields)
        fields.update(started_at_ms=int(item.started_at.timestamp() * 1000),
                      ended_at_ms=int(item.ended_at.timestamp() * 1000))
        return {'name': name, 'kind': item.kind, 'fields': fields}

    def _send(self):
        while True:
            try:
                record = self._queue.get(timeout=0.05)
            except Empty:
                if not self._closed.is_set():
                    continue
                if self.close_sink is not None:
                    try:
                        self.close_sink()
                    except Exception:
                        logger.warning('scope=trace_export status=shutdown_failed')
                return
            try:
                self.sink(record)
            except Exception:
                logger.warning('scope=trace_export status=send_failed')
            finally:
                self._queue.task_done()

    def close(self, *, timeout=1):
        self._closed.set()
        self._worker.join(timeout)
        if self._worker.is_alive():
            logger.warning('scope=trace_export status=shutdown_timeout')


class LangfuseTraceSink:
    """Adapter for an injected Langfuse client and its session attribute context."""

    def __init__(self, client, propagate_attributes):
        self.client, self.propagate_attributes = client, propagate_attributes

    def __call__(self, trace):
        root = trace['root']
        metadata = {**root['fields'], 'event_id': trace['event_id']}
        if 'request_id' in trace:
            metadata['request_id'] = trace['request_id']
        with self.propagate_attributes(session_id=trace['session_id']):
            span = self.client.start_observation(
                name='travelagent_run', as_type='span',
                trace_context={'trace_id': trace['trace_id']}, metadata=metadata,
            )
            observations = []
            try:
                for child in trace['children']:
                    parent = observations[child['parent']] if 'parent' in child else span
                    fields = dict(child['fields'])
                    options = {key: child[key] for key in ('input', 'output') if key in child}
                    if child['kind'] == 'generation':
                        model = fields.pop('model', None)
                        if model is not None:
                            options['model'] = model
                        token_keys = {
                            'provider_input_tokens': 'input',
                            'provider_output_tokens': 'output',
                            'provider_cache_read_input_tokens': 'cache_read_input_tokens',
                            'provider_cache_creation_input_tokens': 'cache_creation_input_tokens',
                        }
                        tokens = {label: fields[key] for key, label in token_keys.items() if key in fields}
                        if tokens and fields.get('usage_completeness') == 'complete':
                            options['usage_details'] = tokens
                    observation = parent.start_observation(
                        name=child['name'], as_type='generation' if child['kind'] == 'generation' else 'span',
                        metadata=fields, **options,
                    )
                    observations.append(observation)
            finally:
                try:
                    for observation in reversed(observations):
                        observation.end()
                finally:
                    span.end()
