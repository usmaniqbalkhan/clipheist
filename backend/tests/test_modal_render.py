"""ClipHeist: clips made on Modal (studio/remote_render.py and studio/render_worker.py), and how the main server
treats them.

- The clip maker answers a bad request with 400 (not 500 and a traceback) and shows no API pages.
- A clip waits for Modal at most PEAKCUT_RENDER_WAIT seconds (Modal's "see other" redirects count against it),
  then it is made on the server instead.
- A clip the video stopped waiting for stays stopped: its late work never brings it back after the video is done.
- With Modal on, the gameplay layout still gets its webcam: found once in the first clip's own stretch (that clip is
  made here), then sent to Modal with every other clip. The static-screen skip works for links again too.
- A stretch that comes back empty (an old ffmpeg on a Twitch video) fails at once, clearly.
No network: Modal is a small local web server, and the slow parts of a video are stand-ins."""
import base64, io, json, os, sys, tempfile, threading, time, zipfile
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-modal-")
os.environ.update(DATABASE_URL="", PEAKCUT_VERIFY_EMAIL="0", PEAKCUT_RENDER_TOKEN="tok", PEAKCUT_TIDY="0")
sys.path.insert(0, ".")
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer   # noqa: E402
from pathlib import Path   # noqa: E402
import numpy as np   # noqa: E402
from fastapi.testclient import TestClient   # noqa: E402
from studio import auth, brain, config, ctx, db, facecam, jobs, media, quality, remote_render, render_worker   # noqa: E402
db.init()
fails = []


def touch(p, data=b"x"):
    p.write_bytes(data)
    return p


def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}")); ok or fails.append(n)


# ---------------------------------------------------------------- the clip maker on Modal: bad requests, no API pages
w = TestClient(render_worker.app)
A = {"authorization": "Bearer tok"}
GOOD = {"url": "https://www.twitch.tv/videos/1", "want": 10, "until": 40, "quality": 720, "name": "clip01",
        "clip": {"start": 12, "end": 30, "layout": "gameplay", "facecam": [960, 20, 320, 180]}, "words": [], "extras": {}}
check("no API pages for strangers", [w.get(p).status_code for p in ("/docs", "/redoc", "/openapi.json")], [404, 404, 404])
check("no token: refused", w.post("/cut", json=GOOD).status_code, 401)
check("a body that is not JSON: 400, not a crash", w.post("/cut", content=b"xx", headers=A).status_code, 400)
r = w.post("/cut", json={}, headers=A)
check("an empty request: 400, saying what is missing", (r.status_code, "clip" in r.json()["detail"]), (400, True))
r = w.post("/cut", json={**GOOD, "clip": {"start": 1}}, headers=A)
check("...and a clip without its end", (r.status_code, "clip.end" in r.json()["detail"]), (400, True))
check("times that are not numbers: 400", w.post("/cut", json={**GOOD, "want": "soon"}, headers=A).status_code, 400)
check("a url that is not a web address: 400", w.post("/cut", json={**GOOD, "url": "/etc/passwd"}, headers=A).status_code, 400)
check("a list instead of an object: 400", w.post("/cut", json=[1, 2], headers=A).status_code, 400)

# a good request goes through cut(): the webcam box, found in the server's 1920x1080 copy, is placed on Modal's 1280x720
drawn = {}
media.download_section = lambda url, d, stem, a, b, q=720, exact=False: touch(d / f"{stem}.mp4")
media.probe = lambda p: {"width": 1280, "height": 720, "duration": 30.0}
media.extract_audio = lambda *a, **k: None
media.load_audio = lambda p: np.zeros(16000, dtype=np.int16)


def fake_render(src, out, name, clip, words, sw, sh, extras=None):
    drawn.update(clip=clip)
    out.mkdir(parents=True, exist_ok=True)
    for ext in ("mp4", "jpg", "ass"):
        (out / f"{name}.{ext}").write_bytes(b"x")
    return {"file": f"{name}.mp4", "cover": f"{name}.jpg", "layout": "gameplay"}


render_worker.render.render_clip = fake_render
r = w.post("/cut", json={**GOOD, "size": [1920, 1080]}, headers=A)
check("a good request is made", r.status_code, 200)
check("...with the webcam box scaled to this copy's size", drawn["clip"].get("facecam"), [640, 13, 213, 120])
r = w.post("/cut", json=GOOD, headers=A)
check("...and kept as sent when no size comes with it", drawn["clip"].get("facecam"), [960, 20, 320, 180])

