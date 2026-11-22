"""The API: the only door into the assistant.

POST /api/chat     one chat turn for the signed-in customer
POST /api/chat/end forget a conversation
GET  /api/health   liveness: the process is up
GET  /api/ready    readiness: the database and the sign-in keys are usable
GET  /metrics      Prometheus metrics; the edge layer does not expose this path
"""

import time
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, ConfigDict, Field

from app import audit, tracing
from app.agents.context import TurnContext
from app.agents.coordinator import build_coordinator
from app.agents.tool_client import ToolServerUnavailable
from app.auth import Identity, current_identity
from app.authz import Authorizer
from app.config import get_settings
from app.cost import CostTracker, Limits
from app.llm import ModelUnavailable
from app.observability import (
    ACTIVE_SESSIONS,
    CHAT_REQUESTS,
    DEPENDENCY_UP,
    HTTP_REQUESTS,
    HTTP_SECONDS,
    configure_logging,
    event,
    refresh_host_metrics,
    trace_id_var,
)
from app.redaction import mask
from app.sessions import SessionPolicy, SessionStore
from db.pool import UNAVAILABLE, is_ready

MAX_BODY_BYTES = 16 * 1024
MAX_SESSION_SECONDS = 8 * 60 * 60


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    tracing.setup("api")
    settings = get_settings()
    app.state.sessions = SessionStore(settings.session_keys, settings.session_idle_minutes * 60)
    app.state.policy = SessionPolicy(settings.session_history_limit)
    app.state.coordinator = build_coordinator(settings)
    app.state.limits = Limits(
        max_steps_per_turn=settings.max_steps_per_turn,
        max_tool_calls_per_turn=settings.max_tool_calls_per_turn,
        max_tokens_per_turn=settings.max_tokens_per_turn,
        max_tokens_per_session=settings.max_tokens_per_session,
    )
    try:
        await run_in_threadpool(app.state.sessions.purge_expired)
    except UNAVAILABLE as error:
        event("startup_purge_skipped", error=type(error).__name__)
    yield


app = FastAPI(title="Banking assistant API", lifespan=lifespan)
tracing.instrument_fastapi(app)


@app.middleware("http")
async def trace_and_limit(request: Request, call_next):
    trace_id = tracing.current_trace_id() or uuid.uuid4().hex
    trace_id_var.set(trace_id)
    started = time.perf_counter()
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > MAX_BODY_BYTES:
        return JSONResponse({"detail": "Request too large."}, status_code=413)
    response = await call_next(request)
    response.headers["X-Trace-Id"] = trace_id
    route = getattr(request.scope.get("route"), "path", "unmatched")
    HTTP_REQUESTS.labels(route, request.method, str(response.status_code)).inc()
    HTTP_SECONDS.labels(route).observe(time.perf_counter() - started)
    return response


async def database_unavailable(request: Request, error: Exception) -> JSONResponse:
    event("database_unavailable", error=type(error).__name__)
    CHAT_REQUESTS.labels("503").inc()
    return JSONResponse({"detail": "The assistant is unavailable right now. Try again shortly."}, status_code=503)


for _error in UNAVAILABLE:
    app.add_exception_handler(_error, database_unavailable)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str | None = Field(default=None, min_length=16, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    message: str = Field(min_length=1, max_length=2000)


class ChatResponse(BaseModel):
    session_id: str
    reply: str
    agents: list[str]


class EndRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(min_length=16, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


def _fail(status: int, detail: str) -> HTTPException:
    CHAT_REQUESTS.labels(str(status)).inc()
    event("chat_rejected", status=status)
    return HTTPException(status_code=status, detail=detail)


@app.post("/api/chat", response_model=ChatResponse)
async def chat(body: ChatRequest, request: Request, identity: Identity = Depends(current_identity)) -> ChatResponse:
    text = body.message.strip()
    if not text:
        raise _fail(400, "Type a message first.")

    state = request.app.state
    if body.session_id:
        session = await run_in_threadpool(state.sessions.load, body.session_id, identity.customer_id)
        if session is None:
            raise _fail(404, "This chat has expired. Start a new chat.")
    else:
        session = await run_in_threadpool(state.sessions.create, identity.customer_id, time.time() + MAX_SESSION_SECONDS)
        await run_in_threadpool(audit.append, "session_start", identity.customer_id, session.id)

    budget = CostTracker.for_session(state.limits, session.state.get("usage"))
    if budget.session_exhausted():
        raise _fail(429, "This chat has reached its limit. Start a new chat.")

    ctx = TurnContext(
        identity=identity,
        authorizer=Authorizer(identity),
        budget=budget,
        state=dict(session.state),
        turn=int(session.state.get("turn", 0)),
        session_id=session.id,
    )
    masked = mask(text)
    try:
        result = await state.coordinator.handle(ctx, session.history, masked)
    except ModelUnavailable as error:
        raise _fail(503, "The assistant is unavailable right now. Try again shortly.") from error
    except ToolServerUnavailable as error:
        raise _fail(503, "Bank services are unavailable right now. Try again shortly.") from error

    state.policy.record_turn(session, masked, result.reply, ctx.updates, budget.session_usage())
    await run_in_threadpool(state.sessions.save, session)
    await run_in_threadpool(
        audit.append,
        "chat_turn",
        identity.customer_id,
        session.id,
        {"agents": result.agents, "turn": session.state.get("turn"), "tokens": budget.session_usage().get("tokens")},
    )
    CHAT_REQUESTS.labels("200").inc()
    event("chat_turn", agents=result.agents, usage=budget.summary())
    return ChatResponse(session_id=session.id, reply=result.reply, agents=result.agents)


@app.post("/api/chat/end", status_code=204)
def end_chat(body: EndRequest, request: Request, identity: Identity = Depends(current_identity)) -> Response:
    sessions = request.app.state.sessions
    if sessions.load(body.session_id, identity.customer_id) is not None:
        sessions.delete(body.session_id)
        audit.append("session_end", identity.customer_id, body.session_id)
    return Response(status_code=204)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/api/ready")
def ready() -> JSONResponse:
    database = is_ready("SESSION_DATABASE_URL")
    DEPENDENCY_UP.labels("postgres").set(1 if database else 0)
    return JSONResponse({"status": "ok" if database else "database unavailable"}, status_code=200 if database else 503)


@app.get("/metrics")
def metrics(request: Request) -> Response:
    refresh_host_metrics()
    database = is_ready("SESSION_DATABASE_URL")
    DEPENDENCY_UP.labels("postgres").set(1 if database else 0)
    if database:
        ACTIVE_SESSIONS.set(request.app.state.sessions.count())
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
