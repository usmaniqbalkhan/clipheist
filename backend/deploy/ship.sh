#!/bin/bash
# Ship everything: commit + push main (Vercel redeploys the website from it), then the AWS server pulls the same
# commit and rebuilds (push_aws.sh). The push comes first: the server can only pull what is on GitHub.
set -euo pipefail
cd "$(dirname "$0")/../.."
git add -A
if git status --short | grep -qiE '(^|/)\.env|\.pem$|secrets/'; then
  echo "Refusing: a secret file is staged." >&2; git reset -q; exit 1
fi
git commit -q -m "${1:-ClipHeist: update}

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" || echo "nothing new to commit"
git push origin main
bash backend/deploy/push_aws.sh
echo "Shipped. Vercel builds the website in about a minute."