# ---------------------------------------------------------------- the main server waits for Modal, but not for ever
seen = {"posts": [], "gets": 0}
SLOW = {"secs": 0}


def zipped(name):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for ext in ("mp4", "jpg", "ass", "src.mp4"):
            z.writestr(f"{name}.{ext}", b"x")
        z.writestr("meta.json", json.dumps({"offset": 4.0, "src_end": 50.0, "start": 12.0, "end": 30.0, "width": 1280,
                                            "height": 720, "layout": "gameplay"}))
    return buf.getvalue()


class Modal(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        seen["posts"].append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        if SLOW["secs"]:
            time.sleep(SLOW["secs"])
        self.send_response(303)                 # Modal's "still working, ask here"
        self.send_header("Location", "/result?id=1")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        seen["gets"] += 1
        body = zipped("clip01")
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


srv = ThreadingHTTPServer(("127.0.0.1", 0), Modal)
threading.Thread(target=srv.serve_forever, daemon=True).start()
remote_render.URL, remote_render.TOKEN = f"http://127.0.0.1:{srv.server_port}", "tok"
jd = Path(tempfile.mkdtemp(prefix="pc-modal-job-"))
job = {"dir": str(jd), "duration": 600, "width": 1920, "height": 1080, "facecam_size": [1920, 1080],
       "options": {"quality": 720}, "source": {"type": "url", "url": "https://www.twitch.tv/videos/1"}}
clip = {"id": "clip01", "start": 12.0, "end": 30.0}
local = {"hook": "Hi", "layout": "gameplay", "facecam": [960, 20, 320, 180], "start": 12.0, "end": 30.0}
m = remote_render.cut(job, clip, [], None, local)
check("Modal's 'see other' answer is followed to the clip", (seen["gets"], m["layout"], (jd / "clips" / "clip01.mp4").is_file()),
      (1, "gameplay", True))
check("the webcam box goes to Modal, with the size it was found at",
      (seen["posts"][-1]["clip"].get("facecam"), seen["posts"][-1].get("size")), ([960, 20, 320, 180], [1920, 1080]))
SLOW["secs"], remote_render.WAIT = 4, 1.0
t0 = time.time()
try:
    remote_render.cut(job, clip, [], None, local)
    err = ""
except RuntimeError as e:
    err = str(e)
check("a clip that Modal is slow with is given up on after PEAKCUT_RENDER_WAIT", ("took longer than" in err, time.time() - t0 < 3.5), (True, True))
SLOW["secs"], remote_render.WAIT = 0, 180.0
check("the wait is 3 minutes by default, well below Modal's own limit of 5", remote_render.WAIT, 180.0)

# ---------------------------------------------------------------- a clip given up on stays given up
jobs.save = lambda j: None
fetched = []
real_fetch_once, real_cut = jobs._fetch_piece_once, remote_render.cut
jobs._fetch_piece_once = lambda job_, clip_, audio: fetched.append(clip_["id"])


def stuck_on_modal(job_, clip_, *a, **k):
    # while this clip waited for Modal, the video gave up on it (_wait_for_clips) and finished
    clip_.update(status="error", error=jobs.LATE, stopped=True)
    raise RuntimeError("Modal clip maker took longer than 180 s")


jobs.remote_render.cut = stuck_on_modal
vj = {"id": "job-1", "dir": str(jd), "creator": None, "user": "u_test01", "campaign": "", "duration": 600, "width": 1280,
      "height": 720, "options": {"quality": 720, "captions": False}, "source": {"type": "url", "url": "https://www.twitch.tv/videos/1"}}
c1 = {"id": "clip02", "start": 100.0, "end": 120.0, "hook": "", "captions": False, "status": "queued", "remote": True,
      "score": 50, "title": "t", "description": "", "hashtags": []}
vj["clips"] = [c1]
jobs.render_one(vj, c1, [], np.zeros(0, dtype=np.int16))
check("Modal failing after the video gave up: the clip is not fetched and made again here", fetched, [])
check("...and it stays failed, with what to do (never 'rendering' after the video says Done)", (c1["status"], c1["error"]), ("error", jobs.LATE))
jobs.render_one(vj, c1, [], np.zeros(0, dtype=np.int16))
check("its work starting later does nothing either", c1["status"], "error")
c3 = {"id": "clip03", "status": "error", "error": jobs.LATE, "stopped": True, "start": 1.0, "end": 9.0}
jobs._fetch_piece(vj, c3, np.zeros(0, dtype=np.int16))
check("a stretch download for a stopped clip does not bring it back", (c3["status"], fetched), ("error", []))


def stopped_during_try(job_, clip_, audio):
    fetched.append(clip_["id"])
    clip_.update(status="error", error=jobs.LATE, stopped=True)       # the video gave up meanwhile
    clip_.update(status="error", error="Could not fetch this part of the video: timed out")


jobs._fetch_piece_once = stopped_during_try
c4 = {"id": "clip04", "status": "queued", "start": 1.0, "end": 9.0}
jobs._fetch_piece(vj, c4, np.zeros(0, dtype=np.int16))
check("a clip given up on during a stretch download is not tried again, and keeps the re-make message",
      (fetched, c4["status"], c4["error"]), (["clip04"], "error", jobs.LATE))
jobs._fetch_piece_once, jobs.remote_render.cut = real_fetch_once, real_cut

# ---------------------------------------------------------------- with Modal on: the gameplay webcam and the ad-break skip
u, _ = auth._create("m@example.com", "m", password_hash="x")
WORDS = [{"w": f"word{i}", "s": float(i), "e": float(i) + 0.8} for i in range(290)]
MOMENTS = [(20.0, 45.0), (100.0, 130.0), (200.0, 230.0)]
media.info = lambda url: {"kind": "video", "duration": 300.0, "title": "Stream", "uploader": "S", "is_live": False}
media.save_thumb = lambda *a, **k: False
media.download_audio = lambda url, d, *a, **k: touch(Path(d) / "audio_src.m4a")
media.load_audio = lambda p: np.zeros(300 * 16000, dtype=np.int16)
media.loudness_per_second = lambda a: np.zeros(300)
media.probe = lambda p: {"duration": 300.0, "width": 1920, "height": 1080}
jobs.slim = lambda *a, **k: 0
brain.find_clips = lambda *a, **k: ([{"start": s, "end": e, "score": 60, "hook": "LOOK", "title": f"at {s}", "description": "",
                                      "hashtags": [], "highlight_words": [], "category": "other", "reason": "x"}
                                     for s, e in MOMENTS], {"model": "test-model", "tokens": 5})
looked = []
facecam.detect = lambda path, ask=None: looked.append(str(path)) or {"x": 1500, "y": 40, "w": 380, "h": 214, "conf": "high"}
facecam._size = lambda path: (1920, 1080)
made = []


def fake_piece(job_, clip_, audio):
    p = Path(job_["dir"]) / "clips" / f"{clip_['id']}.src.mp4"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"piece")
    clip_.update(src=str(p), src_offset=clip_["start"] - 8, src_end=clip_["end"] + 8)


