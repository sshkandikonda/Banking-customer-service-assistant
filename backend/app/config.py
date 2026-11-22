"""Every setting that changes between machines comes from the environment."""

import os
from dataclasses import dataclass
from functools import lru_cache


def _int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


@dataclass(frozen=True)
class Settings:
    ollama_url: str
    model: str
    third_party_url: str
    third_party_model: str
    third_party_api_key: str
    llm_timeout_seconds: int

    oidc_issuer: str
    oidc_audience: str
    oidc_jwks_url: str

    session_keys: str
    session_idle_minutes: int
    session_history_limit: int

    accounts_mcp_url: str
    transactions_mcp_url: str
    service_mcp_url: str
    mcp_timeout_seconds: int

    max_tool_rounds: int
    max_steps_per_turn: int
    max_tool_calls_per_turn: int
    max_tokens_per_turn: int
    max_tokens_per_session: int


@lru_cache
def get_settings() -> Settings:
    model = os.environ.get("MODEL") or "qwen2.5:7b"
    return Settings(
        ollama_url=os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434/api/chat"),
        model=model,
        third_party_url=os.environ.get("THIRD_PARTY_LLM_URL", ""),
        third_party_model=os.environ.get("THIRD_PARTY_MODEL") or model,
        third_party_api_key=os.environ.get("THIRD_PARTY_API_KEY", ""),
        llm_timeout_seconds=_int("LLM_TIMEOUT_SECONDS", 120),
        oidc_issuer=os.environ.get("OIDC_ISSUER", "https://localhost:8443/auth/realms/bank"),
        oidc_audience=os.environ.get("OIDC_AUDIENCE", "banking-assistant"),
        oidc_jwks_url=os.environ.get("OIDC_JWKS_URL", "http://keycloak:8080/auth/realms/bank/protocol/openid-connect/certs"),
        session_keys=os.environ.get("SESSION_KEYS", ""),
        session_idle_minutes=_int("SESSION_IDLE_MINUTES", 15),
        session_history_limit=_int("SESSION_HISTORY_LIMIT", 20),
        accounts_mcp_url=os.environ.get("ACCOUNTS_MCP_URL", "http://127.0.0.1:9001/mcp"),
        transactions_mcp_url=os.environ.get("TRANSACTIONS_MCP_URL", "http://127.0.0.1:9002/mcp"),
        service_mcp_url=os.environ.get("SERVICE_MCP_URL", "http://127.0.0.1:9003/mcp"),
        mcp_timeout_seconds=_int("MCP_TIMEOUT_SECONDS", 15),
        max_tool_rounds=_int("MAX_TOOL_ROUNDS", 4),
        max_steps_per_turn=_int("MAX_STEPS_PER_TURN", 10),
        max_tool_calls_per_turn=_int("MAX_TOOL_CALLS_PER_TURN", 6),
        max_tokens_per_turn=_int("MAX_TOKENS_PER_TURN", 24000),
        max_tokens_per_session=_int("MAX_TOKENS_PER_SESSION", 150000),
    )
