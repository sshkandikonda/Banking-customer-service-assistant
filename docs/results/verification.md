# Verification results

What was run against this system, what it showed, and what it does not show. Run on 2026-11-22 on a MacBook with Docker Desktop, against the test stack (`make up-test`): the real PostgreSQL, Keycloak, TLS gateway, tool servers and two API replicas, with a fake model.

| Check | Command | Result |
|---|---|---|
| Backend lint, security analysis, unit and integration tests on PostgreSQL | `make test` (ruff, bandit, pytest) | ruff clean, bandit clean, 85 tests passed |
| Dependency vulnerabilities (Python) | `pip-audit -r requirements.txt --strict` | none found |
| Black-box checks through the public HTTPS door | `python3 scripts/smoke.py` | 16 of 16 passed |
| Browser tests with a real Keycloak sign-in | `make e2e` | 15 of 15 passed |
| Load test, 20 concurrent customers, 165 s | `make load` | 1955 chat turns, 0.00% failed, p95 816 ms, p99 891 ms, all checks passed |
| Audit hash chain after the load test | `make verify-audit` | 7849 rows, chain intact |
| Failure injection | `make chaos` | 9 of 9 scenarios passed, see [chaos.md](chaos.md) |
| Image vulnerability scan | `make scan` | 0 HIGH, 0 CRITICAL in both images (after the fix below) |
| Backup and restore drill | `make backup`, `make restore` | data restored, audit chain intact, smoke 16 of 16 afterwards (details below) |
| Workflow file | actionlint 1.7.4 | no findings |

## The image scan found real problems, and they were fixed

The first Trivy run failed:

| Image | HIGH and CRITICAL with a fix available | Where |
|---|---|---|
| `banking-assistant/backend` | 52 | Debian packages: OpenSSL, GnuTLS, PCRE2, Kerberos, perl-base. None in Python packages |
| `banking-assistant/edge` | 40 | Alpine packages: OpenSSL, libpng, libxml2, expat, musl, zlib. |

Cause: both images were built on base images pinned to a version from some months ago, and the pin had gone stale. Fix: `apt-get upgrade` and `apk upgrade` as a build step in `backend/Dockerfile` and `edge/Dockerfile`, on top of the pinned base. The rescan found 0 and 0. CI runs the same scan on every pull request, so a stale pin fails the build instead of waiting to be noticed.

## The restore drill

On the test stack:

1. `make backup` wrote a dump of the assistant database and one of Keycloak's, and listed the contents of each to prove it is readable.
2. All rows in `service_requests` were deleted by hand to simulate damage.
3. `make restore` stopped the API and tool servers, rebuilt the schema from the dump, re-applied the database roles and grants, and started the services.
4. After the restore `service_requests` had its 167 rows back, the audit chain reported 4024 rows intact, and the 16 smoke checks passed.

Not drilled: restoring the Keycloak dump, and a restore onto an empty machine.

## Bugs found while verifying

- **The evaluation suite was broken.** `backend/evals/run.py` still copied a JSON bank file that no longer exists after the move to PostgreSQL, so `make eval` crashed on import. It now resets the three demo customers in a local throwaway PostgreSQL before each case, and refuses to run against a database that is not on the machine. It was checked against the fake model: all 15 cases run, 12 pass, and the three failures are the fake's limited routing, which is expected.
- **A stale test and a dead package.** `test_idp.py` tested the old demo login server, which Keycloak replaced, and it failed. The server and the test were removed, and the evaluation's user list moved to `backend/evals/users.json` without password hashes.
- **Four bandit findings in `bank/store.py`.** The query builder joins fixed text fragments, and every value is a bound parameter, so these are false positives. They are marked with a reason so the CI security step can fail on a real finding.
- **`verify-audit`, `backup` and `restore` only worked on the normal stack.** They now honour `COMPOSE_FILE`, see the [runbook](../RUNBOOK.md).

