"""Send one clip to the Modal clip maker (studio/render_worker.py) instead of downloading and rendering it here.

    PEAKCUT_RENDER_URL     the https://...modal.run address of deploy/modal_render.py
    PEAKCUT_RENDER_TOKEN   shared secret (defaults to PEAKCUT_ASR_TOKEN)
    PEAKCUT_RENDER_WAIT    the longest one clip waits for Modal, in seconds (180), before it is made here instead
Without them, or when Modal fails, clips are made on this server as before."""
import base64
import io
import json
import os
import time
import zipfile
from pathlib import Path

import httpx
import numpy as np

URL = os.environ.get("PEAKCUT_RENDER_URL", "").rstrip("/")
TOKEN = os.environ.get("PEAKCUT_RENDER_TOKEN") or os.environ.get("PEAKCUT_ASR_TOKEN", "")
PAD = 8
# A clip normally comes back from Modal in well under a minute. One that takes much longer is stuck (a site that
# sends its video slowly, say) and is better made here than waited for; deploy/modal_render.py stops it soon after.
WAIT = float(os.environ.get("PEAKCUT_RENDER_WAIT") or 180)


def enabled() -> bool:
    return bool(URL and TOKEN)


# YouTube refuses Modal's data-centre addresses, and the clip maker there has none of this server's saved YouTube
# cookies, so YouTube clips are made on this server. PEAKCUT_RENDER_YOUTUBE=1 sends them to Modal too (only worth it
# once Modal has a way past YouTube's check of its own).
YOUTUBE_TOO = os.environ.get("PEAKCUT_RENDER_YOUTUBE", "0") == "1"


def use_for(url: str) -> bool:
    """Are this link's clips made on Modal? Twitch and Kick yes, YouTube no (see YOUTUBE_TOO)."""
    from . import media
    return enabled() and (YOUTUBE_TOO or not media.is_youtube(url or ""))


# What a clip carries to the clip maker: its cut, its text, its look and where the webcam is (in pixels of the video
# here, sent with that video's size). Things that live in files on this machine (a campaign's logo) are not sent:
# those clips are made here.
CLIP_FIELDS = ("hook", "style", "layout", "look", "template", "captions", "highlight_words", "watermark", "watermark_text",
               "script", "cap_lang", "title", "description", "facecam")


def _ask(body: dict, deadline: float) -> httpx.Response:
    """POST the clip to Modal and wait for the answer, but never past `deadline` (time.monotonic()). Modal answers a
    request that runs long with "see other" (303) and an address to ask again: that counts against the same wait."""
    def timeout():
        left = deadline - time.monotonic()
        if left <= 0:
            raise httpx.TimeoutException("out of time")
        return httpx.Timeout(left, connect=min(20.0, left))
    try:
        with httpx.Client(headers={"Authorization": f"Bearer {TOKEN}"}) as c:
            r = c.post(URL + "/cut", json=body, timeout=timeout())
            for _ in range(50):
                if not (r.is_redirect and r.headers.get("location")):
                    break
                there = r.url.join(r.headers["location"])
                r = c.get(there, timeout=timeout()) if r.status_code == 303 else c.post(there, json=body, timeout=timeout())
            return r
    except httpx.TimeoutException:
        raise RuntimeError(f"Modal clip maker took longer than {WAIT:g} s") from None


def cut(job: dict, clip: dict, words: list, audio, local: dict, extras: dict = None) -> dict:
    """Make the clip on Modal. `local` is the clip as it is about to be drawn (render_one), `words` the words shown on
    it with times in the video. Writes <id>.mp4/.jpg/.ass/.src.mp4 into the job's clips folder and returns
    {offset, src_end, start, end, width, height, layout, src}."""
    d = Path(job["dir"]) / "clips"
    d.mkdir(parents=True, exist_ok=True)
    want = max(0.0, clip["start"] - PAD)
    until = min(job["duration"] or clip["end"] + PAD, clip["end"] + PAD)
    hay_at = max(0.0, want - 20)
    hay = b""
    if audio is not None and len(audio):
        hay = np.asarray(audio[int(hay_at * 16000): int((want + 50) * 16000)], dtype=np.int16).tobytes()
    o = job["options"]
    sent = {k: local[k] for k in CLIP_FIELDS if local.get(k) is not None}
    sent.update(start=clip["start"], end=clip["end"])
    body = {"url": job["source"]["url"], "want": want, "until": until, "quality": int(o.get("quality") or 720),
            "name": clip["id"], "hay": base64.b64encode(hay).decode(), "hay_at": hay_at,
            "clip": sent, "extras": {"note": (extras or {}).get("note", "")},
            "words": words}
    if sent.get("facecam"):
        body["size"] = job.get("facecam_size") or [job.get("width"), job.get("height")]
    r = _ask(body, time.monotonic() + WAIT)
    if r.status_code != 200:
        raise RuntimeError(f"Modal clip maker said {r.status_code}: {r.text[-900:]}")
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        meta = json.loads(z.read("meta.json"))
        if local.get("watermark") and "mark" not in meta:
            # a clip maker deployed before the mark's words were sent with each clip draws its own old words
            # (the previous owner's domain): this clip is made here instead, until deploy/modal_render.py is redeployed
            raise RuntimeError("the Modal clip maker is out of date (it draws an old watermark)")
        for n in z.namelist():
            if n != "meta.json":
                (d / n).write_bytes(z.read(n))
    meta["src"] = str(d / f"{clip['id']}.src.mp4")
    return meta
