"""YouTube refuses one video at a time: one refused video never turns every YouTube link away. What YouTube really
said is kept (server log, error log, admins), saved cookies reach every way of asking and make YouTube be asked again
at once, and YouTube clips are made on this server instead of the Modal clip maker. Nothing leaves this machine."""
import contextlib, io, os, sys, tempfile, time, traceback
from pathlib import Path
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-ytrefuse-")
os.environ.update(DATABASE_URL="", PEAKCUT_VERIFY_EMAIL="0", PEAKCUT_ACCOUNTS="1")
sys.path.insert(0, ".")
import sqlalchemy as sa   # noqa: E402
from fastapi.testclient import TestClient   # noqa: E402
from studio import auth, config, ctx, db, jobs, media, remote_render, server   # noqa: E402
db.init()
fails = []


def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}")); ok or fails.append(n)


BOT = "ERROR: [youtube] {}: Sign in to confirm you're not a bot. Use --cookies-from-browser or --cookies"
URL = "https://www.youtube.com/watch?v={}"


def reset():
    config.YT_PROXIES = []
    media.reset_youtube_refusals()


def refuse(vid, text=BOT):
    """Every way refused for one video; returns (the error raised, how often YouTube was asked)."""
    asked = []

    def work(x):
        asked.append(x)
        raise RuntimeError(text.format(vid))
    try:
        media._yt(URL.format(vid), work)
    except media.YouTubeBlocked as e:
        return e, len(asked)
    return None, len(asked)


def answers(vid):
    asked = []
    try:
        return media._yt(URL.format(vid), lambda x: asked.append(x) or "ok"), len(asked)
    except media.YouTubeBlocked as e:
        return str(e), len(asked)


with contextlib.redirect_stderr(io.StringIO()) as log:
    reset()
    e, n = refuse("aaaaaaaaaaa")
check("a refused video is turned away with plain words for that video", str(e), media.YT_VIDEO_BLOCKED)
check("...after asking every way", n, 2)
check("...and YouTube is not paused for everyone", media.youtube_paused(), False)
check("another video is still asked at once, and comes through", answers("bbbbbbbbbbb"), ("ok", 1))
check("the refused video itself is turned away at once, YouTube not asked again", answers("aaaaaaaaaaa")[1], 0)
check("...whatever shape its link has", (media._video_id("https://youtu.be/aaaaaaaaaaa?t=3"),
      media._video_id("https://www.youtube.com/shorts/aaaaaaaaaaa"), media._video_id("https://m.youtube.com/watch?v=aaaaaaaaaaa&t=1")),
      ("aaaaaaaaaaa",) * 3)
check("...and only for a few minutes", media.YT_VIDEO_PAUSE <= 300 and media._VIDEOS_REFUSED["aaaaaaaaaaa"][0] - time.time() <= 300)

# what YouTube really said is kept: on the error (for admins), as its cause (error.log), in the server log
check("the error carries what YouTube said on each way", ("direct:" in e.detail, "apps:" in e.detail, "not a bot" in e.detail), (True, True, True))
check("...and YouTube's own error as its cause", e.__cause__ is not None and "not a bot" in str(e.__cause__))
tb = "".join(traceback.format_exception(e))
check("...so the job's error log shows it", "not a bot" in tb and "direct cause" in tb)
check("the server log has one line per refused way", log.getvalue().count("[youtube] aaaaaaaaaaa: the "), 2)

# many different videos in a row: then, briefly, every YouTube link waits
with contextlib.redirect_stderr(io.StringIO()):
    reset()
    refuse("v1v1v1v1v1v"); refuse("v2v2v2v2v2v")
    check("two refused videos: YouTube still not paused for everyone", media.youtube_paused(), False)
    check("a video that comes through starts the count again", answers("okokokokoko")[0], "ok")
    refuse("v3v3v3v3v3v")
    check("...so a third refusal after it still pauses nobody", media.youtube_paused(), False)
    refuse("v4v4v4v4v4v")
    e, _ = refuse("v5v5v5v5v5v")