## Supply chain: are the packages genuine and safe

Checked on 2026-11-22 against the lock files, the installed virtual environment, the public registries, and the image publishers. This is a check of where packages came from and of known vulnerabilities. It is not an audit of their source code.

**Where each kind of package comes from**

| Kind | Count | Result |
|---|---|---|
| npm packages, `frontend/` | 174 installed on Linux (222 in the lock file, the rest are macOS-only) | `npm audit signatures`: all signatures verified. 55 carry provenance attestations, which tie each build to its source repository. Every lock entry resolves to `registry.npmjs.org` and has an integrity hash |
| npm packages, `e2e/` | 3 installed | Signatures and attestations verified |
| Python packages, installed in `.venv` | 93 | Each one exists on PyPI, and each homepage matches the project it names. `pip check` reports no broken requirements. PyPI publishes no attestations for these, so pip cannot verify them cryptographically |
| Docker images | 16 (15 pinned by tag, Ollama pinned by digest) | Each tag resolves to a digest, and each has a provenance attestation and an SBOM. The 15 tag-pinned images could change if the publisher re-tagged them, so pinning them by digest is the stronger option |
| GitHub Actions in `checks.yml` | `checkout`, `setup-python`, `setup-node`, `upload-artifact` | GitHub's own actions, pinned to major version tags. Not pinned to commit SHAs |

**Known vulnerabilities**

| Where | Finding | Shipped to users? | Status |
|---|---|---|---|
| Python, the whole venv | `pip` 26.1.1 has 2 advisories (PYSEC-2026-196, PYSEC-2026-3721), fixed in 26.2 | No. `pip` is the installer, not a runtime dependency. The Python images were scanned by Trivy with no findings | Not fixed |
| Python, `requirements.txt` | None (`pip-audit --strict` passes) | Yes | Clean |
| npm, production dependencies (`oidc-client-ts`, `react`, `react-dom`) | None (`npm audit --omit=dev` finds 0) | Yes | Clean |
| npm, `frontend/` build and test tools | `vitest` 2.1.9 (critical, a code-execution advisory through its UI server), `tinypool` 1.1.1 (critical, prototype pollution to code execution), `vite` 5.4.21 (high), `esbuild` 0.21.5 (moderate, dev server only), `vite-node`, `@vitest/mocker` | No. These run on a developer's machine and in CI tests. The built page is served by nginx without them | Not fixed. Fix is `vitest` 4.1.12 or later, a major-version upgrade |
| npm, `e2e/` | `@playwright/test` and `playwright` 1.49.1 (high): browser downloads skip SSL certificate checks | No. Runs only in the test container | Not fixed. Fix is 1.55.1 or later |

The CI frontend job audits only production dependencies, so it passes. It does not audit the test tools, and the e2e folder has no audit step, so these findings would not block a pull request.

**Notes**

- The package names were compared against the projects they claim to be. None looks like a lookalike of a known package. The two names that looked unusual, `httpx2` and `httpcore2`, come from the Pydantic project and are dependencies of the `mcp` SDK.
- The venv runs Python 3.14 and CI and the Docker images run Python 3.12. Results can differ slightly between them.
- Signatures show that the registry published a package through its normal pipeline. They do not show that the code is free of bugs or malicious logic. For that, the review would need to read the code.

## What these results do not show

- **How good or fast the real model is.** Everything above except the evaluation suite uses a fake model that answers in 150 ms. The evaluation suite is the only check of the real model's behaviour and it was not run against `qwen2.5:7b` in this session, so the last real-model result is older than this build. Run `make eval` before quoting a pass rate.
- **Capacity.** The load test stopped at 20 users. Nobody found the point where it breaks.
- **Anything outside one machine.** No network partitions, no second host, no cloud.
- **Security beyond the checks listed in [THREAT_MODEL.md](../THREAT_MODEL.md).** No external penetration test was done.
