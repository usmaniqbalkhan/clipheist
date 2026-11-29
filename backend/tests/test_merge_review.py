"""ClipHeist, what the review of the merged fixes found:
- A cancelled video makes and charges none of the clips still waiting or being made: they end dropped, not as clips
  that "took too long"; one of them can still be made again later, and is charged once then. A video that fails
  stops its clips the same way: none is finished and charged after it said they were not made.
- Videos and live recordings share one count of the clips still owed (jobs.reserved_clips), so together they never
  make more clips than are left, and nothing is counted twice.
- A live clip that failed before it was ever made needs a clip left to be made again, and is charged once.
- A video being made when per-clip charging was deployed (charged the old way, at its end) is charged once for the
  clips it makes, never for a failed one, and never again on a later restart.
- Once the balance itself is used up, every recording of that person stops, whichever work used it.
- Auto-record still sees a streamer go offline while out of clips, so a top-up during their next stream starts it.
- The sign-in hand-off page without CLIPHEIST_SITE sends people to the admins' sign-in page, not a missing /start.
The slow parts (video, audio, speech, the AI, the encoder) and Supabase are replaced by stand-ins."""
import os, sys, tempfile, threading, time
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-review-")
BASE = "https://clips.example.com"
os.environ.update(DATABASE_URL="", PEAKCUT_ACCOUNTS="1", PEAKCUT_VERIFY_EMAIL="0", PEAKCUT_PUBLIC_URL=BASE,
                  PEAKCUT_KEEP_SOURCE="0", PEAKCUT_TIDY="0", PEAKCUT_RENDER_URL="", PEAKCUT_AI_KEY="", PEAKCUT_AI_KEY_FILE="",
                  PEAKCUT_AI_MODELS="", SUPABASE_URL="", SUPABASE_SECRET_KEY="", DEEPSEEK_API_KEY="",
                  PEAKCUT_ASR_URL="", PEAKCUT_ASR_TOKEN="", CLIPHEIST_SITE="")
sys.path.insert(0, ".")
from pathlib import Path   # noqa: E402
import numpy as np   # noqa: E402
from fastapi.testclient import TestClient   # noqa: E402
from studio import auth, brain, creators, credits, ctx, db, jobs, live, media, profiles, render, server, transcribe   # noqa: E402
db.init()
fails = []
H = {"Origin": BASE}


def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}")); ok or fails.append(n)


def until(fn, secs=30):
    end = time.time() + secs
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.05)
    return False


def person(email):
    u, _ = auth._create(email, email.split("@")[0], password_hash="x")
    cl = TestClient(server.app, base_url=BASE, follow_redirects=False)
    cl.cookies.set(auth.COOKIE, auth.start_session(u.id))
    return u, cl


