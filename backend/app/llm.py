"""Model clients (Step 1 and Step 10).

There are two models:
- self-hosted (Ollama, inside the bank): sees balances, transactions, and names
- third-party (outside the bank): only ever reached through RedactingClient

In the lab, the third-party model is an OpenAI-compatible endpoint if
THIRD_PARTY_LLM_URL is set. Otherwise the same Ollama stands in for it, so the
redaction path still runs on every call.
"""

import json
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.observability import LLM_CALLS, LLM_SECONDS, Timer, event
from app.redaction import redact


class ModelUnavailable(Exception):
    """The model could not be reached or returned nothing usable."""


@dataclass
class ChatResult:
    message: dict
    prompt_tokens: int
    completion_tokens: int


class ChatModel(Protocol):
    provider: str
    model: str

    async def chat(self, messages: list[dict], tools: list[dict] | None = None, json_mode: bool = False) -> ChatResult: ...


class OllamaClient:
    def __init__(self, url: str, model: str, timeout: int, provider: str = "self_hosted"):
        self.url = url
        self.model = model
        self.timeout = timeout
        self.provider = provider

    async def chat(self, messages: list[dict], tools: list[dict] | None = None, json_mode: bool = False) -> ChatResult:
        payload: dict = {"model": self.model, "messages": messages, "stream": False, "options": {"temperature": 0}}
        if tools:
            payload["tools"] = tools
        if json_mode:
            payload["format"] = "json"
        try:
            with Timer() as timer:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    response = await client.post(self.url, json=payload)
                response.raise_for_status()
                data = response.json()
                message = data["message"]
            if not isinstance(message, dict):
                raise TypeError("message is not an object")
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as error:
            LLM_CALLS.labels("-", self.provider, "error").inc()
            event("llm_error", provider=self.provider, model=self.model, error=type(error).__name__)
            raise ModelUnavailable("The model is not available.") from error
        LLM_SECONDS.labels(self.provider).observe(timer.seconds)
        return ChatResult(message, int(data.get("prompt_eval_count") or 0), int(data.get("eval_count") or 0))


class OpenAICompatibleClient:
    def __init__(self, base_url: str, model: str, api_key: str, timeout: int):
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.model = model
        self.api_key = api_key
        self.timeout = timeout
        self.provider = "third_party"

    async def chat(self, messages: list[dict], tools: list[dict] | None = None, json_mode: bool = False) -> ChatResult:
        payload: dict = {"model": self.model, "messages": messages, "temperature": 0}
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        headers = {"authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        try:
            with Timer() as timer:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    response = await client.post(self.url, json=payload, headers=headers)
                response.raise_for_status()
                data = response.json()
                message = data["choices"][0]["message"]
            usage = data.get("usage") or {}
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as error:
            LLM_CALLS.labels("-", self.provider, "error").inc()
            event("llm_error", provider=self.provider, model=self.model, error=type(error).__name__)
            raise ModelUnavailable("The model is not available.") from error
        LLM_SECONDS.labels(self.provider).observe(timer.seconds)
        return ChatResult(message, int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0))


class RedactingClient:
    """The only way to reach the third-party model. It never sees tools or raw customer data."""

    def __init__(self, inner: ChatModel, names: tuple[str, ...] = ()):
        self._inner = inner
        self._names = names
        self.provider = inner.provider
        self.model = inner.model

    def for_names(self, names: tuple[str, ...]) -> "RedactingClient":
        return RedactingClient(self._inner, names)

    async def chat(self, messages: list[dict], tools: list[dict] | None = None, json_mode: bool = False) -> ChatResult:
        if tools:
            raise ValueError("The third-party model is never given bank tools.")
        cleaned = [
            {"role": m["role"], "content": redact(str(m.get("content") or ""), self._names)}
            for m in messages
            if m.get("role") in ("system", "user", "assistant")
        ]
        return await self._inner.chat(cleaned, json_mode=json_mode)


def build_models(settings) -> tuple[ChatModel, RedactingClient]:
    self_hosted = OllamaClient(settings.ollama_url, settings.model, settings.llm_timeout_seconds)
    if settings.third_party_url:
        outside: ChatModel = OpenAICompatibleClient(
            settings.third_party_url, settings.third_party_model, settings.third_party_api_key, settings.llm_timeout_seconds
        )
    else:
        outside = OllamaClient(
            settings.ollama_url, settings.third_party_model, settings.llm_timeout_seconds, provider="third_party_standin"
        )
    return self_hosted, RedactingClient(outside)


def parse_arguments(raw) -> dict:
    """Tool arguments arrive as a dict from Ollama and as a JSON string from OpenAI-style servers."""
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str):
        value = json.loads(raw) if raw.strip() else {}
        if isinstance(value, dict):
            return value
    raise ValueError("Tool arguments are not an object.")