check(f"{media.YT_SERVER_REFUSALS} different videos refused in a row: every YouTube link waits", (media.youtube_paused(), str(e)), (True, media.YT_BLOCKED))
check("...briefly", media.YT_PAUSE <= 300)
check("...without asking YouTube meanwhile", answers("zzzzzzzzzzz"), (media.YT_BLOCKED, 0))

# after the pause it takes as many fresh refusals again: one more refused video doesn't pause everyone at once
with contextlib.redirect_stderr(io.StringIO()):
    media._yt_refused_until = 0.0               # the pause is over
    e, _ = refuse("v6v6v6v6v6v")
check("the pause over, one more refused video is turned away on its own", (str(e), media.youtube_paused()), (media.YT_VIDEO_BLOCKED, False))
check("...and other videos are still asked", answers("p1p1p1p1p1p"), ("ok", 1))

# a video YouTube is handing over keeps coming while every other link waits: the rest of a job's clips get made
with contextlib.redirect_stderr(io.StringIO()):
    reset()
    check("(set up: YouTube hands over a video)", answers("jobjobjobjo"), ("ok", 1))
    refuse("o1o1o1o1o1o"); refuse("o2o2o2o2o2o"); refuse("o3o3o3o3o3o")
check("(then other users' videos pause every link)", (media.youtube_paused(), answers("newnewnewne")), (True, (media.YT_BLOCKED, 0)))


class SectionYDL:
    def __init__(self, opts): self.opts = opts
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def download(self, urls):
        asked.append(urls)
        (out / "piece.mp4").write_bytes(bytes(media.EMPTY_PIECE + 1))   # a real stretch, not an empty one


asked, out = [], Path(tempfile.mkdtemp())
real = media._ydl
media._ydl = lambda opts, url="": SectionYDL(opts)
with contextlib.redirect_stderr(io.StringIO()):
    got = media.download_section(URL.format("jobjobjobjo"), out, "piece", 10, 40)
media._ydl = real
check("...the video that was coming through still is: its next clip's stretch is fetched", (len(asked), got.name), (1, "piece.mp4"))
with contextlib.redirect_stderr(io.StringIO()):
    e, n = refuse("jobjobjobjo")
check("...unless YouTube then refuses it too", (str(e), answers("jobjobjobjo")[1]), (media.YT_VIDEO_BLOCKED, 0))

with contextlib.redirect_stderr(io.StringIO()):
    reset()
    for v in ("d1d1d1d1d1d", "d2d2d2d2d2d", "d3d3d3d3d3d", "d4d4d4d4d4d"):
        refuse(v, "ERROR: unable to download video data: HTTP Error 403: Forbidden")
check("one video's data refused (403), even on several videos, never pauses everyone", media.youtube_paused(), False)

# saving or removing cookies forgets every refusal: the next link is asked at once, with them
with contextlib.redirect_stderr(io.StringIO()):
    reset()
    refuse("ccccccccccc"); refuse("c2c2c2c2c2c"); refuse("c3c3c3c3c3c")
check("(set up: YouTube paused for everyone)", media.youtube_paused())
media.reset_youtube_refusals()
check("forgetting the refusals: the same video is asked again straight away", answers("ccccccccccc"), ("ok", 1))

admin, _ = auth._create("admin@example.com", "admin", password_hash="x")
with db.engine.begin() as c:
    c.execute(db.users.update().where(db.users.c.id == admin.id).values(is_admin=True))
