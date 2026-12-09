"""YouTube links keep working without cookies: YouTube is asked through Webshare proxy addresses when it refuses
this server. Also: refreshed YouTube cookies are kept, a refused video is asked again patiently, and the Supabase
project is kept awake."""
import os, sys, tempfile, time
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-proxies-")
os.environ.update(DATABASE_URL="", PEAKCUT_WEBSHARE_KEY="test-key", SUPABASE_URL="", SUPABASE_SECRET_KEY="")
sys.path.insert(0, ".")
from studio import config, credits, jobs, media, proxies   # noqa: E402
fails = []


def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}")); ok or fails.append(n)


YT = "https://www.youtube.com/watch?v=abc"
BOT = RuntimeError("ERROR: [youtube] abc: Sign in to confirm you're not a bot")

# ---- the Webshare list
asked = []


class Resp:
    def __init__(self, code, j): self.status_code, self._j = code, j
    def json(self): return self._j
    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeClient:
    mode_answers = {}

    def __init__(self, **k): self.headers = k.get("headers")
    def __enter__(self): return self
    def __exit__(self, *a): return False

    def get(self, url, params=None):
        asked.append((params["mode"], params["page"], self.headers.get("Authorization")))
        return FakeClient.mode_answers[params["mode"]](params["page"])


def direct(page):
    rows = [{"username": "u", "password": "p@ss", "proxy_address": f"1.2.3.{page * 10 + i}", "port": 8000, "valid": True} for i in range(3)]
    rows.append({"username": "u", "password": "p", "proxy_address": "9.9.9.9", "port": 1, "valid": False})
    return Resp(200, {"results": rows, "next": "more" if page == 1 else None})


proxies.httpx.Client = FakeClient
FakeClient.mode_answers = {"direct": direct}
got = proxies._webshare()
check("the Webshare list is fetched with the key, every page", [a[:2] for a in asked], [("direct", 1), ("direct", 2)])
check("...sent as the API wants it", asked[0][2], "Token test-key")
check("each valid address becomes a proxy with its login (password made safe for a link)", (len(got), got[0]), (6, "http://u:p%40ss@1.2.3.10:8000"))
asked.clear()
proxies._webshare()
check("the list is kept, not fetched again on every video", asked, [])

proxies._state.update(at=0.0, list=[])
FakeClient.mode_answers = {"direct": lambda page: Resp(400, {"detail": "residential plans use backbone"}),
                           "backbone": lambda page: Resp(200, {"results": [{"username": "u-1", "password": "p", "proxy_address": None, "port": 80}], "next": None})}
check("a residential plan (backbone mode): reached through p.webshare.io", proxies._webshare(), ["http://u-1:p@p.webshare.io:80"])


def down(page):
    raise RuntimeError("Webshare is down")


proxies._state.update(at=0.0)
FakeClient.mode_answers = {"direct": down}
check("Webshare unreachable: the last list is kept", proxies._webshare(), ["http://u-1:p@p.webshare.io:80"])
check("...and admins can see why", "Webshare is down" in proxies.status()["error"])

# ---- the routes
pool = [f"http://u:p@5.5.5.{i}:80" for i in range(10)]
proxies._state.update(at=time.time(), list=list(pool), error="")
config.YT_PROXIES = []
media.reset_youtube_refusals()
names = [n for n, _ in media._routes()]
check("this machine first, then a few Webshare addresses (PEAKCUT_YT_PROXY_TRIES)", (names[:2], sum(n.startswith("ws:") for n in names)), (["direct", "apps"], config.YT_PROXY_TRIES))
check("addresses are named without their password", all("p@" not in n and ":p" not in n.split("@")[0] for n in names))

seen = []


def youtube(x):          # refuses this machine; answers through 5.5.5.7 only
    seen.append(x.get("proxy"))
    if x.get("proxy") == "http://u:p@5.5.5.7:80":
        return "ok"
    if x.get("proxy") == "http://u:p@5.5.5.3:80":
        raise RuntimeError("Unable to connect to proxy")
    raise BOT


proxies.pick = (lambda real: (lambda n=0: ["http://u:p@5.5.5.3:80", "http://u:p@5.5.5.2:80", "http://u:p@5.5.5.7:80", "http://u:p@5.5.5.1:80"]))(proxies.pick)
check("refused here: asked through the proxies until one gets the video", media._yt(YT, youtube), "ok")
check("...in order, stopping at the one that worked", seen, [None, None, "http://u:p@5.5.5.3:80", "http://u:p@5.5.5.2:80", "http://u:p@5.5.5.7:80"])
check("an address that could not be reached is rested", proxies._benched.get("http://u:p@5.5.5.3:80", 0) > time.time())
check("the one that worked is remembered", proxies._good[-1], "http://u:p@5.5.5.7:80")

