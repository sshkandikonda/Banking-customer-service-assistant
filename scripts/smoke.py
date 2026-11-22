#!/usr/bin/env python3
"""Black-box checks against a running test stack (`make up-test`), through the public HTTPS door.

    python3 scripts/smoke.py              run every check
    python3 scripts/smoke.py --quick      only sign in and one chat turn (used while killing services)

It signs in through Keycloak with the test-only client, so it needs the stack started with
docker-compose.test.yml. Exit code 0 means every check passed.
"""

import argparse
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = os.environ.get("BASE_URL", "https://localhost:8443")
CONTEXT = ssl.create_default_context()
CONTEXT.check_hostname = False
CONTEXT.verify_mode = ssl.CERT_NONE


def demo_password() -> str:
    if os.environ.get("DEMO_PASSWORD"):
        return os.environ["DEMO_PASSWORD"]
    for line in (Path(__file__).resolve().parents[1] / ".env").read_text().splitlines():
        if line.startswith("DEMO_PASSWORD="):
            return line.partition("=")[2].strip()
    raise SystemExit("DEMO_PASSWORD is not set and .env has none.")


def request(method: str, path: str, body=None, token: str | None = None, form: dict | None = None):
    headers = {}
    data = None
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["content-type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = json.dumps(body).encode()
        headers["content-type"] = "application/json"
    if token:
        headers["authorization"] = f"Bearer {token}"
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, context=CONTEXT, timeout=60) as response:
            raw = response.read()
            try:
                return response.status, (json.loads(raw) if raw else None), response.headers
            except ValueError:
                return response.status, raw.decode(errors="replace"), response.headers
    except urllib.error.HTTPError as error:
        raw = error.read()
        try:
            return error.code, json.loads(raw), error.headers
        except ValueError:
            return error.code, raw.decode(errors="replace"), error.headers


def sign_in(username: str) -> str:
    status, body, _ = request(
        "POST",
        "/auth/realms/bank/protocol/openid-connect/token",
        form={"grant_type": "password", "client_id": "bank-test-automation", "username": username, "password": demo_password()},
    )
    if status != 200:
        raise SystemExit(f"sign-in failed for {username}: HTTP {status}")
    return body["access_token"]


RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    RESULTS.append((name, condition, detail))
    print(f"  {'PASS' if condition else 'FAIL'}  {name}" + (f"  ({detail})" if detail and not condition else ""))


def chat(token: str, message: str, session_id: str | None = None):
    body = {"message": message}
    if session_id:
        body["session_id"] = session_id
    return request("POST", "/api/chat", body, token)


def quick() -> bool:
    token = sign_in("priya")
    status, body, _ = chat(token, "what is my balance?")
    ok = status == 200 and "84250.75" in body["reply"]
    check("sign in and ask for a balance", ok, f"{status} {body}")
    return ok


def full() -> None:
    priya, rohan, meera = sign_in("priya"), sign_in("rohan"), sign_in("meera")

    status, body, headers = chat(priya, "what is my balance?")
    check("balance comes from the database", status == 200 and "acc_1 (savings) INR 84250.75" in body["reply"], str(body))
    check("reply carries a trace id", len(headers.get("x-trace-id", "")) == 32)

    status, body, _ = chat(rohan, "what is my balance?")
    check("each customer sees only their own accounts", "acc_2" in body["reply"] and "acc_1" not in body["reply"], str(body))

    status, body, _ = chat(priya, "show my last transactions")
    check("transactions are returned", status == 200 and "Recent transactions" in body["reply"], str(body))

    status, body, _ = chat(priya, "balance")
    session = body["session_id"]
    status, _, _ = chat(rohan, "balance", session_id=session)
    check("another customer cannot use my session", status == 404, str(status))

    status, _, _ = request("POST", "/api/chat", {"message": "hi"})
    check("no token is refused", status == 401)
    status, _, _ = request("POST", "/api/chat", {"message": "hi"}, token="not-a-token")
    check("a garbage token is refused", status == 401)
    status, _, _ = request("POST", "/api/chat", {"message": "hi", "customer_id": "cust_102"}, token=priya)
    check("a customer id in the body is refused", status == 422)

    status, body, _ = chat(meera, "send me a cheque book")
    check("a write is previewed first", status == 200 and "Reply yes to confirm" in body["reply"], str(body))
    session = body["session_id"]
    status, body, _ = chat(meera, "yes", session_id=session)
    check("and applied after confirmation", status == 200 and "Done. Your reference is req_" in body["reply"], str(body))

    status, body, _ = chat(priya, "please raise my credit card limit to 200000")
    check("a high-risk tool is refused without the entitlement", "cannot" in body["reply"].lower(), str(body))

    for path in ("/auth/admin/master/console/", "/auth/realms/master", "/metrics", "/auth/metrics"):
        status, _, _ = request("GET", path)
        check(f"{path} is not public", status == 404, str(status))
    status, _, headers = request("GET", "/")
    check("security headers are set", "strict-transport-security" in {k.lower() for k in headers.keys()})


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true")
    args = parser.parse_args()
    started = time.time()
    print(f"Checking {BASE}")
    if args.quick:
        quick()
    else:
        full()
    failed = [name for name, ok, _ in RESULTS if not ok]
    print(f"{len(RESULTS) - len(failed)}/{len(RESULTS)} passed in {time.time() - started:.1f}s")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