user, _ = auth._create("user@example.com", "user", password_hash="x")
BASE = "https://clips.example.com"
H = {"Origin": BASE}
cl = TestClient(server.app, base_url=BASE, follow_redirects=False)
cl.cookies.set(auth.COOKIE, auth.start_session(admin.id))
COOKIES = "# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t1999999999\tSID\tabc\n"
for what, body in (("saving", {"text": COOKIES}), ("removing", {"remove": True})):
    with contextlib.redirect_stderr(io.StringIO()):
        reset()
        refuse("ccccccccccc"); refuse("c2c2c2c2c2c"); refuse("c3c3c3c3c3c")
    r = cl.put("/api/youtube-cookies", json=body, headers=H)
    check(f"{what} YouTube cookies: accepted", r.status_code, 200)
    check(f"...and the very next YouTube link is asked at once (refused videos too)",
          (media.youtube_paused(), answers("ccccccccccc"), answers("c2c2c2c2c2c")), (False, ("ok", 1), ("ok", 1)))
r = cl.get("/api/youtube-cookies")
check("admins see the last refusal with what YouTube said", (r.json().get("last_refusal") or {}).get("detail") or "", lambda d: "not a bot" in d)
other = TestClient(server.app, base_url=BASE, follow_redirects=False)
other.cookies.set(auth.COOKIE, auth.start_session(user.id))
check("...nobody else does", other.get("/api/youtube-cookies").status_code, 404)

# the saved cookies reach every way of asking, and no way uses only apps that can't carry them
config.YT_COOKIES.write_text(COOKIES, encoding="utf-8")
config.YT_PROXIES = ["http://10.0.0.4:8888"]
import yt_dlp   # noqa: E402
from yt_dlp.extractor.youtube._base import INNERTUBE_CLIENTS   # noqa: E402
with contextlib.redirect_stderr(io.StringIO()):
    seen = []
    for name, extra in media._routes():
        with media._ydl(extra, URL.format("abc")) as y:
            f = y.params.get("cookiefile")
            seen.append(bool(f) and f != str(config.YT_COOKIES) and open(f).read() == COOKIES)
check("every way of asking YouTube sends the saved cookies (a private copy of them)", seen, [True] * len(media._routes()))
check("...and the copy is gone afterwards", os.path.exists(f), False)
with media._ydl({}, "https://www.twitch.tv/videos/1") as y:
    check("Twitch and Kick links never touch the YouTube cookies", y.params.get("cookiefile"), None)
apps = [c for _, x in media._routes() for c in (x.get("extractor_args") or {}).get("youtube", {}).get("player_client", [])]
check("every app YouTube is asked as can carry cookies (so a run with cookies never drops a way)",
      [c for c in apps if not INNERTUBE_CLIENTS[c].get("SUPPORTS_COOKIES")], [])
with media._ydl({}) as y:
    check("YouTube's puzzles are solved with deno, which the Docker image has",
          (y.params.get("js_runtimes"), "denoland/deno" in open("Dockerfile").read()), ({"deno": {}}, True))

# yt-dlp writes its cookie file back whenever it closes: many downloads at once never garble or wipe the saved one
import threading   # noqa: E402
MANY = COOKIES + "".join(f".youtube.com\tTRUE\t/\tTRUE\t1999999999\tC{n}\tvalue{n}\n" for n in range(60))
config.YT_COOKIES.write_text(MANY, encoding="utf-8")
before, errs = config.YT_COOKIES.read_bytes(), []


def open_close():
    try:
        for _ in range(5):
            with media._ydl({}, URL.format("abc")) as y:
                y.cookiejar   # noqa: B018 - loads the cookies, as a download does
    except Exception as e:  # noqa: BLE001
        errs.append(repr(e))


with contextlib.redirect_stderr(io.StringIO()):
    ts = [threading.Thread(target=open_close) for _ in range(10)]
    [t.start() for t in ts]
    [t.join() for t in ts]
