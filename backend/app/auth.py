"""Authentication (Step 6): who is this?

The API trusts only an access token signed by the identity provider (Keycloak).
The signature is checked against the provider's public keys (JWKS), the issuer and
audience must match, and only RS256 is accepted. The customer id comes from the
signed token, never from the request body or from the model.
"""

import re
from dataclasses import dataclass
from functools import lru_cache

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import get_settings
from app.observability import AUTH_FAILURES

_bearer = HTTPBearer(auto_error=False)
_CUSTOMER_ID = re.compile(r"cust_\d{1,10}")

# Keycloak puts these realm roles on every user. They are not bank entitlements.
_BUILT_IN_ROLES = frozenset({"offline_access", "uma_authorization"})


@dataclass(frozen=True)
class Identity:
    customer_id: str
    name: str
    entitlements: frozenset[str]
    expires_at: int


class IdentityProviderUnavailable(Exception):
    """The provider's public keys could not be fetched and none are cached."""


@lru_cache
def _jwks_client() -> jwt.PyJWKClient:
    settings = get_settings()
    return jwt.PyJWKClient(settings.oidc_jwks_url, cache_keys=True, lifespan=600, timeout=5)


def _entitlements(claims: dict) -> frozenset[str]:
    roles = (claims.get("realm_access") or {}).get("roles") or []
    if not isinstance(roles, list):
        raise jwt.InvalidTokenError("Bad roles.")
    return frozenset(str(role) for role in roles if role not in _BUILT_IN_ROLES and not str(role).startswith("default-roles-"))


def verify_token(token: str) -> Identity:
    settings = get_settings()
    try:
        key = _jwks_client().get_signing_key_from_jwt(token).key
    except jwt.PyJWKClientConnectionError as error:
        raise IdentityProviderUnavailable(str(error)) from error
    claims = jwt.decode(
        token,
        key,
        algorithms=["RS256"],
        audience=settings.oidc_audience,
        issuer=settings.oidc_issuer,
        options={"require": ["exp", "iat", "sub", "iss", "aud"]},
        leeway=10,
    )
    customer_id = claims.get("customer_id")
    if not isinstance(customer_id, str) or not _CUSTOMER_ID.fullmatch(customer_id):
        raise jwt.InvalidTokenError("Bad customer id.")
    return Identity(
        customer_id=customer_id,
        name=str(claims.get("name", "")),
        entitlements=_entitlements(claims),
        expires_at=int(claims["exp"]),
    )


def current_identity(credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> Identity:
    if credentials is None or credentials.scheme.lower() != "bearer":
        AUTH_FAILURES.labels("missing").inc()
        raise HTTPException(status_code=401, detail="Sign in first.", headers={"WWW-Authenticate": "Bearer"})
    try:
        return verify_token(credentials.credentials)
    except IdentityProviderUnavailable as error:
        AUTH_FAILURES.labels("idp_unavailable").inc()
        raise HTTPException(status_code=503, detail="Sign-in is unavailable right now. Try again shortly.") from error
    except jwt.PyJWTError as error:
        AUTH_FAILURES.labels("invalid").inc()
        raise HTTPException(
            status_code=401, detail="Your sign-in has expired. Sign in again.", headers={"WWW-Authenticate": "Bearer"}
        ) from error
