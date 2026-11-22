"""Distributed tracing (Step 12): follow one request across the API, the MCP servers, and the database.

A trace is a tree of spans. The API starts one when a request arrives, and the HTTP client, the
MCP calls, and the SQL queries become child spans. The trace id travels to each MCP server in the
request's `_meta` field as a W3C `traceparent`, so the server's spans join the same trace and its
audit rows can be matched to the trace in Jaeger.

Spans are always created, so every request has a real trace id for the logs. They are exported to
Jaeger only when OTEL_EXPORTER_OTLP_ENDPOINT is set.
"""

import os

from opentelemetry import propagate, trace
from opentelemetry.context import Context
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

_configured = False


def setup(service_name: str) -> None:
    global _configured
    if _configured:
        return
    _configured = True
    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    if os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    if os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
        from opentelemetry.instrumentation.psycopg import PsycopgInstrumentor

        HTTPXClientInstrumentor().instrument()
        PsycopgInstrumentor().instrument(enable_commenter=False)


def instrument_fastapi(app) -> None:
    if os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(app, excluded_urls="health,ready,metrics")


def tracer() -> trace.Tracer:
    return trace.get_tracer("assistant")


def current_trace_id() -> str | None:
    context = trace.get_current_span().get_span_context()
    return format(context.trace_id, "032x") if context.is_valid else None


def inject_meta() -> dict:
    """The _meta to send with an MCP request: the current span as a traceparent."""
    carrier: dict[str, str] = {}
    propagate.inject(carrier)
    return carrier


def extract_context(traceparent: str | None) -> Context | None:
    if not traceparent:
        return None
    return propagate.extract({"traceparent": traceparent})
