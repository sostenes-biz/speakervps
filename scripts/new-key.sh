#!/usr/bin/env bash
# Create an API key for a client: scripts/new-key.sh <client-name>
# Prints the key once; only its SHA-256 hash is stored in secrets/api_keys.
set -euo pipefail
name="${1:?usage: $0 <client-name>}"
[[ "$name" =~ ^[a-zA-Z0-9_-]+$ ]] || { echo "client name: letters, digits, - and _ only" >&2; exit 1; }
cd "$(dirname "$0")/.."
file=secrets/api_keys
touch "$file" && chmod 644 "$file"
if grep -q "^$name " "$file"; then echo "client '$name' already exists; revoke it first" >&2; exit 1; fi
key="spk_$(openssl rand -hex 24)"
echo "$name $(printf '%s' "$key" | sha256sum | cut -d' ' -f1)" >> "$file"
echo "API key for $name (store it now, it is not saved anywhere):"
echo "$key"
echo "Restart to apply: docker compose restart speakervps"
