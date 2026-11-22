"""Observability (Step 12).

Two kinds of signal:
- events: one JSON log line per request, agent call, model call, and tool call,
  tagged with the trace id of the request. Message text is never logged.
- metrics: Prometheus counters for agents, tools, and tokens, plus CPU, memory,
  and disk gauges for the host.
"""

import json
import logging
import sys
import time
from contextvars import ContextVar

import psutil
from prometheus_client import Counter, Gauge, Histogram

trace_id_var: ContextVar[str] = ContextVar("trace_id", default="-")

_logger = logging.getLogger("assistant")

CHAT_REQUESTS = Counter("assistant_chat_requests_total", "Chat requests by outcome", ["status"])
AGENT_CALLS = Counter("assistant_agent_calls_total", "Sub-agent runs", ["agent"])
TOOL_CALLS = Counter("assistant_tool_calls_total", "MCP tool calls", ["agent", "server", "tool", "outcome"])
LLM_CALLS = Counter("assistant_llm_calls_total", "Model calls", ["agent", "provider", "outcome"])
LLM_TOKENS = Counter("assistant_llm_tokens_total", "Model tokens", ["agent", "provider", "kind"])
LLM_SECONDS = Histogram("assistant_llm_seconds", "Model call latency", ["provider"], buckets=(1, 2, 5, 10, 20, 40, 80, 160))
BUDGET_STOPS = Counter("assistant_budget_stops_total", "Turns stopped by the cost tracker", ["limit"])
HTTP_REQUESTS = Counter("assistant_http_requests_total", "HTTP requests", ["route", "method", "status"])
HTTP_SECONDS = Histogram(
    "assistant_http_request_seconds",
    "HTTP request latency",
    ["route"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 20, 40, 80, 160),
)
AUTH_FAILURES = Counter("assistant_auth_failures_total", "Rejected sign-ins", ["reason"])
AUDIT_APPENDS = Counter("assistant_audit_appends_total", "Audit rows written by the API", ["outcome"])
DEPENDENCY_UP = Gauge("assistant_dependency_up", "1 when a dependency answers", ["dependency"])
ACTIVE_SESSIONS = Gauge("assistant_active_sessions", "Chat sessions stored")
MCP_TOOL_CALLS = Counter("mcp_tool_calls_total", "Tool calls handled by an MCP server", ["server", "tool", "outcome"])
MCP_TOOL_SECONDS = Histogram(
    "mcp_tool_seconds",
    "Tool call duration inside an MCP server",
    ["server", "tool"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5),
)
CPU_PERCENT = Gauge("host_cpu_percent", "Host CPU utilisation")
MEMORY_PERCENT = Gauge("host_memory_percent", "Host memory utilisation")
DISK_PERCENT = Gauge("host_disk_percent", "Disk utilisation of the root filesystem")
PROCESS_RSS = Gauge("process_resident_memory_bytes_assistant", "Resident memory of the API process")


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": round(record.created, 3),
            "level": record.levelname.lower(),
            "event": record.getMessage(),
            "trace_id": trace_id_var.get(),
        }
        entry.update(getattr(record, "fields", {}))
        return json.dumps(entry, default=str)


def configure_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(_JsonFormatter())
    _logger.handlers = [handler]
    _logger.setLevel(logging.INFO)
    _logger.propagate = False


def event(name: str, level: int = logging.INFO, **fields) -> None:
    _logger.log(level, name, extra={"fields": fields})


def refresh_host_metrics() -> None:
    CPU_PERCENT.set(psutil.cpu_percent(interval=None))
    MEMORY_PERCENT.set(psutil.virtual_memory().percent)
    DISK_PERCENT.set(psutil.disk_usage("/").percent)
    PROCESS_RSS.set(psutil.Process().memory_info().rss)


class Timer:
    def __enter__(self):
        self.started = time.perf_counter()
        return self

    def __exit__(self, *_):
        self.seconds = time.perf_counter() - self.started
        return False
