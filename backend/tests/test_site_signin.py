"""ClipHeist: sign-in happens on the website, so nobody can make a password account here with a customer's email and
spend their clips; the hand-off from the website answers clearly; and nothing people see names the previous owner's
domain. Runs against the code directly with its own empty data folder; Supabase, Google and email are replaced,
so nothing outside it is touched."""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-sitesignin-")
SITE = "https://site.example.test"
BASE = "http://127.0.0.1:8765"
os.environ.update(DATABASE_URL="", PEAKCUT_ACCOUNTS="1", PEAKCUT_VERIFY_EMAIL="0", PEAKCUT_PUBLIC_URL=BASE,
                  PEAKCUT_AI_KEY="", PEAKCUT_AI_KEY_FILE="", PEAKCUT_AI_MODELS="", DEEPSEEK_API_KEY="",
                  PEAKCUT_SMTP_HOST="", GOOGLE_CLIENT_ID="", GOOGLE_CLIENT_SECRET="", GOOGLE_CLIENT_FILE="",
                  PEAKCUT_ASR_URL="", PEAKCUT_ASR_TOKEN="", PEAKCUT_RENDER_URL="",
                  SUPABASE_URL="https://supabase.invalid", SUPABASE_SECRET_KEY="test-secret", CLIPHEIST_SITE=SITE,
                  CLIPHEIST_WATERMARK="", PEAKCUT_CONTACT_EMAIL="", PEAKCUT_LEGAL_NAME="",
                  PEAKCUT_FOLLOW_URL="", PEAKCUT_REPO_URL="")
os.environ.pop("PEAKCUT_FOLLOW_URL")             # the defaults are what is checked
os.environ.pop("PEAKCUT_REPO_URL")
sys.path.insert(0, ".")
import httpx  # noqa: E402
import sqlalchemy as sa  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from studio import auth, config, credits, ctx, db, jobs, mailer, remote_render, render, server  # noqa: E402

db.init()
fails = []
ORIGIN = {"Origin": BASE}
OLD = "clipheist.site"            # the previous owner's domain: never shown to anyone


def check(name, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"   got {got!r}"))
    ok or fails.append(name)


def client():
    return TestClient(server.app, base_url=BASE, follow_redirects=False)


mails = []
mailer.send = lambda to, *a, **k: mails.append(to) or True
# Supabase: the profiles table (credits) and the sign-in check, both stand-ins
PROFILES = {"customer@example.com": {"plan": "pro", "clips_total": 150, "clips_used": 0}}
patches = []


def fake_req(method, path, body=None):
    email = re.search(r"email=eq\.([^&]+)", path).group(1).replace("%40", "@")
    if method == "PATCH":
        patches.append((email, body))
        return []
    return [PROFILES[email]] if email in PROFILES else []


credits._req = fake_req

# ---- (a) password accounts are closed while sign-in is on the website
anon = client()
r = anon.post("/api/auth/signup", json={"email": "customer@example.com", "password": "hunter2hunter2"}, headers=ORIGIN)
check("a password sign-up is refused (it would claim a customer's email)", r.status_code, 404)
check("...and gives no session", "peakcut_session" in r.headers.get("set-cookie", ""), False)
with db.engine.connect() as c:
    check("...and makes no account", c.execute(sa.select(db.users).where(db.users.c.email == "customer@example.com")).first(), None)

# someone who made a password account with a customer's email before this was closed
squat, _ = auth.signup("customer@example.com", "hunter2hunter2")
r = anon.post("/api/auth/login", json={"email": "customer@example.com", "password": "hunter2hunter2"}, headers=ORIGIN)
check("password sign-in is refused for someone who isn't an admin", r.status_code, 403)
check("...with where to sign in instead", ("site.example.test" in r.json().get("detail", ""), OLD in r.text), (True, False))
check("...and gives no session", "peakcut_session" in r.headers.get("set-cookie", ""), False)
p = credits.profile(squat.id, fresh=True)
check("an account that only has a password never sees a customer's clips", (p.get("missing"), p["left"], p.get("plan")), (True, 0, "free"))
credits.spend(squat.id, 5)
check("...and can't spend them", patches, [])

