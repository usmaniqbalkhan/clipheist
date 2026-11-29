"""ClipHeist: the website's Polar webhook (frontend/api/polar-webhook.js). A partial refund keeps the order's clips,
a full one takes them back, a late order.paid never undoes a refund, and an unknown plan is acknowledged instead of
failing for ever. Runs the real handler in Node with a stand-in database; skipped (with a note) without Node."""
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOOK = HERE.parent.parent / "frontend" / "api" / "polar-webhook.js"
# The database side (supabase/004_fixes.sql) runs in Supabase, not here: its rules are checked as written.
sql = (HERE.parent.parent / "supabase" / "004_fixes.sql")
if sql.is_file():
    s = " ".join(sql.read_text(encoding="utf-8").lower().split())
    for name, ok in (("nobody but the server may recalculate a profile",
                      "revoke all on function public.recalc_profile(text) from public, anon, authenticated" in s),
                     ("deleting an order recalculates the buyer", "after insert or update or delete on public.orders" in s
                      and "perform recalc_profile(old.email)" in s),
                     ("a sign-up never fails over an old profile with that email", "exception when unique_violation" in s),
                     ("a refund is final in the database too", "old.status = 'refunded' and new.status <> 'refunded'" in s),
                     ("a changed sign-in email never resets a paid plan (no email-change trigger)",
                      "create trigger on_auth_user_email_changed" not in s)):
        print(("PASS " if ok else "FAIL ") + name)
node = shutil.which("node")
if not node or not HOOK.is_file():
    print("Node or the website is not here: the Polar webhook is not checked on this machine.")
    sys.exit(0)
r = subprocess.run([node, str(HERE / "polar_webhook_check.mjs"), str(HOOK)], capture_output=True, text=True, timeout=60)
print(r.stdout, end="")
print(r.stderr, end="", file=sys.stderr)
sys.exit(r.returncode)
