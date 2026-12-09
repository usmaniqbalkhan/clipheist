"""ClipHeist clip credits, kept in Supabase (table `profiles`, filled by the website's sign-up and Polar orders).

A profile is matched by the user's email. Without SUPABASE_URL / SUPABASE_SECRET_KEY (local runs), credits are off
and everyone is unlimited. Admins are never charged.
"""
import json
import os
import threading
import time
import urllib.parse
import urllib.request

from . import auth, config, ctx

URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
KEY = os.environ.get("SUPABASE_SECRET_KEY", "")
FREE = {"plan": "free", "clips_total": 3, "clips_used": 0}
_lock = threading.Lock()
_cache: dict = {}


def enabled() -> bool:
    return bool(URL and KEY)


def _req(method: str, path: str, body=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(f"{URL}/rest/v1/{path}", data=data, method=method, headers={
        "apikey": KEY, "Authorization": f"Bearer {KEY}", "Content-Type": "application/json",
        "Prefer": "return=representation"})
    with urllib.request.urlopen(r, timeout=8) as resp:
        return json.loads(resp.read() or b"null")


# A free Supabase project goes to sleep after about a week with no requests, and then every sign-in on the website
# fails until someone wakes it by hand. One tiny read every few hours keeps it awake.
KEEP_AWAKE_EVERY = 6 * 3600
_awake_started = False


def keep_awake():
    """Start the background read that keeps the Supabase project from pausing (once; nothing without Supabase)."""
    global _awake_started
    if not enabled() or _awake_started:
        return
    _awake_started = True

    def loop():
        while True:
            try:
                _req("GET", "profiles?select=id&limit=1")
            except Exception as e:  # noqa: BLE001 - asleep, or a network blip: the next round tries again
                print(f"[supabase] keep-awake read failed: {e}", flush=True)
            time.sleep(KEEP_AWAKE_EVERY)
    threading.Thread(target=loop, daemon=True, name="supabase-keep-awake").start()


def _user(uid=None):
    return auth.get_user(uid or ctx.uid())


# The website by its address (CLIPHEIST_SITE), or in plain words when that is not set.
def _site(path=""):
    return config.SITE_HOST + path if config.SITE_HOST else "the ClipHeist website"


def msg_signup() -> str:
    return f"Sign in once at {_site()} with this Google account to get your free clips."


def msg_out(prefix="") -> str:
    return f"{prefix}You're out of clips. Get more at {_site('/pricing')}."


# Clips are left on the balance, but all of them are already going to work being made (jobs.reserved_clips).
BOOKED = "Your clips left are already going to videos and clips being made. Wait for them to finish, or get more clips on the Pricing page."


def profile(uid=None, fresh=False) -> dict:
    """{plan, clips_total, clips_used, left, watermark, unlimited}"""
    if not enabled():
        return {"plan": "local", "left": 9999, "watermark": False, "unlimited": True}
    u = _user(uid)
    if not u or u.is_admin:
        return {"plan": "admin" if u and u.is_admin else "local", "left": 9999, "watermark": False, "unlimited": True}
    if not u.google_sub and u.password_hash:
        # A password account never proved it owns its email (the website signs in with Google only), so it gets
        # nobody's clips: a profile is only ever matched for an address Google or the website confirmed.
        return dict(FREE, missing=True, left=0, watermark=True, unlimited=False)
    hit = _cache.get(u.email)
    if fresh or not hit or time.time() - hit[0] > 20:
        rows = _req("GET", "profiles?select=plan,clips_total,clips_used&email=eq." + urllib.parse.quote(u.email.lower()))
        hit = _cache[u.email] = (time.time(), rows[0] if rows else dict(FREE, missing=True))
    p = dict(hit[1])
    # no profile yet: nothing to spend (new videos are refused until they sign in on the website once)
    p["left"] = 0 if p.get("missing") else max(0, int(p.get("clips_total") or 0) - int(p.get("clips_used") or 0))
    p["watermark"] = p.get("plan", "free") == "free"
    p["unlimited"] = False
    return p


def on_clip(job, clip):
    """A live recording's clip is ready: one clip off the balance, there and then (a recording has no end to wait
    for). When that was the last clip, the recording is stopped, so nothing more is made that can't be paid for."""
    if job.get("kind") != "live" or not enabled():
        return
    try:
        if not clip.get("charged"):      # a copy, or a clip moved to another moment, was charged as it was made
            job["charged"] = int(job.get("charged") or 0) + int(spend(job["user"], 1) or 0)   # (jobs.render_one): never twice
            clip["charged"] = True
        p = profile(job["user"], fresh=True)
        if not p.get("unlimited") and p["left"] <= 0:
            from . import live
            # this recording, and any other one of this person's: none of them can make a clip now
            mine = [live.SESSIONS.get(job["id"])] + [x for x in list(live.SESSIONS.values())
                                                     if x.job.get("id") != job["id"] and x.job.get("user") == job["user"]]
            for s in mine:
                if s:
                    with s.lock:
                        s.manual.clear()       # Clip-now requests not made yet: nothing is left to pay for them
                if s and not s.ended and not s.user_stopped:
                    s.stop(msg_out("Stopped: "))
    except Exception:  # noqa: BLE001 - never lose a clip over a billing hiccup
        import traceback
        traceback.print_exc()


def spend(uid: str, n: int) -> int:
    """Take n clips off the user's balance (once per clip made, live or not), never more than are left: clips_used
    never goes past clips_total (a balance that went past it would quietly eat clips bought later). Returns how many
    came off."""
    if n <= 0:
        return 0
    u = _user(uid)
    if not enabled() or not u or u.is_admin:
        return 0
    with _lock:
        p = profile(uid, fresh=True)
        if p.get("missing"):
            return 0
        n = min(n, p["left"])
        if n <= 0:
            return 0
        _req("PATCH", "profiles?email=eq." + urllib.parse.quote(u.email.lower()),
             {"clips_used": int(p.get("clips_used") or 0) + n})
        _cache.pop(u.email, None)
    return n
