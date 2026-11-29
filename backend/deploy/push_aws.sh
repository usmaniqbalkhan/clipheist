#!/bin/bash
# Update the app on AWS: the server pulls main from GitHub (so push first), the new keys from the local .env are
# added to the server's .env (values never printed), and the app is rebuilt.
#   CLIPHEIST_AWS_HOST  default ubuntu@16.179.102.203
#   CLIPHEIST_AWS_KEY   default ~/.ssh/clipheist_aws
set -euo pipefail
cd "$(dirname "$0")/../.."
H="${CLIPHEIST_AWS_HOST:-ubuntu@16.179.102.203}"
S="ssh -i ${CLIPHEIST_AWS_KEY:-$HOME/.ssh/clipheist_aws} -o BatchMode=yes"
KEYS="PEAKCUT_ASR_URL PEAKCUT_ASR_TOKEN PEAKCUT_RENDER_URL PEAKCUT_RENDER_TOKEN DEEPSEEK_API_KEY"
# copy only these keys from the local .env, replacing any old line for the same key
if [ -f backend/.env ]; then
  { grep -E "^(${KEYS// /|})=" backend/.env || true; } | \
    $S "$H" "set -e; f=~/clipheist/backend/.env; umask 077; new=\$(cat); [ -n \"\$new\" ] || exit 0; for k in $KEYS; do sed -i \"/^\$k=/d\" \$f; done; tail -c1 \$f | read -r _ || echo >> \$f; printf '%s\n' \"\$new\" >> \$f; chmod 600 \$f; grep -o '^[A-Z_]*=' \$f | tr '\n' ' '; echo"
fi
$S "$H" 'cd ~/clipheist && git pull --ff-only && cd backend && sudo docker compose up -d --build 2>&1 | tail -5 && sudo docker compose ps --format "{{.Name}} {{.Status}}"'
