"""ClipHeist: clips and the clip balance.
- A video of up to 20 minutes (one part) gets as many clips as were asked for, not 5 (or 8) at most.
- "Same link, made once" matches a video made from the app page, compares everything that changes the clips, and
  hands over only the made clips and what the AI wrote: never another person's own text, posts or schedule.
- Every way of making new clips respects the balance: copies, a clip moved to another moment (measured from the
  moment paid for, so it can't be walked along the video for free), Clip anyway, and several videos at once. Each
  clip is charged once, when it is made (a live one too); a failed or dropped clip never is.
- The clip editor's Update and Copy keep the clip's template; an old style or layout picked really applies.
- An upload never says "Opening the link"; a failing tidy step never turns a finished video into an error.
The slow parts (video, audio, speech, the AI, the encoder) are replaced by stand-ins."""
import dis, json, os, sys, tempfile, time
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-credits-")
os.environ.update(DATABASE_URL="", PEAKCUT_VERIFY_EMAIL="0", PEAKCUT_KEEP_SOURCE="0", PEAKCUT_TIDY="1",
                  PEAKCUT_RENDER_URL="", PEAKCUT_AI_KEY="", PEAKCUT_AI_KEY_FILE="")
sys.path.insert(0, ".")
from pathlib import Path   # noqa: E402
import numpy as np   # noqa: E402
from fastapi.testclient import TestClient   # noqa: E402
from studio import auth, brain, credits, ctx, db, jobs, media, render, server, templates, transcribe   # noqa: E402
db.init()
fails = []


def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}")); ok or fails.append(n)


