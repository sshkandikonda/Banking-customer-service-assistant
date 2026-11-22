#!/usr/bin/env bash
# Scan the built images for known vulnerabilities with Trivy (the same check CI runs before a release).
#
#   make scan
#
# Fails on any HIGH or CRITICAL finding that has a fix available.
set -euo pipefail
cd "$(dirname "$0")/.."

TRIVY=(docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v "$HOME/.cache/trivy:/root/.cache" aquasec/trivy:0.57.1)
IMAGES=("banking-assistant/backend:${VERSION:-dev}" "banking-assistant/edge:${VERSION:-dev}")
STATUS=0
for IMAGE in "${IMAGES[@]}"; do
  echo "== $IMAGE"
  "${TRIVY[@]}" image --quiet --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1 "$IMAGE" || STATUS=1
done
exit $STATUS
