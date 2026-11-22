#!/usr/bin/env python3
"""Write keycloak/generated/realm-bank.json: the bank realm plus a client for automated tests.

The load test and the integration checks need tokens without a browser, so the test stack adds one
extra client that allows the password grant. The normal stack never loads this file, and the web
client stays authorization-code-with-PKCE only in both.
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "keycloak" / "realm-bank.json"
TARGET = ROOT / "keycloak" / "generated" / "realm-bank.json"

TEST_CLIENT = {
    "clientId": "bank-test-automation",
    "name": "Automated tests only (never in the normal stack)",
    "enabled": True,
    "publicClient": True,
    "protocol": "openid-connect",
    "standardFlowEnabled": False,
    "directAccessGrantsEnabled": True,
    "defaultClientScopes": ["banking-assistant"],
}


def main() -> None:
    realm = json.loads(SOURCE.read_text())
    realm["clients"].append(TEST_CLIENT)
    realm["bruteForceProtected"] = False  # the load test signs in many times
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(json.dumps(realm, indent=2))
    print(f"wrote {TARGET.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
