#!/usr/bin/env bash
# Create the encryption key used for 2FA secrets at rest (secrets/app_secret).
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ -s secrets/app_secret ]]; then echo "secrets/app_secret already exists; keeping it"; exit 0; fi
umask 077
python3 -c "import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())" > secrets/app_secret
chmod 644 secrets/app_secret  # read by the container's unprivileged user via a bind mount
echo "Created secrets/app_secret. Back it up: without it, 2FA must be re-enrolled (python -m app.cli reset-admin)."