check("10 downloads at once: no cookie errors", errs, [])
check("...and the saved cookies are exactly as they were", config.YT_COOKIES.read_bytes() == before)
for what, body in (("replaced", {"text": COOKIES}), ("removed", {"remove": True})):
    config.YT_COOKIES.write_text(MANY, encoding="utf-8")
    with contextlib.redirect_stderr(io.StringIO()), media._ydl({}, URL.format("abc")) as y:
        y.cookiejar   # noqa: B018
        check(f"cookies {what} while a download runs: accepted", cl.put("/api/youtube-cookies", json=body, headers=H).status_code, 200)
    check(f"...and they stay {what} after it finishes",
          config.YT_COOKIES.read_text() if config.YT_COOKIES.exists() else None, COOKIES if body.get("text") else None)
config.YT_COOKIES.unlink(missing_ok=True)
config.YT_PROXIES = []

# yt-dlp's warnings reach the server log, each once
with contextlib.redirect_stderr(io.StringIO()) as log:
    q = media._Quiet()
    for _ in range(3):
        q.warning("[youtube] abc: n challenge solving failed: Some formats may be missing.")
    q.warning("No supported JavaScript runtime could be found.")
    q.debug("chatter")
said = log.getvalue()
check("yt-dlp warnings (n challenge, no JS runtime) reach the server log",
      ("n challenge solving failed" in said, "No supported JavaScript runtime" in said, "chatter" in said), (True, True, False))
check("...each once", said.count("n challenge"), 1)

# a caption file YouTube refuses is only "no transcript to borrow", never a refusal of the video
class CaptionYDL:
    def __init__(self, opts): pass
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def extract_info(self, url, download=False):
        return {"language": "en", "automatic_captions": {"en-orig": [{"ext": "json3", "url": "https://www.youtube.com/api/timedtext?x"}]}}
    def urlopen(self, url):
        raise RuntimeError("HTTP Error 403: Forbidden")


reset()
real = media._ydl
media._ydl = lambda opts, url="": CaptionYDL(opts)
with contextlib.redirect_stderr(io.StringIO()):
    got = media.youtube_words(URL.format("cap00000000"))
media._ydl = real
check("a refused caption file: no transcript", got, None)
check("...and nothing marked refused", (media.youtube_paused(), media._VIDEOS_REFUSED, media._ROUTE_REFUSED), (False, {}, {}))

# YouTube clips are made here: Modal's addresses are refused by YouTube and it has no cookies
remote_render.URL, remote_render.TOKEN = "https://example.modal.run", "t"
check("with Modal on, Twitch and Kick clips go to Modal", (remote_render.use_for("https://www.twitch.tv/videos/1"),
      remote_render.use_for("https://kick.com/x/videos/y")), (True, True))
check("...YouTube clips are made on this server", (remote_render.use_for(URL.format("abc")), remote_render.use_for("https://youtu.be/abc")), (False, False))
remote_render.YOUTUBE_TOO = True
check("...unless PEAKCUT_RENDER_YOUTUBE=1", remote_render.use_for(URL.format("abc")))
remote_render.YOUTUBE_TOO = False
remote_render.URL = ""
check("with Modal off nothing goes there", remote_render.use_for("https://www.twitch.tv/videos/1"), False)

# what YouTube said is shown to admins only
job = {"id": "j", "dir": "/x", "user": "u", "source": {"type": "url", "url": URL.format("abc")}, "status": "error",
       "error": media.YT_VIDEO_BLOCKED, "yt_detail": "direct: not a bot", "clips": [{"id": "c1", "status": "error", "yt_detail": "apps: 403"}]}
plain = jobs.public(job)
tok = ctx._admin.set(True)
seen_admin = jobs.public(job)
ctx._admin.reset(tok)
check("a user sees the friendly text, not what YouTube said", ("yt_detail" in plain, "yt_detail" in plain["clips"][0], plain["error"]), (False, False, media.YT_VIDEO_BLOCKED))
check("an admin also sees what YouTube said", (seen_admin.get("yt_detail"), seen_admin["clips"][0].get("yt_detail")), ("direct: not a bot", "apps: 403"))

print()
print("ALL PASSED" if not fails else f"{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
