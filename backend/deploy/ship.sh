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
# The Modal clip maker runs its own copy of studio/ (render.py and the rest): redeploy it with the same commit, or
# free-plan clips keep its old watermark (the server then makes those clips itself, slower). Workspace usman8pakistan.
#   CLIPHEIST_MODAL  the modal CLI (default: the one in ~/Desktop/Claude/YTP-Pipeline/ytp-modal/.venv)
#   MODAL_PROFILE    default newacct (the profile whose token works for usman8pakistan)
M="${CLIPHEIST_MODAL:-$HOME/Desktop/Claude/YTP-Pipeline/ytp-modal/.venv/bin/modal}"
if [ -x "$M" ]; then
  (cd backend && MODAL_PROFILE="${MODAL_PROFILE:-newacct}" "$M" deploy deploy/modal_render.py) \
    || echo "WARNING: the Modal clip maker did not redeploy. Run: cd backend && $M deploy deploy/modal_render.py" >&2
else
  echo "WARNING: no modal CLI at $M, so the Modal clip maker was not redeployed (set CLIPHEIST_MODAL)." >&2
fi
echo "Shipped. Vercel builds the website in about a minute."