# ---- stand-ins: nothing slow, nothing on the network
spent = []
PROFILE = {"plan": "local", "left": 9999, "watermark": False, "unlimited": True}
credits.profile = lambda uid=None, fresh=False: dict(PROFILE)
credits.spend = lambda uid, n: spent.append(n) or n
jobs.enqueue = lambda j: None
transcribe.model_ready = lambda: True
media.save_thumb = lambda *a, **k: False
media.extract_audio = lambda *a, **k: None
media.loudness_per_second = lambda a: np.zeros(len(a) // 16000)
brain.english_captions = lambda raw, *a, **k: raw
brain.fix_heard = lambda raw, *a, **k: raw
jobs.slim = lambda *a, **k: 0
live.Session.start = lambda self: live.SESSIONS.__setitem__(self.job["id"], self)


def fake_render(src, out_dir, name, clip, words, w, h, extras=None):
    out_dir.mkdir(parents=True, exist_ok=True)
    for ext in ("mp4", "jpg"):
        (out_dir / f"{name}.{ext}").write_bytes(b"v")
    return {"file": f"{name}.mp4", "cover": f"{name}.jpg", "layout": clip.get("layout", "zoom")}


render.render_clip = fake_render


def fake_ask_ai(prompt, **k):
    """As many 20-second moments as the prompt asks for, one every 30 s of the transcript it was shown."""
    import re
    n = int(re.search(r"Pick up to (\d+) moments", prompt).group(1))
    seen = [float(x) for x in re.findall(r"^\[(\d+(?:\.\d+)?)\]", prompt.split("<transcript>")[-1], re.M)]
    a, b = min(seen), max(seen)
    out, i = [], 0
    while i < n and a + 30 * i + 20 <= b:
        out.append({"start": a + 30 * i, "end": a + 30 * i + 20, "score": 90 - i, "hook": "LOOK", "title": f"Moment {i}",
                    "description": "", "hashtags": [], "highlight_words": [], "category": "other", "reason": ""})
        i += 1
    return out, "test-model", 1


brain.ask_ai = fake_ask_ai


def upload_job(uid, minutes, opts):
    with ctx.as_user(uid):
        job = jobs.create({"type": "file", "path": "", "name": "talk.mp4"}, opts, enqueue=False)
    src = Path(job["dir"]) / "source.mp4"
    src.write_bytes(b"x" * 100)
    job["source"]["path"] = str(src)
    secs = int(minutes * 60)
    media.probe = lambda p: {"duration": float(secs), "width": 1920, "height": 1080}
    media.load_audio = lambda p: np.zeros(secs * 16000, dtype=np.float32)
    transcribe.transcribe = lambda audio, *a, **k: [{"w": f"w{i}", "s": float(i), "e": i + 0.5} for i in range(len(audio) // 16000)]
    return job


# clips being made right now, so a check waits until the work still going on in the background has ended
busy, busy_lock = [0], threading.Lock()
real_render_one = jobs.render_one


def counted_render_one(*a, **k):
    with busy_lock:
        busy[0] += 1
    try:
        return real_render_one(*a, **k)
    finally:
        with busy_lock:
            busy[0] -= 1


jobs.render_one = counted_render_one


def settled(job):
    """The worker is done with the video and no clip of it is being worked on any more."""
    return until(lambda: jobs._q.running == 0 and job["status"] not in ("queued", "running") and busy[0] == 0) and \
        until(lambda: time.sleep(0.3) or busy[0] == 0)


threading.Thread(target=jobs._worker, daemon=True).start()     # the real worker: its own Cancel and failure handling

# ---- C1: Cancel pressed while the first clip is being encoded
me, mine = person("maker@example.com")
target, first, go_on = [], threading.Lock(), threading.Event()


def cancelling_render(src, out_dir, name, clip, words, w, h, extras=None):
    if first.acquire(blocking=False):      # the first clip being encoded: the person presses Cancel
        jobs.cancel(target[0])
        go_on.set()
    else:
        go_on.wait(10)                     # the others were being made at the same time
    return fake_render(src, out_dir, name, clip, words, w, h, extras)


render.render_clip = cancelling_render
job = upload_job(me.id, 4, {"max_clips": 3})
target.append(job)
spent.clear()
jobs._q.put(("job", job["id"], None), user=me.id)
check("the cancelled video is wrapped up", settled(job))
check("a video cancelled while its first clip was encoded says it was cancelled", (job["status"], job["error"]), ("error", jobs.CANCELLED))
check("...it had clips waiting or being made", len(job["clips"]), 3)
check("...none of them is finished after Cancel: all dropped", [c["status"] for c in job["clips"]], ["dropped"] * 3)
check("...none shows as a clip that took too long", [c.get("error") for c in job["clips"]], [None] * 3)
check("...and none is charged", (spent, job.get("charged") or 0, [c.get("charged") for c in job["clips"]]), ([], 0, [None] * 3))

# ---- C1: the video fails while its clips are being made
render.render_clip = fake_render
release, in_render = threading.Event(), threading.Event()


def held_render(src, out_dir, name, clip, words, w, h, extras=None):
    in_render.set()
    release.wait(10)
    return fake_render(src, out_dir, name, clip, words, w, h, extras)


real_wait = jobs._wait_for_clips


def failing_wait(*a, **k):
    in_render.wait(10)
    raise RuntimeError("the disk is full")       # the video fails while a clip is still being encoded


render.render_clip, jobs._wait_for_clips = held_render, failing_wait
broke = upload_job(me.id, 4, {"max_clips": 3})
spent.clear()
jobs._q.put(("job", broke["id"], None), user=me.id)
until(lambda: broke["status"] == "error")
release.set()
check("the failed video is wrapped up", settled(broke))
render.render_clip, jobs._wait_for_clips = fake_render, real_wait
check("a video that fails while its clips are made says it failed", (broke["status"], "disk is full" in (broke.get("error") or "")), ("error", True))
check("...its clips say the video stopped before they were made, even the one being encoded",
      [(c["status"], c.get("error")) for c in broke["clips"]], [("error", jobs.STOPPED_EARLY)] * 3)
check("...and none of them is finished and charged after that", (spent, broke.get("charged") or 0), ([], 0))

# ---- C1: a long YouTube video fails while its clips wait between two tries at their stretch
tries, between = {}, threading.Event()


def refused_once(url, out_dir, stem, start, end, quality, exact=False):
    cid = stem.split(".")[0]
    tries[cid] = tries.get(cid, 0) + 1
    if tries[cid] == 1:
        raise media.YouTubeBlocked("Sign in to confirm you're not a bot")    # refused now, fine on the next try
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / f"{stem}.mp4"
    p.write_bytes(b"v")
    return p


def failing_between(job, futures, *a, **k):
    until(lambda: len(job["clips"]) == 3 and all(c["status"] == "error" for c in job["clips"]), 10)
    between.set()
    raise RuntimeError("the disk is full")       # the video fails while its clips sleep before their next try


saved_media = {k: getattr(media, k) for k in ("info", "download_audio", "download_section", "forget_video", "youtube_words", "find_offset")}
saved_long, saved_tries = jobs.LONG_VIDEO, jobs.PIECE_TRIES
media.info = lambda url: {"kind": "video", "duration": 240.0, "is_live": False, "title": "Long talk", "uploader": "someone"}
media.download_audio = lambda url, d, *a, **k: Path(d) / "audio.m4a"
media.download_section, media.forget_video = refused_once, lambda url: None
media.youtube_words = lambda url: None
media.find_offset = lambda full, part, want, **k: want
jobs.LONG_VIDEO, jobs.PIECE_TRIES = 60, (0, 1.5, 1.5)    # only each clip's stretch is fetched, a moment between tries
jobs._wait_for_clips = failing_between
jobs.delete(upload_job(me.id, 4, {})["id"])      # only the video's length for the stand-ins: no card of its own
with ctx.as_user(me.id):
    longv = jobs.create({"type": "url", "url": "https://www.youtube.com/watch?v=LONGVIDEO01"}, {"max_clips": 3}, enqueue=False)
spent.clear()
jobs._q.put(("job", longv["id"], None), user=me.id)
check("the clips are waiting for their next try when the video fails", between.wait(15))
check("the failed long video is wrapped up", settled(longv))
time.sleep(2.5)                                   # past the wait before the next try
check("...and once their wait is over", settled(longv))
jobs._wait_for_clips, jobs.LONG_VIDEO, jobs.PIECE_TRIES = real_wait, saved_long, saved_tries
for k, v in saved_media.items():
    setattr(media, k, v)
check("a long video that fails while its clips wait for a next try says it failed",
      (longv["status"], "disk is full" in (longv.get("error") or "")), ("error", True))
check("...no clip is tried again after that", [tries.get(c["id"]) for c in longv["clips"]], [1] * 3)
check("...each says the video stopped before it was made",
      [(c["status"], c.get("error")) for c in longv["clips"]], [("error", jobs.STOPPED_EARLY)] * 3)
check("...and none is made and charged", (spent, longv.get("charged") or 0, [c.get("charged") for c in longv["clips"]]),
      ([], 0, [None] * 3))

# ---- C1: a clip of the cancelled video made again later: made, and charged once
PROFILE.update(plan="free", left=3, watermark=False, unlimited=False)
c0 = job["clips"][0]
r = mine.post(f"/api/jobs/{job['id']}/clips/{c0['id']}/render", json={"hook": "AGAIN"}, headers=H)
check("a clip of a cancelled video can be made again", r.status_code, 200)
until(lambda: c0["status"] == "done" and busy[0] == 0)
check("...it is made (Cancel never blocks it later)", (c0["status"], c0.get("version"), c0.get("stopped")), ("done", 1, None))
check("...and charged once, as it is made", (spent, c0.get("charged")), ([1], True))

# ---- C4: a video being made when per-clip charging was deployed
PROFILE.update(plan="local", left=9999, unlimited=True)
old = upload_job(me.id, 4, {"max_clips": 3})
with ctx.as_user(me.id):
    jobs._run_job(old)
spent.clear()
for c in old["clips"]:                  # as the code before per-clip charging left it: nothing says how it is paid
    for k in ("bill", "charged", "paid_span"):
        c.pop(k, None)
old.pop("charged", None)
old["clips"][0].update(status="done")
old["clips"][1].update(status="rendering", version=0)
old["clips"][2].update(status="error", error="the encoder stopped", version=0)
old.update(status="running", resume=True)
with ctx.as_user(me.id):
    jobs._run_job(old)
check("an old video picked up after the update is charged for the clip it had made, and the one it makes",
      (sum(spent), old.get("charged"), [c.get("charged") for c in old["clips"]]), (2, 2, [True, True, None]))
check("...never for the clip that failed (it is charged only if it is made at last)",
      (old["clips"][2]["status"], old["clips"][2].get("bill")), ("error", True))
old["clips"][1].update(status="rendering")
old.update(status="running", resume=True)
with ctx.as_user(me.id):
    jobs._run_job(old)
check("...and a later restart charges nothing twice", (sum(spent), old.get("charged")), (2, 2))

# ---- C2 / C5: videos and recordings share one count of the clips still owed
dan, dans = person("dan@example.com")
PROFILE.update(plan="free", left=3, watermark=True, unlimited=False)
r = dans.post("/api/jobs", json={"url": "https://youtu.be/DANVIDEO001", "options": {"max_clips": 3}}, headers=H)
video = jobs._jobs[r.json()["id"]]
check("a video takes every clip left", (r.status_code, video["options"]["max_clips"], jobs.reserved_clips(dan.id)), (200, 3, 3))
with ctx.as_user(dan.id):
    streamer = creators.create({"name": "Dan's streamer", "channels": {"twitch": "https://www.twitch.tv/danstreams"},
                                "channel": "https://www.twitch.tv/danstreams", "auto_watch": False})
    rec = jobs.create({"type": "live", "url": "https://www.twitch.tv/danstreams", "name": "live"}, {}, enqueue=False,
                      creator=streamer["id"], kind="live")
    rec.update(status="live")
    ses = live.Session(rec, creators.get(streamer["id"]))
    live.SESSIONS[rec["id"]] = ses
    check("...so a recording of the same person has no room for a clip", ses.room(), False)
    other = creators.create({"name": "Other", "channels": {"twitch": "https://www.twitch.tv/danother"},
                             "channel": "https://www.twitch.tv/danother", "auto_watch": False})
    from studio import tools
    real_missing, real_full = tools.missing, live._full
    tools.missing, live._full = (lambda: []), (lambda url: False)     # ffmpeg and this machine's load are not the point
    try:
        live.start_session(creators.get(other["id"]))
        why = "started"
    except ValueError as e:
        why = str(e)
    tools.missing, live._full = real_missing, real_full
    check("...a new recording does not start, and says the clips are already going to work being made", why, credits.BOOKED)
    check("...and auto-record waits", live._cant_pay(), "you're out of clips")
video["status"] = "done"
check("once the video is done, the recording has room again", ses.room(), True)
mk = lambda i, **kw: dict({"id": f"clip{i:03d}", "status": "queued", "version": 0, "start": 10.0 * i, "end": 10.0 * i + 5}, **kw)
rec["clips"] = [mk(1), mk(2)]
ses.manual.append({"start": 30.0, "end": 40.0})
check("the recording's clips being made and its Clip-now requests are owed", jobs.reserved_clips(dan.id), 3)
r = dans.post("/api/jobs", json={"url": "https://youtu.be/DANVIDEO002", "options": {"max_clips": 3}}, headers=H)
check("...so a new video is refused while they take every clip left", r.status_code, 402)
check("...and the recording itself has no room for one more", ses.room(), False)
ses.manual.clear()
rec["clips"] = [mk(1, bill=True), mk(2, status="done", version=1, charged=True), mk(3, status="rendering", version=1, charged=True)]
check("a billed live copy is counted once, a clip already made and re-made for free not at all", jobs.reserved_clips(dan.id), 1)
r = dans.post("/api/jobs", json={"url": "https://youtu.be/DANVIDEO003", "options": {"max_clips": 6}}, headers=H)
check("...so a new video gets the two clips not owed", (r.status_code, r.json().get("options", {}).get("max_clips")), (200, 2))
if r.status_code == 200:
    jobs._jobs[r.json()["id"]]["status"] = "done"
rec["clips"] = []
live.SESSIONS.pop(rec["id"], None)

# ---- C3: a live clip that failed before it was ever made
cara, caras = person("cara@example.com")
PROFILE.update(plan="local", left=9999, unlimited=True)
done = upload_job(cara.id, 4, {"max_clips": 1})
with ctx.as_user(cara.id):
    jobs._run_job(done)
done["kind"] = "live"                    # a recording's clip: no bill of its own, charged by credits.on_clip
failed = dict(done["clips"][0], id="clip009", status="error", error="the encoder stopped", version=0)
for k in ("bill", "charged", "made_at"):
    failed.pop(k, None)
done["clips"].append(failed)
jobs.save(done)
on_ready, enabled = list(jobs.on_clip_ready), credits.enabled
jobs.on_clip_ready[:] = [credits.on_clip]
credits.enabled = lambda: True
spent.clear()
PROFILE.update(plan="free", left=0, watermark=True, unlimited=False)
r = caras.post(f"/api/jobs/{done['id']}/clips/{failed['id']}/render", json={"hook": "again"}, headers=H)
check("no clips left: a live clip never made can't be made again for free", r.status_code, 402)
PROFILE.update(left=1)
r = caras.post(f"/api/jobs/{done['id']}/clips/{failed['id']}/render", json={"hook": "again"}, headers=H)
check("with a clip left it is made again", r.status_code, 200)
until(lambda: failed["status"] == "done" and busy[0] == 0)
check("...made, and charged once (not again when it is ready)", (failed["status"], spent, failed.get("charged")), ("done", [1], True))
jobs.on_clip_ready[:], credits.enabled = on_ready, enabled

# ---- C6: once the balance itself is used up, every recording of that person stops
eve, _ = person("eve@example.com")
PROFILE.update(plan="free", left=0, watermark=True, unlimited=False)
sessions = []
with ctx.as_user(eve.id):
    for name in ("eve-a", "eve-b", "eve-c"):
        cr = creators.create({"name": name, "channels": {"twitch": f"https://www.twitch.tv/{name}"},
                              "channel": f"https://www.twitch.tv/{name}", "auto_watch": False})
        j = jobs.create({"type": "live", "url": f"https://www.twitch.tv/{name}", "name": name}, {}, enqueue=False,
                        creator=cr["id"], kind="live")
        j.update(status="live")
        s = live.Session(j, creators.get(cr["id"]))
        live.SESSIONS[j["id"]] = s
        sessions.append(s)
a, b, c = sessions
enabled = credits.enabled
credits.enabled = lambda: True
b.manual.append({"start": 1.0, "end": 9.0})
credits.on_clip(a.job, {"id": "clip001"})        # A's clip used the last clip
credits.enabled = enabled
check("the recording whose clip used the last clip stops", (a.user_stopped, "out of clips" in a.job["stage"]), (True, True))
check("...and so does every other recording of that person, its waiting requests dropped",
      (b.user_stopped, "out of clips" in b.job["stage"], b.manual), (True, True, []))
c.user_stopped = False
c.job.update(status="live", stage="Recording")
PROFILE.update(left=1)
c.job["clips"] = [mk(1)]                          # the one clip left is going to a clip still being made
c._add_clip({"start": 50.0, "end": 80.0, "score": 90, "title": "AI pick", "hook": "", "reason": "picked"})
check("a clip refused while the last clip is still being made does not stop the recording (it may still fail)",
      (c.user_stopped, len(c.job["clips"])), (False, 1))
PROFILE.update(left=0)                            # used up elsewhere (a video, reused clips): the next pick stops it
c._add_clip({"start": 90.0, "end": 120.0, "score": 90, "title": "AI pick", "hook": "", "reason": "picked"})
check("a recording whose pick is refused with the balance used up stops", (c.user_stopped, "out of clips" in c.job["stage"]), (True, True))
for s in sessions:
    live.SESSIONS.pop(s.job["id"], None)

# ---- C7: stopped by hand, then out of clips: going offline is still seen, so a top-up starts the next stream
fay, _ = person("fay@example.com")
starts, LIVE = [], {"on": False}
real_start = live.start_session
live.start_session = lambda cr, url=None, watermark=False: starts.append(url)
profiles.live_shared = lambda plat, url: {"live": LIVE["on"]}
with ctx.as_user(fay.id):
    auto = creators.create({"name": "Fay's", "channels": {"twitch": "https://www.twitch.tv/fayslive"},
                            "channel": "https://www.twitch.tv/fayslive", "auto_watch": True})
    cr = creators.get(auto["id"]); cr["skip_stream"] = True; creators._write(cr)   # Stop pressed during a stream
    PROFILE.update(plan="free", left=0, unlimited=False)
    live._watch_one(creators.get(auto["id"]))      # out of clips, and the streamer has gone offline
    check("out of clips, the streamer going offline still ends the skip of the stopped stream",
          (creators.get(auto["id"]).get("skip_stream"), starts), (None, []))
    LIVE["on"] = True
    live._watch_one(creators.get(auto["id"]))
    check("...the next stream is not recorded while out of clips", starts, [])
    PROFILE.update(left=3)                         # clips bought during the next stream
    live._watch_one(creators.get(auto["id"]))
    check("...and once there are clips again it is recorded at once", starts, ["https://www.twitch.tv/fayslive"])
live.start_session = real_start

# ---- C8: the hand-off page without CLIPHEIST_SITE
saved = server.SITE
server.SITE = ""
page = server._page("sso.html").body.decode()
check("without CLIPHEIST_SITE the hand-off page sends people to the admins' sign-in page, not a missing /start",
      ('"/login?direct=1"' in page, '"/start"' in page, "__CLIPHEIST" in page), (True, False, False))
server.SITE = "https://site.example.test"
page = server._page("sso.html").body.decode()
check("...and with it, to the website's start page", ('"https://site.example.test/start"' in page, "__CLIPHEIST" in page), (True, False))
server.SITE = saved

print("ALL PASSED" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