boss, _ = auth.signup("boss@example.com", "adminpass123")
with db.engine.begin() as c:
    c.execute(db.users.update().where(db.users.c.id == boss.id).values(is_admin=True))
auth.forget(boss.id)
r = anon.post("/api/auth/login", json={"email": "boss@example.com", "password": "adminpass123"}, headers=ORIGIN)
check("an admin still signs in with a password (/login?direct=1)", (r.status_code, "peakcut_session" in r.headers.get("set-cookie", "")), (200, True))
r = anon.post("/api/auth/password", json={"current": "adminpass123", "new": "adminpass456"}, headers=ORIGIN)
check("...and can still change it", r.status_code, 200)
check("the app's pages are told sign-in is on the website", (anon.get("/api/public").json().get("site_login"),
                                                             anon.get("/api/status").json().get("site_login")), (True, True))
auth_page = client().get("/login?direct=1").text
check("the admins' sign-in page drops sign-up when sign-in is on the website",
      ("p.site_login" in auth_page, 'location.replace("/login?direct=1")' in auth_page), (True, True))
check("the admins' sign-in page is still there", client().get("/login?direct=1").status_code, 200)

anon.post("/api/auth/forgot", json={"email": "customer@example.com"}, headers=ORIGIN)
check("no password-reset email for someone who isn't an admin", mails, [])
anon.post("/api/auth/forgot", json={"email": "boss@example.com"}, headers=ORIGIN)
check("an admin can still reset their password", mails, ["boss@example.com"])
tok = auth._make_link(squat.id, "reset", 3600)
r = anon.post("/api/auth/reset", json={"token": tok, "password": "newpass12345"}, headers=ORIGIN)
check("a reset link can't give a non-admin a password here", (r.status_code, "peakcut_session" in r.headers.get("set-cookie", "")), (400, False))
check("...and the password is unchanged", auth.verify_password("newpass12345", auth.get_user(squat.id).password_hash), False)

# ---- (b) the hand-off from the website
real_get = httpx.get


def supa(answer):
    def get(url, **kw):
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer[0], json=answer[1], request=httpx.Request("GET", url))
    auth.httpx.get = get


r = anon.post("/api/auth/supabase", json={"access_token": ""}, headers=ORIGIN)
check("an empty hand-off says so (not 'not set up')", (r.status_code, "handed over" in r.json().get("detail", "")), (401, True))
r = anon.post("/api/auth/supabase", headers=ORIGIN)
check("no body at all: the same clear 401, not a 422 list", (r.status_code, isinstance(r.json().get("detail"), str)), (401, True))
supa(httpx.ConnectError("no route to supabase"))
r = anon.post("/api/auth/supabase", json={"access_token": "tok"}, headers=ORIGIN)
check("Supabase unreachable: a friendly 503, not a 500", (r.status_code, "Try again" in r.json().get("detail", "")), (503, True))
supa((502, {"msg": "bad gateway"}))
check("Supabase answering 5xx: also 503", anon.post("/api/auth/supabase", json={"access_token": "tok"}, headers=ORIGIN).status_code, 503)
supa((429, {"msg": "rate limited"}))
r = anon.post("/api/auth/supabase", json={"access_token": "tok"}, headers=ORIGIN)
check("Supabase rate limiting: 503 'try again', not 'expired'", (r.status_code, "Try again" in r.json().get("detail", "")), (503, True))
# a confirmed Supabase user made with an email and password (no Google): it has not proven the address is theirs
supa((200, {"email": "customer@example.com", "email_confirmed_at": "2026-11-20",
            "identities": [{"provider": "email", "identity_data": {"sub": "e-999", "email": "customer@example.com"}}]}))
r = anon.post("/api/auth/supabase", json={"access_token": "tok"}, headers=ORIGIN)
check("a website user without Google is refused",
      (r.status_code, r.json().get("detail"), "peakcut_session" in r.headers.get("set-cookie", "")),
      (401, "Sign in with Google on the website.", False))
check("...and the customer's account is left as it was", auth.get_user(squat.id).google_sub, None)
supa((200, {"email": "stranger@example.com", "email_confirmed_at": "2026-11-20", "identities": []}))
anon.post("/api/auth/supabase", json={"access_token": "tok"}, headers=ORIGIN)
with db.engine.connect() as c:
    check("...and no account is made for a new address either",
          c.execute(sa.select(db.users).where(db.users.c.email == "stranger@example.com")).first(), None)