jobs._fetch_piece = jobs._fetch_piece_once = fake_piece
jobs.render_one = lambda job_, clip_, words, audio=None: (made.append((clip_["id"], bool(clip_.get("remote")), clip_.get("facecam"),
                                                                       bool(clip_.get("src")))), clip_.update(status="done"))
jobs.remote_render.enabled = lambda: True


def run(options):
    with ctx.as_user(u.id):
        j = jobs.create({"type": "url", "url": "https://www.twitch.tv/videos/2928044231"}, options, enqueue=False)
        Path(j["dir"], "words.json").write_text(json.dumps(WORDS), encoding="utf-8")
        j["options"]["force"] = True          # the transcript is already written (as for "Clip anyway")
        jobs._run_job(j)
    return j


j = run({"layout": "gameplay", "max_clips": 3})
first = [m_ for m_ in made if m_[3]]
check("the webcam is looked for once, in the first clip's own stretch", (len(looked), looked[0].endswith(".src.mp4") if looked else None), (1, True))
check("...that clip is made here", len(first), 1)
check("...and every clip gets the webcam box", [m_[2] for m_ in made], [[1500, 40, 380, 214]] * 3)
check("...the others still go to Modal, with it", sum(1 for m_ in made if m_[1]), 2)
check("...and the video knows the size the box was found at", j.get("facecam_size"), [1920, 1080])
check("the video is done with all its clips", (j["status"], [c["status"] for c in j["clips"]]), ("done", ["done"] * 3))

