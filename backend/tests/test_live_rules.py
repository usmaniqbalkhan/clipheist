"""ClipHeist live rules: a past-broadcast link (twitch.tv/videos/...) or a link with a part chosen is never made into a
recording, even while the stream runs, and makes no second streamer; live clips are only made while the balance can
pay for them, and the balance never goes below zero; auto-record waits quietly while there are no clips left; jump
checks never push the scheduled AI check back. Runs against the code directly, with its own empty data folder; the
network, the recorder, the AI and Supabase are replaced, so nothing outside it is touched."""
import os
import sys
import tempfile

os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-liverules-")
os.environ.update(DATABASE_URL="", PEAKCUT_ACCOUNTS="0", PEAKCUT_AI_KEY="", PEAKCUT_AI_KEY_FILE="", PEAKCUT_AI_MODELS="",
                  PEAKCUT_PUBLIC_URL="http://127.0.0.1:8765", SUPABASE_URL="", SUPABASE_SECRET_KEY="", DEEPSEEK_API_KEY="",
                  PEAKCUT_ASR_URL="http://speech.invalid", PEAKCUT_ASR_TOKEN="x", PEAKCUT_RENDER_URL="")
sys.path.insert(0, ".")
from fastapi.testclient import TestClient  # noqa: E402

from studio import brain, creators, credits, ctx, db, jobs, live, media, profiles, server  # noqa: E402

db.init()
fails = []
BASE = "http://127.0.0.1:8765"
ORIGIN = {"Origin": BASE}
c = TestClient(server.app, base_url=BASE, follow_redirects=False)


def check(name, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"   got {got!r}"))
    ok or fails.append(name)


started = []
live.Session.start = lambda self: (live.SESSIONS.__setitem__(self.job["id"], self), started.append(self.job["id"]))
VOD = "https://www.twitch.tv/videos/2943629587"
CHAN = "https://www.twitch.tv/summit1g"
LINKS = {
    # yt-dlp says a past-broadcast link of a stream still on air is live, and has a length (so far)
    VOD: {"title": "summit1g day", "uploader": "summit1g", "duration": 55853.0, "is_live": True, "thumbnail": "",
          "kind": "video", "channel_url": ""},
    CHAN: {"title": "summit1g day", "uploader": "summit1g", "duration": 0.0, "is_live": True, "thumbnail": "",
           "kind": "video", "channel_url": ""},
}
media.info = lambda url: dict(LINKS[url])
media.check_youtube = lambda url: None
media.save_thumb = lambda *a, **k: False
jobs.enqueue = lambda job: None
me = c.get("/api/status").json()["user"]["id"]

# ---- which links are recorded
check("a channel link is recorded", live.records_link(CHAN))
check("a Kick channel link is recorded", live.records_link("https://kick.com/somebody"))
check("a YouTube broadcast on air is recorded", live.records_link("https://www.youtube.com/watch?v=LIVE1234567"))
check("a Twitch past-broadcast link is not", live.records_link(VOD), False)
check("a Kick past-broadcast link is not", live.records_link("https://kick.com/somebody/videos/abc-123"), False)
check("a link with a part chosen is not", live.records_link(CHAN, {"range_start": 3600, "range_end": 3780}), False)
check("...nor a YouTube one", live.records_link("https://www.youtube.com/watch?v=LIVE1234567", {"range_end": 600}), False)

with ctx.as_user(me):
    known = creators.create({"name": "summit1g", "channels": {"twitch": CHAN}, "channel": CHAN, "auto_watch": False})

# ---- a past-broadcast link of a stream on air, pasted with a part chosen: downloaded like a video, no recording
media._PREVIEWS[VOD] = {"title": "summit1g day", "uploader": "summit1g", "duration": 55853.0, "is_live": True, "thumb": ""}
r = c.post("/api/jobs", json={"url": VOD, "options": {"range_start": 3600, "range_end": 3780}}, headers=ORIGIN)
j = r.json()
check("a past-broadcast link with a part chosen is queued as a video", (r.status_code, j.get("kind"), len(started)), (200, "video", 0))


class Fetched(Exception):
    pass


got = {}


def fake_audio(url, d, prog=None, start=None, end=None, **k):
    got.update(url=url, start=start, end=end)
    raise Fetched()


media.download_audio = fake_audio
with ctx.as_user(me):
    job = jobs.get(j["id"])
    try:
        jobs._run_job(job)
        how = "nothing"
    except jobs.HandedOver:
        how = "handed over"
    except Fetched:
        how = "downloaded"
    check("when its turn comes, the chosen part is downloaded, not recorded", (how, got.get("start"), got.get("end")), ("downloaded", 3600, 3780))
    check("...and no second streamer is made", [x["id"] for x in creators.all_creators()], [known["id"]])