import importlib  # noqa: E402
importlib.reload(proxies)
media.proxies = proxies
proxies.httpx.Client = FakeClient
proxies._state.update(at=time.time(), list=list(pool), error="")
proxies.worked(pool[4])
proxies.unreachable(pool[5])
picked = proxies.pick(10)
check("the address that worked lately is tried first", picked[0], pool[4])
check("a rested address is left out", pool[5] not in picked)
media.reset_youtube_refusals()
media._ROUTE_LAST = "ws:5.5.5.4:80"
check("once a proxy got through, proxies are asked before this machine (no waiting to be refused)", media._routes()[0][0].startswith("ws:"))
media.reset_youtube_refusals()

# ---- refreshed cookies are kept
config.YT_COOKIES.parent.mkdir(parents=True, exist_ok=True)
config.YT_COOKIES.write_bytes(b"# Netscape\n.youtube.com\tTRUE\t/\tTRUE\t0\tA\told\n")


class CookieYDL:
    def __init__(self, path): self.path = path

    def run(self, new):
        with open(self.path, "wb") as f:
            f.write(new)


with media.youtube_cookies(YT) as c:
    CookieYDL(c["cookiefile"]).run(b"# Netscape\n.youtube.com\tTRUE\t/\tTRUE\t0\tA\tnew\n")
check("cookies YouTube swapped while in use are saved for next time", b"\tnew" in config.YT_COOKIES.read_bytes())
with media.youtube_cookies(YT) as c:
    config.YT_COOKIES.write_bytes(b"# Netscape\n.youtube.com\tTRUE\t/\tTRUE\t0\tA\tadmin\n")    # an admin replaced them meanwhile
    CookieYDL(c["cookiefile"]).run(b"# Netscape\n.youtube.com\tTRUE\t/\tTRUE\t0\tA\tstale\n")
check("...but never over cookies an admin saved meanwhile", b"\tadmin" in config.YT_COOKIES.read_bytes())
with media.youtube_cookies(YT) as c:
    CookieYDL(c["cookiefile"]).run(b"")
check("...and an emptied file is not saved", b"\tadmin" in config.YT_COOKIES.read_bytes())

# ---- a refused video is asked again, patiently, with the wait on its card
jobs.YT_WAITS_REAL = jobs.YT_WAITS
jobs.YT_WAITS = (0.2, 0.2)
saved = jobs.save
jobs.save = lambda job: None
job = {"id": "j1", "source": {"type": "url", "url": YT}, "clips": []}
tries, stages, forgot = [], [], []
real_forget = media.forget_video
media.forget_video = lambda url: forgot.append(url)


def flaky():
    tries.append(1)
    stages.append(job.get("stage"))
    if len(tries) < 3:
        raise media.YouTubeBlocked(media.YT_VIDEO_BLOCKED)
    return "meta"


check("refused twice, then handed over: the video goes on", jobs._patient(job, flaky), "meta")
check("...asked three times, forgetting the refusal before each new try", (len(tries), len(forgot)), (3, 2))
check("...and its card said it was waiting, counting down", any((s or "").startswith("Downloading.") and "1 to 2 hours" in s and "Next part in" in s for s in stages))
tries.clear()


def never():
    tries.append(1)
    raise media.YouTubeBlocked(media.YT_VIDEO_BLOCKED)


try:
    jobs._patient(job, never)
    got = "went on"
except media.YouTubeBlocked:
    got = "given up"
check("refused every time: given up after the last try, with the usual message", (got, len(tries)), ("given up", 3))
job["cancel_asked"] = True
tries.clear()
try:
    jobs._patient(job, never)
    got = "went on"
except jobs.Cancelled:
    got = "cancelled"
check("cancelled while waiting: it stops at once", (got, len(tries)), ("cancelled", 1))
check("the waits add up to about two hours", 6000 <= sum(jobs.YT_WAITS_REAL) <= 8000)
check("a wait over a minute reads in minutes", jobs._left(250.2), "4 min 11 s")
jobs.save, media.forget_video = saved, real_forget

# ---- Supabase kept awake
started = []
real_thread = credits.threading.Thread
credits.threading.Thread = lambda **k: type("T", (), {"start": lambda self: started.append(k.get("name"))})()
credits.keep_awake()
check("no Supabase set: nothing is started", started, [])
credits.URL, credits.KEY = "https://x.supabase.co", "k"
credits.keep_awake()
credits.keep_awake()
check("with Supabase: one background read keeps it awake (started once)", started, ["supabase-keep-awake"])
credits.threading.Thread = real_thread

print()
print("ALL PASSED" if not fails else f"{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