# the server cannot fetch the stretch (YouTube refusing it, say): it is tried once for the webcam, not per clip
made.clear(); looked.clear()
tries = []


def refused_piece(job_, clip_, audio):
    tries.append((clip_["id"], time.time()))
    time.sleep(1)
    clip_.update(status="error", error="Could not fetch this part of the video: refused")


jobs._fetch_piece = jobs._fetch_piece_once = refused_piece
t0 = time.time()
j = run({"layout": "gameplay", "max_clips": 3})
check("a stretch the server can't fetch is tried once for the webcam, not once per clip (each waiting its turn)",
      (len(tries), looked), (1, []))
check("...every clip still goes to Modal, without a box", sorted((m_[1], m_[2]) for m_ in made), [(True, None)] * 3)
check("...the others did not wait for more tries", time.time() - t0 < 6)
check("...and the video is done with all its clips", (j["status"], [c["status"] for c in j["clips"]]), ("done", ["done"] * 3))

# the video gives up on the first clip while its stretch is fetched for the webcam (a slow Twitch stretch)
made.clear(); looked.clear()


def given_up_meanwhile(job_, clip_, audio):
    clip_.update(status="error", error=jobs.LATE, stopped=True)     # what _wait_for_clips does
    clip_.update(status="error", error="Could not fetch this part of the video: timed out")


jobs._fetch_piece = jobs._fetch_piece_once = given_up_meanwhile
j = run({"layout": "gameplay", "max_clips": 3})
gone = [c for c in j["clips"] if c.get("stopped")]
check("a clip given up on during the webcam fetch stays failed, with what to do (not 'rendering' in a Done video)",
      (j["status"], [(c["status"], c["error"]) for c in gone]), ("done", [("error", jobs.LATE)]))
check("...it is not made after all", gone[0]["id"] not in [m_[0] for m_ in made])
check("...and the other clips still go to Modal", sorted(m_[1] for m_ in made), [True, True])
check("...no clip is left 'rendering'", [c["status"] for c in j["clips"] if c["status"] not in ("done", "error")], [])
jobs._fetch_piece = jobs._fetch_piece_once = fake_piece

made.clear(); looked.clear()
config.SKIP_STATIC = True
quality.static_ranges = lambda path: [(0.0, 60.0)] if "clip02" in str(path) else []
j = run({"layout": "crop", "max_clips": 3})
check("with the ad-break skip on, links are checked on each clip's own stretch (made here, not on Modal)",
      sorted((m_[0], m_[1]) for m_ in made), [("clip01", False), ("clip03", False)])
check("...and a clip that sits in a static screen is left out", [c["status"] for c in j["clips"]], ["done", "dropped", "done"])

# a shorter link made here and downloaded whole: the skip reads the whole video, before clips are picked
made.clear()
jobs.remote_render.enabled = lambda: False
media.download = lambda url, d, *a, **k: touch(Path(d) / "source.mp4")
quality.static_ranges = lambda path: [(95.0, 140.0)] if str(path).endswith("source.mp4") else []
j = run({"layout": "blur", "quality": 720, "max_clips": 3})
check("a link downloaded whole is read for static screens (it used to be skipped)",
      sorted((c["start"], c["status"]) for c in j["clips"]), [(20.0, "done"), (200.0, "done")])
config.SKIP_STATIC = False

# ---------------------------------------------------------------- an empty stretch fails at once
import importlib   # noqa: E402
real_media = importlib.reload(media)
out = Path(tempfile.mkdtemp(prefix="pc-empty-"))
real_media._yt = lambda url, work: (out / "c1.src.mp4").write_bytes(b"\0" * 261)
try:
    real_media.download_section("https://www.twitch.tv/videos/1", out, "c1.src", 600, 640, 720)
    err = ""
except RuntimeError as e:
    err = str(e)
check("a stretch that comes back empty is an error, not a clip-less file", ("empty stretch" in err, (out / "c1.src.mp4").exists()), (True, False))
real_media._yt = lambda url, work: (out / "c2.src.mp4").write_bytes(b"\0" * 50_000)
check("...a real one is handed back", real_media.download_section("https://x", out, "c2.src", 0, 10).name, "c2.src.mp4")

srv.shutdown()
print("ALL PASSED" if not fails else f"{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
