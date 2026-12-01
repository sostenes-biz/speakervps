#!/usr/bin/env bash
# Create the encryption key used for 2FA secrets at rest (secrets/app_secret).
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p secrets && chmod 700 secrets
if [[ -s secrets/app_secret ]]; then echo "secrets/app_secret already exists; keeping it"; exit 0; fi
# Fernet key: 32 random bytes, URL-safe base64
openssl rand -base64 32 | tr '+/' '-_' > secrets/app_secret
chmod 644 secrets/app_secret  # the container's unprivileged user reads it via a bind mount; the dir is 700
echo "Created secrets/app_secret. Back it up: without it, 2FA must be re-enrolled (python -m app.cli reset-admin)."
