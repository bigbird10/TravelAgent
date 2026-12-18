"""Observe Anthropic usage before AgentScope normalizes the end event."""

from contextvars import ContextVar
from dataclasses import dataclass, field

from agentscope.model import AnthropicChatModel


USAGE_FIELDS = (
    'input_tokens', 'output_tokens', 'cache_read_input_tokens',
    'cache_creation_input_tokens',
)
current_usage = ContextVar('travelagent_provider_usage', default=None)


@dataclass
class ProviderUsage:
    values: dict[str, int] = field(default_factory=dict)
    stream_finished: bool = False

    def observe(self, usage):
        present = getattr(usage, 'model_fields_set', ())
        for key in USAGE_FIELDS:
            value = getattr(usage, key, None)
            if key in present and type(value) is int and value >= 0:
                self.values[key] = value

    @property
    def completeness(self):
        if not self.values:
            return 'unknown'
        if not self.stream_finished or not {'input_tokens', 'output_tokens'} <= self.values.keys():
            return 'partial'
        return 'complete'


class ObservedStream:
    def __init__(self, stream, usage):
        self.stream, self.usage = stream, usage
        self.entered = None

    async def __aenter__(self):
        self.entered = await self.stream.__aenter__()
        return self

    async def __aexit__(self, *exc):
        return await self.stream.__aexit__(*exc)

    async def __aiter__(self):
        async for event in self.entered:
            if event.type == 'message_start':
                self.usage.observe(getattr(event.message, 'usage', None))
            elif event.type == 'message_delta':
                self.usage.observe(getattr(event, 'usage', None))
            elif event.type == 'message_stop':
                self.usage.stream_finished = True
            yield event


class ObservedAnthropicChatModel(AnthropicChatModel):
    async def _parse_anthropic_stream_completion_response(self, start_datetime, response):
        usage = current_usage.get()
        if usage is not None:
            response = ObservedStream(response, usage)
        async for chunk in super()._parse_anthropic_stream_completion_response(start_datetime, response):
            yield chunk

    async def _parse_anthropic_completion_response(self, start_datetime, response):
        usage = current_usage.get()
        if usage is not None:
            usage.observe(getattr(response, 'usage', None))
            usage.stream_finished = True
        return await super()._parse_anthropic_completion_response(start_datetime, response)


def summarize_usage(attempts):
    fields = {}
    for key in USAGE_FIELDS:
        values = [attempt.values[key] for attempt in attempts if key in attempt.values]
        fields[key] = {'known_total': sum(values) if values else None,
                       'known_calls': len(values), 'missing_calls': len(attempts) - len(values),
                       'incomplete_calls': sum(
                           key in attempt.values and attempt.completeness != 'complete'
                           for attempt in attempts
                       )}
    return {'fields': fields, 'complete_calls': sum(a.completeness == 'complete' for a in attempts),
            'partial_calls': sum(a.completeness == 'partial' for a in attempts),
            'unknown_calls': sum(a.completeness == 'unknown' for a in attempts),
            'unfinished_calls': sum(not a.stream_finished for a in attempts)}