BASE = "https://clips.example.com"
H = {"Origin": BASE}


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
queued = []
jobs.enqueue = lambda j: queued.append(j["id"])
transcribe.model_ready = lambda: True
media.save_thumb = lambda *a, **k: False
media.extract_audio = lambda *a, **k: None
media.loudness_per_second = lambda a: np.zeros(len(a) // 16000)
brain.english_captions = lambda raw, *a, **k: raw
brain.fix_heard = lambda raw, *a, **k: raw
broken = set()                      # clip ids whose encoder "fails"


def fake_render(src, out_dir, name, clip, words, w, h, extras=None):
    if name in broken:
        raise RuntimeError("the encoder stopped")
    out_dir.mkdir(parents=True, exist_ok=True)
    for ext in ("mp4", "jpg"):
        (out_dir / f"{name}.{ext}").write_bytes(b"v")
    return {"file": f"{name}.mp4", "cover": f"{name}.jpg", "layout": clip.get("layout", "zoom")}


render.render_clip = fake_render
jobs.slim = lambda *a, **k: 0       # cutting the source down needs a real video (its failure is checked below)
asked = []


def fake_ask_ai(prompt, **k):
    """An AI that gives as many moments as the prompt asks for ("Pick up to N moments"), while the part of the
    transcript it was shown has room for them (a 20-second moment every 30 s). The real find_clips runs around it,
    so its own limits on what it asks for are tested too."""
    import re
    n = int(re.search(r"Pick up to (\d+) moments", prompt).group(1))
    asked.append(n)
    seen = [float(x) for x in re.findall(r"^\[(\d+(?:\.\d+)?)\]", prompt.split("<transcript>")[-1], re.M)]
    a, b = min(seen), max(seen)
    out, i = [], 0
    while i < n and a + 30 * i + 20 <= b:
        out.append({"start": a + 30 * i, "end": a + 30 * i + 20, "score": 90 - i % 50, "hook": "LOOK", "title": f"Moment {i}",
                    "description": "", "hashtags": [], "highlight_words": [], "category": "other", "reason": ""})
        i += 1
    return out, "test-model", 1


brain.ask_ai = fake_ask_ai
stages = []


def upload_job(uid, minutes, opts):
    with ctx.as_user(uid):
        job = jobs.create({"type": "file", "path": "", "name": "talk.mp4"}, opts, enqueue=False)
    src = Path(job["dir"]) / "source.mp4"
    src.write_bytes(b"x" * 100)
    job["source"]["path"] = str(src)
    secs = int(minutes * 60)
    media.probe = lambda p: stages.append(job["stage"]) or {"duration": float(secs), "width": 1920, "height": 1080}
    media.load_audio = lambda p: np.zeros(secs * 16000, dtype=np.float32)
    transcribe.transcribe = lambda audio, *a, **k: [{"w": f"w{i}", "s": float(i), "e": i + 0.5} for i in range(len(audio) // 16000)]
    return job


me, mine = person("maker@example.com")

# ---- (a) a video of up to 20 minutes gets the clips asked for
for want, minutes, expect in ((10, 10, 10), (20, 10, 20), (10, 18, 10), (20, 18, 20), (6, 10, 6), (20, 30, 20)):
    job = upload_job(me.id, minutes, {"max_clips": want})
    spent.clear()
    with ctx.as_user(me.id):
        jobs._run_job(job)
    made = [c for c in job["clips"] if c["status"] == "done"]
    check(f"a {minutes}-minute video with {want} clips asked for gets {expect}", len(made), expect)
check("an upload never says it is opening a link", any("link" in s for s in stages), False)
check("...it says it is opening the video", stages[0], "Opening your video")
check("each clip is charged once, as it is made", (spent, job["charged"]), ([1] * 20, 20))

# a clip that fails, or one left out, is never charged
broken.add("clip02")
job = upload_job(me.id, 4, {"max_clips": 3})
spent.clear()
with ctx.as_user(me.id):
    jobs._run_job(job)
check("a clip that fails to be made is not charged", (sum(spent), job["charged"], [c["status"] for c in job["clips"]]),
      (2, 2, ["done", "error", "done"]))
broken.clear()
failed = job["clips"][1]
check("...and keeps what it owes, for when it is made at last", failed.get("bill"), True)
with ctx.as_user(me.id):
    jobs.render_one(job, failed, [])
check("made at last, it is charged then, once", (sum(spent), failed.get("charged"), failed.get("bill")), (3, True, None))
with ctx.as_user(me.id):
    jobs.render_one(job, failed, [])
check("making it again (same moment) costs nothing", sum(spent), 3)

# the tidy step failing after the video is done leaves it done (it used to raise UnboundLocalError on 'traceback')
jobs.slim = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("disk trouble"))
job = upload_job(me.id, 2, {"max_clips": 1})
try:
    with ctx.as_user(me.id):
        jobs._run_job(job)
    raised = None
except Exception as e:  # noqa: BLE001
    raised = repr(e)
check("a failing tidy step never turns a finished video into an error", (raised, job["status"]), (None, "done"))
jobs.slim = lambda *a, **k: 0
ops = {i.opname for i in dis.get_instructions(jobs._run_job)}
check("the audio a late clip may still read is never deleted under it", bool(ops & {"DELETE_DEREF", "DELETE_FAST"}), False)

# ---- (b) same link, made once
alice, _ = person("alice@example.com")
bob, bobs = person("bob@example.com")
URL = "https://www.youtube.com/watch?v=SAMELINK001"
PAGE = {"max_clips": 2, "min_len": 15, "max_len": 60, "hook_text": "", "description_text": ""}   # what the app page sends


def finished(uid, url, opts, n=2, **extra):
    with ctx.as_user(uid):
        j = jobs.create({"type": "url", "url": url, "name": url}, opts, enqueue=False)
    d = Path(j["dir"])
    (d / "clips").mkdir()
    (d / "words.json").write_text("[]", encoding="utf-8")
    clips = []
    for i in range(n):
        cid = f"clip{i + 1:02d}"
        for f in (f"{cid}.mp4", f"{cid}.jpg", f"{cid}.src.mp4"):
            (d / "clips" / f).write_bytes(b"v")
        (d / "clips" / f"{cid}.json").write_text(json.dumps({"title": "A's own title"}), encoding="utf-8")
        clips.append({"id": cid, "start": 30.0 * i, "end": 30.0 * i + 20, "score": 80 - i, "status": "done", "version": 1,
                      "file": f"{cid}.mp4", "cover": f"{cid}.jpg", "src": str(d / "clips" / f"{cid}.src.mp4"),
                      "look": j["options"]["look"], "template": j["options"]["template"], "style": "bounce", "layout": "zoom",
                      "title": "A's own title", "hook": "A HOOK EDIT", "description": "alice affiliate link", "hashtags": ["alice"],
                      "ai_text": {"title": "AI title", "hook": "AI HOOK", "description": "AI words", "hashtags": ["ai"]},
                      "posts": {"p1": {"account_name": "Alice Gaming", "url": "https://youtu.be/ALICEPOST", "due_at": 5}},
                      "draft": {"hook": "half typed"}, "made_at": 1.0, "charged": True})
    j.update(status="done", clips=clips, title="The video", duration=600, **extra)
    jobs.save(j)
    return j


a_job = finished(alice.id, URL, PAGE)
with ctx.as_user(bob.id):
    got = jobs.find_ready(URL, PAGE)
    check("a video made from the app page is handed over to the next person (quality follows the style)", bool(got) and got[0] is a_job)
    check("a different template is not the same clips", jobs.find_ready(URL, {**PAGE, "template": "b-full"}), None)
    check("captions turned off are not the same clips", jobs.find_ready(URL, {**PAGE, "captions": False}), None)
    check("another caption language is not the same clips", jobs.find_ready(URL, {**PAGE, "cap_lang": "es"}), None)
    check("another spoken language is not the same clips", jobs.find_ready(URL, {**PAGE, "lang": "ar"}), None)
    check("the person's own big text is never someone else's", jobs.find_ready(URL, {**PAGE, "hook_text": "MINE"}), None)
    check("...nor their own description", jobs.find_ready(URL, {**PAGE, "description_text": "my link"}), None)
    check("another part of the video is not the same clips", jobs.find_ready(URL, {**PAGE, "range_start": 60}), None)
    check("other lengths are not the same clips", jobs.find_ready(URL, {**PAGE, "max_len": 45}), None)
    check("another quality is not the same clips", jobs.find_ready(URL, {**PAGE, "quality": 720}), None)
    check("free-plan clips (watermarked) are not handed to a paid plan", jobs.find_ready(URL, PAGE, watermark=True), None)
    clone = jobs.clone_ready(got, PAGE)
c0 = clone["clips"][0]
check("the copy carries what the AI wrote, never the first owner's own text",
      (c0["title"], c0["hook"], c0["description"], c0["hashtags"]), ("AI title", "AI HOOK", "AI words", ["ai"]))
check("...nor where they posted or scheduled it, or their unsaved edits", [k for k in ("posts", "draft", "charged") if k in c0], [])
check("...and it is the new person's own clip, just made", (c0["made_at"] > time.time() - 60, clone["user"], clone["id"] != a_job["id"]),
      (True, bob.id, True))
side = json.loads((Path(clone["dir"]) / "clips" / "clip01.json").read_text(encoding="utf-8"))
check("the text file next to the copied video is the AI's too", side["title"], "AI title")
check("only the clip's own video files are copied", sorted(p.name for p in (Path(clone["dir"]) / "clips").glob("clip01*")),
      ["clip01.jpg", "clip01.json", "clip01.mp4", "clip01.src.mp4"])

URL2 = "https://youtu.be/REMADECLIP1"
remade = finished(alice.id, URL2, PAGE)
remade["clips"][0]["version"] = 2        # Alice re-made one clip with her own changes: only the other one is reusable
with ctx.as_user(bob.id):
    check("a clip its owner re-made is never handed over", jobs.find_ready(URL2, {**PAGE, "max_clips": 1})[1], [remade["clips"][1]])
old = finished(alice.id, "https://youtu.be/BEFORETMPL1", PAGE)
old["options"].pop("look")
with ctx.as_user(bob.id):
    check("a video made before templates (no look stored) is never matched", jobs.find_ready("https://youtu.be/BEFORETMPL1", PAGE), None)
camp = finished(alice.id, "https://youtu.be/CAMPAIGN01", PAGE, campaign="acme")
with ctx.as_user(bob.id):
    check("a campaign's video (its logo and tags) is never handed over", jobs.find_ready("https://youtu.be/CAMPAIGN01", PAGE), None)

# ...and through the app: charged for the clips handed over
PROFILE.update(plan="free", left=3, watermark=False, unlimited=False)
spent.clear()
r = bobs.post("/api/jobs", json={"url": URL, "options": PAGE}, headers=H)
check("the same link from the app page is ready at once", (r.status_code, r.json().get("reused"), len(r.json().get("clips", []))), (200, True, 2))
check("...and the clips handed over are charged once", spent, [2])
check("...with nothing of the first owner's in what the page sees",
      "ALICE" in json.dumps(r.json()) or "alice" in json.dumps(r.json()), False)

# ---- (c) the balance: copies, other moments, Clip anyway, several videos at once
cara, caras = person("cara@example.com")
done_job = upload_job(cara.id, 4, {"max_clips": 1})
PROFILE.update(plan="local", left=9999, unlimited=True)
with ctx.as_user(cara.id):
    jobs._run_job(done_job)
jid, cid = done_job["id"], done_job["clips"][0]["id"]
clip = done_job["clips"][0]
PROFILE.update(plan="free", left=0, watermark=True, unlimited=False)
r = caras.post(f"/api/jobs/{jid}/clips/{cid}/copy", json={"start": 120, "end": 150}, headers=H)
check("no clips left: a copy is refused", r.status_code, 402)
r = caras.post(f"/api/jobs/{jid}/clips/{cid}/copy", json={"hook": "same moment"}, headers=H)
check("...even of the same moment (it is one more clip)", r.status_code, 402)
r = caras.post(f"/api/jobs/{jid}/clips/{cid}/render", json={"start": 150, "end": 180}, headers=H)
check("no clips left: moving a clip to another moment is refused", r.status_code, 402)
r = caras.post(f"/api/jobs/{jid}/clips/{cid}/render", json={"hook": "NEW TEXT", "start": clip["start"] + 2, "end": clip["end"]}, headers=H)
check("...but editing its text or trimming it is free", (r.status_code, clip.get("bill")), (200, None))
clip["status"] = "done"

PROFILE.update(left=1)
spent.clear()
r = caras.post(f"/api/jobs/{jid}/clips/{cid}/copy", json={"start": 120, "end": 150}, headers=H)
new_id = r.json().get("clip") if r.status_code == 200 else None
check("one clip left: a copy is accepted", r.status_code, 200)
r = caras.post(f"/api/jobs/{jid}/clips/{cid}/copy", json={"start": 160, "end": 190}, headers=H)
check("...and the next one is refused while that one is being made", r.status_code, 402)
copy = next((c for c in done_job["clips"] if c["id"] == new_id), {})
with ctx.as_user(cara.id):
    jobs.render_one(done_job, copy, [])
check("the copy is charged once it is made", (spent, copy.get("charged"), copy.get("bill")), ([1], True, None))
check("...and it keeps its template", (copy.get("template"), copy.get("look")), (clip["template"], clip["look"]))

PROFILE.update(left=1)
spent.clear()
r = caras.post(f"/api/jobs/{jid}/clips/{cid}/render", json={"start": 200, "end": 230}, headers=H)
check("one clip left: moving a clip to another moment is accepted", (r.status_code, clip.get("bill")), (200, True))
with ctx.as_user(cara.id):
    jobs.render_one(done_job, clip, [])
check("...and costs one clip once it is made", spent, [1])

# a clip can't be walked along the video for free, half its length at a time: moves count from the moment paid
# for (200-230 s here), not from its last edit
PROFILE.update(left=0)
spent.clear()
r = caras.post(f"/api/jobs/{jid}/clips/{cid}/render", json={"start": 185, "end": 215}, headers=H)
check("no clips left: moving a clip by half its length is still an edit", (r.status_code, clip.get("bill")), (200, None))
with ctx.as_user(cara.id):
    jobs.render_one(done_job, clip, [])
r = caras.post(f"/api/jobs/{jid}/clips/{cid}/render", json={"start": 170, "end": 200}, headers=H)
check("...but the next half step has left the moment it was paid for, and is refused", r.status_code, 402)
PROFILE.update(left=1)
r = caras.post(f"/api/jobs/{jid}/clips/{cid}/render", json={"start": 170, "end": 200}, headers=H)
with ctx.as_user(cara.id):
    jobs.render_one(done_job, clip, [])
check("...and with a clip left it costs one, and the new moment is the one paid for",
      (r.status_code, spent, jobs.paid_span(clip)), (200, [1], (170.0, 200.0)))

# a live recording's clip is charged once: a copy charged as it is made is not charged again when it is ready
PROFILE.update(left=5)
spent.clear()
on_ready, enabled = list(jobs.on_clip_ready), credits.enabled
jobs.on_clip_ready[:] = [credits.on_clip]
credits.enabled = lambda: True
done_job["kind"] = "live"
clip["status"] = "done"
with ctx.as_user(cara.id):
    never = jobs.copy_clip(jid, cid, {}, bill=True)
    never = next(c for c in done_job["clips"] if c["id"] == never)
    never.update(status="error", version=0)          # a live clip that failed before it was ever made...
    again = jobs.copy_clip(jid, never["id"], {}, bill=True)
    again = next(c for c in done_job["clips"] if c["id"] == again)
    jobs.render_one(done_job, again, [])             # ...copied, and the copy made: its first version
check("a live clip copied and made is charged once, not twice", (spent, again.get("charged")), ([1], True))
never.pop("bill", None)
with ctx.as_user(cara.id):
    jobs.render_one(done_job, never, [])             # made at last with no bill of its own: charged as it is ready
check("...and a live clip not charged yet is still charged when it is ready", spent, [1, 1])
done_job["kind"] = "video"
jobs.on_clip_ready[:], credits.enabled = on_ready, enabled

# Clip anyway: refused at 0, and capped at what is left
empty = upload_job(cara.id, 4, {"max_clips": 6})
Path(empty["dir"], "words.json").write_text("[]", encoding="utf-8")
empty.update(status="done", stage="Done, but nothing clip-worthy was found", clips=[], source_path=empty["source"]["path"])
jobs.save(empty)
PROFILE.update(left=0)
check("no clips left: Clip anyway is refused", caras.post(f"/api/jobs/{empty['id']}/clip-anyway", headers=H).status_code, 402)
check("...and the video stays as it was", (empty["status"], empty["id"] in jobs._jobs), ("done", True))
PROFILE.update(left=2)
r = caras.post(f"/api/jobs/{empty['id']}/clip-anyway", headers=H)
check("Clip anyway makes no more clips than are left", (r.status_code, empty["options"]["max_clips"]), (200, 2))
empty["status"] = "done"

# several videos at once share what is left
dan, dans = person("dan@example.com")
PROFILE.update(left=3)
r1 = dans.post("/api/jobs", json={"url": "https://youtu.be/FIRSTVIDEO1", "options": {"max_clips": 6}}, headers=H)
r2 = dans.post("/api/jobs", json={"url": "https://youtu.be/SECONDVID02", "options": {"max_clips": 6}}, headers=H)
check("the first video gets every clip left", (r1.status_code, r1.json().get("options", {}).get("max_clips")), (200, 3))
check("a second one at the same time is refused: those clips are already promised", r2.status_code, 402)
with ctx.as_user(dan.id):
    left_jobs = [j["id"] for j in jobs.list_jobs()]
check("...and leaves nothing behind", len(left_jobs), 1)
first = jobs._jobs[r1.json()["id"]]
first.update(status="running", clips=[{"id": "clip01", "status": "done", "charged": True, "start": 0, "end": 20}])
PROFILE.update(left=2)            # one of the three was charged when its clip was made
r3 = dans.post("/api/jobs", json={"url": "https://youtu.be/THIRDVID003", "options": {"max_clips": 6}}, headers=H)
check("while it runs, its two clips still to come stay promised to it", r3.status_code, 402)
PROFILE.update(left=4)            # more clips bought meanwhile
r3 = dans.post("/api/jobs", json={"url": "https://youtu.be/THIRDVID003", "options": {"max_clips": 6}}, headers=H)
check("...and a new video gets only what it does not still need", (r3.status_code, r3.json().get("options", {}).get("max_clips")), (200, 2))
jobs._jobs[r3.json()["id"]]["status"] = "done"
PROFILE.update(left=2)
first["status"] = "done"
r4 = dans.post("/api/jobs", json={"url": "https://youtu.be/FOURTHVID04", "options": {"max_clips": 6}}, headers=H)
check("once it is done, the next video gets the clips left", (r4.status_code, r4.json().get("options", {}).get("max_clips")), (200, 2))
PROFILE.update(plan="local", left=9999, unlimited=True)
r5 = dans.post("/api/jobs", json={"url": "https://youtu.be/FIFTHVID005", "options": {"max_clips": 6}}, headers=H)
check("without a balance (admins, local) nothing is set aside", (r5.status_code, r5.json().get("options", {}).get("max_clips")), (200, 6))

# ---- (f) the clip editor keeps the template
with ctx.as_user(cara.id):
    t = templates.get("b-hype")
    jobs.request_render(jid, cid, {"template": "b-hype"})
    clip["status"] = "done"
    hype = dict(clip["look"])
    jobs.request_render(jid, cid, {"hook": "Edited only the hook", "style": clip["style"], "layout": clip["layout"],
                                   "start": clip["start"], "end": clip["end"]})
    check("Update with style and layout as they were keeps the template", (clip["template"], clip["look"]), ("b-hype", hype))
    clip["status"] = "done"
    new_id = jobs.copy_clip(jid, cid, {"hook": "a copy", "style": clip["style"], "layout": clip["layout"]})
    cp = next(c for c in done_job["clips"] if c["id"] == new_id)
    check("Copy from the editor keeps the template too", (cp["template"], cp["look"]), ("b-hype", hype))
    jobs.request_render(jid, cid, {"layout": "blur"})
    check("another layout only: the template's look with that layout",
          (clip["template"], clip["look"]["layout"], clip["layout"], clip["look"]["cap"]), ("b-hype", "blur", "blur", hype["cap"]))
    clip["status"] = "done"
    jobs.request_render(jid, cid, {"style": "clean"})
    check("another caption style: the look of that style, no longer the template's",
          (clip["template"], clip["look"]), ("", templates.legacy("clean", "blur")))

print("ALL PASSED" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
