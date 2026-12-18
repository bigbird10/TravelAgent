"""Build the optional Langfuse Cloud exporter for the multi-user service."""

import hmac
import os

from .telemetry import logger
from .trace_export import LangfuseTraceSink, QueuedTraceExporter


CLOUD_ORIGINS = frozenset({
    'https://cloud.langfuse.com',
    'https://us.cloud.langfuse.com',
    'https://jp.cloud.langfuse.com',
    'https://hipaa.cloud.langfuse.com',
})


def create_cloud_exporter(deployment_id):
    setting = os.environ.get('TRAVELAGENT_LANGFUSE_ENABLED', '0').strip().lower()
    if setting in {'0', 'false', ''}:
        return None
    url = os.environ.get('LANGFUSE_BASE_URL', '').strip().removesuffix('/')
    public = os.environ.get('LANGFUSE_PUBLIC_KEY', '').strip()
    secret = os.environ.get('LANGFUSE_SECRET_KEY', '').strip()
    if setting not in {'1', 'true'} or url not in CLOUD_ORIGINS or not public or not secret:
        logger.warning('scope=trace_export status=invalid_config')
        return None

    try:
        sink, close_sink = _cloud_sink(url, public, secret)
    except ImportError:
        logger.warning('scope=trace_export status=dependency_missing')
        return None
    except Exception:
        logger.warning('scope=trace_export status=initialization_failed')
        return None
    key = hmac.digest(secret.encode(), f'travelagent-traces-v1\0{url}\0{deployment_id}'.encode(), 'sha256')
    tool_io = os.environ.get('TRAVELAGENT_LANGFUSE_TOOL_IO', '0').strip().lower() in {'1', 'true'}
    note_summary = os.environ.get('TRAVELAGENT_LANGFUSE_NOTE_QUERY_SUMMARY', '0').strip().lower() in {'1', 'true'}
    return QueuedTraceExporter(sink, key, close_sink=close_sink, tool_io=tool_io, note_query_summary=note_summary)


def _cloud_sink(url, public, secret):
    from httpx import Client
    from langfuse import Langfuse, propagate_attributes
    from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult

    # Keep the transport fixed to the confirmed Cloud origin and log only status.
    transport = Client(auth=(public, secret), timeout=3.0, follow_redirects=False, trust_env=False)

    class CloudSpanExporter(SpanExporter):
        def export(self, spans):
            try:
                payload = encode_spans(spans)
                for resource in payload.resource_spans:
                    for scope in resource.scope_spans:
                        # The SDK adds the public key to the instrumentation scope for local routing.
                        scope.scope.ClearField('attributes')
                with transport.stream(
                    'POST', f'{url}/api/public/otel/v1/traces',
                    content=payload.SerializeToString(),
                    headers={'Content-Type': 'application/x-protobuf', 'x-langfuse-ingestion-version': '4'},
                ) as response:
                    if response.is_success:
                        logger.info('scope=trace_export status=sent http_status=%d', response.status_code)
                        return SpanExportResult.SUCCESS
                    logger.warning('scope=trace_export status=send_failed http_status=%d', response.status_code)
            except Exception:
                logger.warning('scope=trace_export status=send_failed')
            return SpanExportResult.FAILURE

        def shutdown(self):
            transport.close()

    tracer = TracerProvider(resource=Resource({'service.name': 'travelagent'}), shutdown_on_exit=False)
    try:
        client = Langfuse(
            public_key=public, secret_key=secret, base_url=url, tracing_enabled=True,
            timeout=3, flush_at=64, flush_interval=1, debug=False, tracer_provider=tracer,
            should_export_span=lambda span: (
                span.instrumentation_scope is not None and span.instrumentation_scope.name == 'langfuse-sdk'
            ),
            span_exporter=CloudSpanExporter(),
        )
    except Exception:
        tracer.shutdown()
        transport.close()
        raise

    def close():
        try:
            client.shutdown()
        finally:
            tracer.shutdown()

    return LangfuseTraceSink(client, propagate_attributes), close
