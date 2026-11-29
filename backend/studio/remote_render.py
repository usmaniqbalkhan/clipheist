"""Send one clip to the Modal clip maker (studio/render_worker.py) instead of downloading and rendering it here.

    PEAKCUT_RENDER_URL     the https://...modal.run address of deploy/modal_render.py
    PEAKCUT_RENDER_TOKEN   shared secret (defaults to PEAKCUT_ASR_TOKEN)
Without them, or when Modal fails, clips are made on this server as before."""
import base64
import io
import json
import os
import zipfile
from pathlib import Path

import httpx
import numpy as np

URL = os.environ.get("PEAKCUT_RENDER_URL", "").rstrip("/")
TOKEN = os.environ.get("PEAKCUT_RENDER_TOKEN") or os.environ.get("PEAKCUT_ASR_TOKEN", "")
PAD = 8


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


# What a clip carries to the clip maker: its cut, its text and its look. Things that live in files on this machine
# (a campaign's logo, the streamer's cam found in the whole video) are not sent: those clips are made here.
CLIP_FIELDS = ("hook", "style", "layout", "look", "template", "captions", "highlight_words", "watermark", "watermark_text",
               "script", "cap_lang", "title", "description")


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
    r = httpx.post(URL + "/cut", json=body, headers={"Authorization": f"Bearer {TOKEN}"},
                   timeout=httpx.Timeout(600, connect=20), follow_redirects=True)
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
