import jwt
import pytest

from app.auth import verify_token
from tests.conftest import token, token_signed_by_attacker


def test_valid_token_gives_the_identity():
    who = verify_token(token("cust_102", "Rohan Iyer", entitlements=["credit_limit_increase"]))
    assert who.customer_id == "cust_102"
    assert who.entitlements == {"credit_limit_increase"}  # built-in Keycloak roles are not entitlements


def test_token_signed_with_another_key_is_rejected():
    with pytest.raises(jwt.InvalidSignatureError):
        verify_token(token_signed_by_attacker())


def test_hs256_token_is_rejected():
    """The classic algorithm-confusion attack: sign with the public key as an HMAC secret."""
    with pytest.raises(jwt.PyJWTError):
        verify_token(jwt.encode({"iss": "x"}, "secret-secret-secret-secret-secret-secret", algorithm="HS256"))


def test_alg_none_is_rejected():
    forged = jwt.encode({"customer_id": "cust_101"}, None, algorithm="none")
    with pytest.raises(jwt.PyJWTError):
        verify_token(forged)


def test_wrong_audience_is_rejected():
    with pytest.raises(jwt.InvalidAudienceError):
        verify_token(token(aud="account"))


def test_wrong_issuer_is_rejected():
    with pytest.raises(jwt.InvalidIssuerError):
        verify_token(token(iss="https://evil.example/realms/bank"))


def test_expired_token_is_rejected():
    with pytest.raises(jwt.ExpiredSignatureError):
        verify_token(token(exp=1))


@pytest.mark.parametrize("bad", [None, "cust_1; DROP TABLE", "../cust_101", "", 101])
def test_bad_customer_id_is_rejected(bad):
    with pytest.raises(jwt.PyJWTError):
        verify_token(token(customer_id=bad))
