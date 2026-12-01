#!/usr/bin/env bash
# Revoke a client's API key: scripts/revoke-key.sh <client-name>
set -euo pipefail
name="${1:?usage: $0 <client-name>}"
cd "$(dirname "$0")/.."
grep -q "^$name " secrets/api_keys || { echo "client '$name' not found" >&2; exit 1; }
sed -i "/^$name /d" secrets/api_keys
echo "Revoked $name. Restart to apply: docker compose restart speakervps"