supa((401, {"msg": "bad jwt"}))
check("a token Supabase rejects: 401 'sign in again'", anon.post("/api/auth/supabase", json={"access_token": "tok"}, headers=ORIGIN).json().get("detail"), "That sign-in has expired. Sign in again.")
supa((200, {"email": "customer@example.com", "email_confirmed_at": "2026-11-20",
            "identities": [{"provider": "google", "identity_data": {"sub": "g-123"}}], "user_metadata": {"full_name": "Real Customer"}}))
sso = client()
r = sso.post("/api/auth/supabase", json={"access_token": "tok"}, headers=ORIGIN)
check("the real owner signs in through the website", (r.status_code, "peakcut_session" in r.headers.get("set-cookie", "")), (200, True))
me = auth.get_user(squat.id)
check("...the password set without proving the email is dropped", (me.google_sub, me.password_hash), ("g-123", None))
check("...and their clips are theirs", credits.profile(me.id, fresh=True)["left"], 150)
r = sso.post("/api/auth/password", json={"new": "somepass12345"}, headers=ORIGIN)
check("someone who signs in on the website can't set a password here (it could never be used)", r.status_code, 403)
check("...and none is set", auth.get_user(me.id).password_hash, None)
st = sso.get("/api/status").json()
check("the app is told the website's address (for its links)", st.get("site"), SITE)
check("no link to the upstream author's Instagram or GitHub", st.get("links"), {"repo": "", "follow": ""})
auth.httpx.get = real_get
hits = [anon.post("/api/auth/supabase", json={"access_token": ""}, headers=ORIGIN).status_code for _ in range(45)]
check("too many hand-offs from one address: 429", hits[-1], 429)

# ---- (c) the website by its address, never the old domain
fresh, _ = auth._create("new@example.com", "New", google_sub="g-new")
p = credits.profile(fresh.id, fresh=True)
check("no profile yet: nothing left to spend (the sidebar must not say 3 clips left)", (p.get("missing"), p["left"]), (True, 0))
with ctx.as_user(fresh.id):
    try:
        server._credits()
        detail = ""
    except HTTPException as e:
        detail = e.detail
check("no profile: told to sign in on the website, by its address", ("site.example.test" in detail, OLD in detail), (True, False))
check("out of clips: sent to the website's pricing", credits.msg_out(), "You're out of clips. Get more at site.example.test/pricing.")
check("a live recording stopped for clips says the same", credits.msg_out("Stopped: ").startswith("Stopped: You're out"), True)
saved = config.SITE_HOST
config.SITE_HOST = ""
check("without a website address: plain words, no domain", credits.msg_signup(), "Sign in once at the ClipHeist website with this Google account to get your free clips.")
config.SITE_HOST = saved

# ---- the free-plan mark
check("the mark is ClipHeist unless set", config.WATERMARK, "ClipHeist")
check("the Modal clip maker gets the mark's words with each clip", "watermark_text" in remote_render.CLIP_FIELDS, True)
from unittest.mock import patch  # noqa: E402
with patch.object(render, "_render_in", return_value={"file": "a.mp4"}) as enc:
    render.render_clip(Path("x.mp4"), Path(os.environ["PEAKCUT_DATA"]) / "o", "a", {"start": 0, "end": 5, "watermark": True}, [], 1920, 1080)
    check("a free clip carries this server's mark", enc.call_args.kwargs.get("watermark"), "ClipHeist")
    render.render_clip(Path("x.mp4"), Path(os.environ["PEAKCUT_DATA"]) / "o", "a", {"start": 0, "end": 5, "watermark": True, "watermark_text": "Mine: 100% ok's"}, [], 1920, 1080)
    check("...or the words sent with the clip", enc.call_args.kwargs.get("watermark"), "Mine: 100% ok's")
    render.render_clip(Path("x.mp4"), Path(os.environ["PEAKCUT_DATA"]) / "o", "a", {"start": 0, "end": 5}, [], 1920, 1080)
    check("a paid clip has none", enc.call_args.kwargs.get("watermark"), "")