# ---- the same link with no part chosen: still not a recording (it is a video with a start)
r = c.post("/api/jobs", json={"url": VOD}, headers=ORIGIN)
check("a past-broadcast link with no part chosen is not recorded either", (r.status_code, r.json().get("kind"), len(started)), (200, "video", 0))
# fetched whole, a broadcast still on air never ends (yt-dlp reads it from the live edge on): the broadcast so far is
# fetched, with an end, and the video itself only clip by clip
whole = []
media.download = lambda *a, **k: whole.append(a) or (_ for _ in ()).throw(Fetched())
LINKS[VOD]["duration"] = 600.0          # short enough that a finished video would be fetched whole in the background
media._PREVIEWS[VOD]["duration"] = 600.0


def run_vod(options):
    got.clear()
    with ctx.as_user(me):
        jb = jobs.get(c.post("/api/jobs", json={"url": VOD, "options": options}, headers=ORIGIN).json()["id"])
        try:
            jobs._run_job(jb)
            return "nothing"
        except jobs.HandedOver:
            return "handed over"
        except Fetched:
            return "downloaded"
        except RuntimeError as e:
            return str(e)
        finally:
            jobs._set(jb, status="error")      # out of the way: only so many videos can be in progress at once


how = run_vod({})
check("...and when its turn comes, the broadcast so far is fetched, with an end", (how, got.get("start"), got.get("end")),
      ("downloaded", 0.0, 600.0))
check("...and the video is never fetched whole", whole, [])
how = run_vod({"range_start": 120})
check("a From with no To still gets an end: where the broadcast is now", (how, got.get("start"), got.get("end")),
      ("downloaded", 120, 600.0))
LINKS[VOD]["duration"] = 0.0
how = run_vod({})
check("a broadcast on air whose length can't be read asks for a part, and fetches nothing",
      ("Choose a part" in how, got), (True, {}))
LINKS[VOD]["duration"] = 55853.0
media._PREVIEWS[VOD]["duration"] = 55853.0
check("...and none of these is recorded", len(started), 0)

# ---- the channel itself with a part chosen: a part of what is still happening can't be fetched; said plainly
media._PREVIEWS[CHAN] = {"title": "summit1g day", "uploader": "summit1g", "duration": 0.0, "is_live": True, "thumb": ""}
r = c.post("/api/jobs", json={"url": CHAN, "options": {"range_start": 60, "range_end": 120}}, headers=ORIGIN)
with ctx.as_user(me):
    job = jobs.get(r.json()["id"])
    try:
        jobs._run_job(job)
        err = ""
    except jobs.HandedOver:
        err = "handed over"
    except RuntimeError as e:
        err = str(e)
check("a live channel with a part chosen is not recorded, and says why", ("on air" in err, len(started)), (True, 0))
with ctx.as_user(me):
    try:
        live.start_from_link(VOD, LINKS[VOD])
        refused = False
    except ValueError:
        refused = True
    check("a past-broadcast link given to the recorder is refused", (refused, len(creators.all_creators())), (True, 1))

# ---- the channel link with nothing chosen: recorded, under the streamer already there
r = c.post("/api/jobs", json={"url": CHAN}, headers=ORIGIN)
rec = r.json()
with ctx.as_user(me):
    check("the channel link is recorded, under the streamer already there",
          (r.status_code, rec.get("kind"), rec.get("creator"), len(creators.all_creators())), (200, "live", known["id"], 1))
ses = live.SESSIONS[rec["id"]]

# ---- live clips and the clip balance
# the videos above were run by hand and stopped by the fakes, so they still say they are being made; the worker
# would have marked them failed. Out of the way, or the clips they could still make are set aside (jobs.reserved_clips)
for x in list(jobs._by_user.get(me, {}).values()):
    if x.get("kind") == "video" and x.get("status") in ("queued", "running"):
        x["status"] = "error"
ROW = {"plan": "free", "clips_total": 3, "clips_used": 2}
patches = []


class U:
    email, is_admin = "fan@example.com", False
    google_sub, password_hash = "g-fan", None        # signed in with Google, as on the website


real_profile = credits.profile
credits.URL, credits.KEY = "https://supabase.invalid", "k"
credits._user = lambda uid=None: U()


def fake_req(method, path, body=None):
    if method == "PATCH":
        patches.append(body["clips_used"])
        ROW.update(body)
        return [dict(ROW)]
    return [dict(ROW)]


credits._req = fake_req
check("the balance is read", (credits.profile(fresh=True)["left"], credits.profile()["unlimited"]), (1, False))
check("spending never goes past what is left", (credits.spend(me, 3), ROW["clips_used"]), (1, 3))
check("...and spends nothing once it is used up", (credits.spend(me, 1), ROW["clips_used"], len(patches)), (0, 3, 1))
ROW["clips_used"] = 2                       # one clip left again
credits._cache.clear()

renders = []
jobs.submit_live = lambda fn: renders.append(fn)
brain.describe = lambda *a, **k: {"score": 0, "category": "other", "hook": "h", "title": "t", "description": "",
                                  "hashtags": [], "highlight_words": []}
ses.samples = live.SR * 120
ses.t_done = 120.0
codes = [c.post(f"/api/live/{rec['id']}/clip", json={"seconds": 30}, headers=ORIGIN).status_code for _ in range(3)]
check("with one clip left, Clip now takes one request and refuses the rest", codes, [200, 402, 402])
ses.ended = True
ses._manual_step()
check("...and that one is made", (len(ses.job["clips"]), len(renders)), (1, 1))
ses._add_clip({"start": 50.0, "end": 80.0, "score": 90, "title": "AI pick", "hook": "", "reason": "picked"})
check("an AI clip found while the last clip is still being made is left out", (len(ses.job["clips"]), len(renders)), (1, 1))
check("...and the card says why", ses.verdicts[-1]["result"], "Not clipped: you're out of clips")
ses.job["user"] = me
ses.job["clips"][0].update(status="done", version=1)
stops = []
ses.ended = False
ses.stop = lambda note="": stops.append(note)
ses.manual.append({"start": 90.0, "end": 100.0})       # a request that slipped in: nothing is left to pay for it
credits.on_clip(ses.job, ses.job["clips"][0])
check("the finished clip takes the last one off the balance", (ROW["clips_used"], ses.job.get("charged")), (3, 1))
check("...the recording stops, and waiting requests are dropped", (len(stops), ses.manual), (1, []))
credits.on_clip(ses.job, dict(ses.job["clips"][0], id="clip999"))
check("a clip that still finishes later is never charged past the balance", (ROW["clips_used"], ses.job.get("charged")), (3, 1))
# a spend() that says nothing back (None) is taken as nothing spent: the clip is still counted and the recording stopped
real_spend = credits.spend
credits.spend = lambda uid, n: None
ses.manual.append({"start": 100.0, "end": 110.0})
n_stops = len(stops)
credits.on_clip(ses.job, dict(ses.job["clips"][0], id="clip998"))
check("...and a spend() that returns nothing still stops the recording and drops requests",
      (len(stops) - n_stops, ses.manual, ses.job.get("charged")), (1, [], 1))
credits.spend = real_spend
# Clip-now requests cleared (out of clips) while the AI is still describing one of them: skipped quietly, no error
ses.ended = True
ses.manual.extend([{"start": 100.0, "end": 110.0}, {"start": 110.0, "end": 120.0}])
had = len(ses.job["clips"])


def describe_then_clear(*a, **k):
    with ses.lock:
        ses.manual.clear()          # what credits.on_clip does when the balance reaches 0
    return {"score": 0, "category": "other", "hook": "h", "title": "t", "description": "", "hashtags": [], "highlight_words": []}


real_describe, brain.describe = brain.describe, describe_then_clear
try:
    ses._manual_step()
    err = ""
except Exception as e:  # noqa: BLE001
    err = repr(e)
brain.describe = real_describe
check("Clip-now requests cleared while one was being described are skipped, with no error",
      (err, len(ses.job["clips"]), ses.manual), ("", had, []))
ses.ended = False

# ---- auto-record while out of clips: says so once, looks nothing up, tries again by itself once there are clips
looked = []
profiles.live_shared = lambda plat, url: (looked.append(url), {"live": False})[1]
with ctx.as_user(me):
    auto = creators.create({"name": "Auto", "channels": {"twitch": "https://www.twitch.tv/autoguy"},
                            "channel": "https://www.twitch.tv/autoguy", "auto_watch": True})
    for _ in range(3):
        live._watch_one(creators.get(auto["id"]))
    logs = [x["msg"] for x in creators.read_log(auto["id"])]
check("auto-record does not look the stream up while out of clips", looked, [])
check("...and says so once, not every round", sum("out of clips" in m for m in logs), 1)
check("...with no failure logged", [m for m in logs if "failed" in m.lower()], [])
ROW["clips_used"] = 0
credits._cache.clear()
with ctx.as_user(me):
    live._watch_one(creators.get(auto["id"]))
check("with clips again, auto-record looks again", looked, ["https://www.twitch.tv/autoguy"])

# ---- jump checks come on top of the scheduled AI check; they never push it back
asked = []
brain.judge_transcript = lambda win, ws, now, *a, **k: (asked.append((ws, now)), ([], 0))[1]
ses.words = [{"w": "word", "s": float(t), "e": float(t) + 0.5} for t in range(0, 400, 2)]
ses.job["clips"] = []
ses.settings["ai_every_min"] = 3
ses.last_check, ses.t_done = 100.0, 250.0
ses._ai_check((180.0, 230.0), "Jump: loudness +80%")
check("a jump check does not move the schedule on", (ses.last_check, asked[-1]), (100.0, (180.0, 230.0)))
ses.t_done = 290.0
ses._ai_check()
check("a scheduled check does, and covers the stretch since the last one", (ses.last_check, asked[-1][0] <= 100.0), (290.0, True))
check("the leftover spike-only setting is gone (jumps are always checked on top of the schedule)",
      ("ai_only_on_spike" in creators.DEFAULTS, "ai_only_on_spike" in creators._fix({**creators.DEFAULTS, "ai_only_on_spike": True})), (False, False))

credits.profile = real_profile
print("ALL PASSED" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