if shutil.which("ffmpeg"):
    # a real clip with a mark full of characters that would break a filter written inline
    tmp = Path(tempfile.mkdtemp(prefix="pc-wm-"))
    src = tmp / "src.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=30:duration=3", "-f", "lavfi",
                    "-i", "sine=frequency=440:duration=3", "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(src)], check=True)
    out = render.render_clip(src, tmp / "out", "wm", {"start": 0.2, "end": 2.2, "watermark": True, "watermark_text": "it's 100%: ok"}, [], 640, 360)
    check("a free clip with a mark made of quotes, colons and % renders", (tmp / "out" / out["file"]).is_file(), True)
    shutil.rmtree(tmp, ignore_errors=True)
check("the render code no longer names the old domain", OLD in Path(render.__file__).read_text(), False)
with patch.object(render, "_render_in", return_value={"file": "a.mp4"}):
    got = render.render_clip(Path("x.mp4"), Path(os.environ["PEAKCUT_DATA"]) / "o", "a", {"start": 0, "end": 5, "watermark": True}, [], 1920, 1080)
    check("a made clip records the words drawn on it", got.get("mark"), "ClipHeist")
    got = render.render_clip(Path("x.mp4"), Path(os.environ["PEAKCUT_DATA"]) / "o", "a", {"start": 0, "end": 5}, [], 1920, 1080)
    check("...and a paid clip records none", got.get("mark"), "")


# a Modal clip maker deployed before the mark's words were sent draws the old domain: such a clip is made here
def modal_answer(meta):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("meta.json", json.dumps(meta))
        z.writestr("c9.mp4", b"video")
    return lambda *a, **k: httpx.Response(200, content=buf.getvalue(), request=httpx.Request("POST", "https://m.example.test"))


rjob = {"dir": tempfile.mkdtemp(prefix="pc-rr-"), "duration": 100, "options": {"quality": 720}, "source": {"url": "https://example.test/v"}}
rclip = {"id": "c9", "start": 20, "end": 40}
old_meta = {"offset": 12, "src_end": 48, "start": 20, "end": 40, "width": 1280, "height": 720, "layout": "zoom"}
with patch.object(remote_render.httpx.Client, "post", modal_answer(old_meta)):
    try:
        remote_render.cut(rjob, rclip, [], None, {"watermark": True, "watermark_text": "ClipHeist"})
        stale = "no error"
    except RuntimeError as e:
        stale = str(e)
    check("an out-of-date Modal clip maker is not used for a free clip (it would draw the old mark)", "out of date" in stale, True)
    check("...and nothing it sent is kept", (Path(rjob["dir"]) / "clips" / "c9.mp4").exists(), False)
    check("...a paid clip (no mark) still uses it", remote_render.cut(rjob, rclip, [], None, {"watermark": False}).get("layout"), "zoom")
with patch.object(remote_render.httpx.Client, "post", modal_answer(dict(old_meta, mark="ClipHeist"))):
    check("a current Modal clip maker says which mark it drew",
          remote_render.cut(rjob, rclip, [], None, {"watermark": True, "watermark_text": "ClipHeist"}).get("mark"), "ClipHeist")

# "same link, made once": free clips made before the new mark are never handed to anyone again
LINK = "https://www.youtube.com/watch?v=abcdefghijk"
jd = Path(tempfile.mkdtemp(prefix="pc-reuse-"))
(jd / "c1.mp4").write_bytes(b"x")


def done_job(jid, watermark, mark=None):
    with ctx.as_user("reuse-tester"):
        opts = jobs.resolve_options({}, None)[0]       # the settings a new video from this link would get
    c = {"id": "c1", "status": "done", "src": str(jd / "c1.mp4"), "score": 5, "start": 0, "end": 20,
         "version": 1, "ai_text": {}, "look": opts.get("look")}      # as the AI first made it: the only kind reused
    if mark is not None:
        c["mark"] = mark
    with jobs._lock:
        jobs._jobs[jid] = {"id": jid, "status": "done", "kind": "video", "source": {"type": "url", "url": LINK}, "dir": str(jd),
                           "options": opts, "watermark": watermark, "clips": [c]}


def find_ready(*a, **k):                     # the server looks for reuse inside a person's request
    with ctx.as_user("reuse-tester"):
        return jobs.find_ready(*a, **k)


done_job("old-free", True)                       # made before this fix: no record of its mark (it says the old domain)
done_job("old-free-2", True, "clipheist.site")
check("a free clip with an old mark is not reused for a free user", find_ready(LINK, {}, watermark=True), None)
done_job("old-paid", False)
check("...while a paid clip is still reused for a paying user", (find_ready(LINK, {}, watermark=False) or [{}])[0].get("id"), "old-paid")
done_job("new-free", True, "ClipHeist")
found = find_ready(LINK, {}, watermark=True)
check("a free clip with today's mark is reused", (found or [{}])[0].get("id"), "new-free")
check("...and the copy keeps the record of its mark", [c.get("mark") for c in found[1]], ["ClipHeist"])
for jid in ("old-free", "old-free-2", "old-paid", "new-free"):
    jobs._jobs.pop(jid, None)

# without the website's address the server says so when it starts
saved_site, server.SITE = server.SITE, ""
out = io.StringIO()
with patch.object(render, "install_fonts"), patch("sys.stdout", out):
    server._startup()
server.SITE = saved_site
check("sign-in on the website without CLIPHEIST_SITE: a warning at start", "CLIPHEIST_SITE" in out.getvalue(), True)

# ---- pages
page = anon.get("/sso").text
check("the sign-in hand-off page points at the website", (SITE in page, "__CLIPHEIST_SITE__" in page, OLD in page), (True, False, False))
node = shutil.which("node")
if node:
    fn = re.search(r"function safeNext\(.*?\n}\n", page, re.S).group(0)
    cases = ["/app", "/app/videos?x=1#y", "/\\evil.example/x", "/\\\\evil.example", "/\t/evil.example", "//evil.example",
             "https://evil.example", "/%5Cevil.example", "javascript:alert(1)", "", None]
    js = fn + "for (const n of %s) console.log(JSON.stringify(safeNext(n, 'https://app.example.test')));" % \
        __import__("json").dumps(cases)
    got = subprocess.run([node, "-e", js], capture_output=True, text=True).stdout.split()
    got = [__import__("json").loads(x) for x in got]
    check("after sign-in, only a path on this app is followed (backslash, tab, // and other sites go to /app)", got,
          ["/app", "/app/videos?x=1#y", "/app", "/app", "/app", "/app", "/app", "/%5Cevil.example", "/app", "/app", "/app"])
sm = anon.get("/sitemap.xml").text
check("the sitemap lists no address that only redirects to the website", [u for u in ("/</loc>", "/signup<", "/login<") if u in sm], [])
check("...and still lists the legal pages", all(f"{BASE}/{p}<" in sm for p in ("terms", "privacy", "acceptable-use")), True)
for path in ("/terms", "/privacy", "/acceptable-use", "/data-deletion"):
    t = anon.get(path).text
    check(f"{path}: has the contact address", "mailto:contactusmaniqbal@gmail.com" in t, True)
    check(f"{path}: no 'open source', 'free of charge', upstream landing links or the old domain",
          [w for w in ("open source", "free of charge", "/#open", "/#features", 'href="/signup"', "the contact details on our website", OLD) if w.lower() in t.lower()], [])
    check(f"{path}: the footer links go to the website", f'href="{SITE}/pricing"' in t and f'href="{SITE}/start"' in t, True)
pv = anon.get("/privacy").text
check("the app's privacy page points at the website's policy as the main one", f'href="{SITE}/privacy"' in pv, True)
check("...and says the same as it: no passwords, the services that handle data", all(w in pv for w in ("There are no passwords", "Supabase", "Modal", "Polar", "DeepSeek")), True)
app_page = sso.get("/app").text
check("the app page names no fixed website address", (OLD in app_page, "instagram.com/haziq" in app_page), (False, False))
check("Send feedback goes to the in-app inbox", 'send("/api/feedback"' in app_page, True)
check("What's new promises no Gemini key, and Schedule no Instagram or TikTok",
      [w for w in ("needs a Gemini key", "Every post on YouTube, Instagram and TikTok", "Connect YouTube, Instagram or TikTok") if w in app_page], [])
check("the sidebar no longer says YouTube is connected without looking", "<span>Connected YouTube</span>" in app_page, False)

print("ALL PASSED" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
