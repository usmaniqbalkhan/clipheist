"""Getting video in: link download, probing, audio extraction, loudness."""
import contextlib
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from . import config, proxies

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# ---------------------------------------------------------------- when YouTube refuses this server
# YouTube decides per address and per video: from a data-centre server it often refuses an ordinary video ("sign in
# to confirm you're not a bot") while it still hands over a popular one. So YouTube is asked in several ways, in
# order: straight from this machine; from this machine as another YouTube app; then through each address in
# PEAKCUT_YT_PROXIES, if you set any (optional: proxies of your own, comma-separated). A way that was refused for a
# video is skipped for that video for a few minutes. A video that every way refused is turned away at once for those
# minutes, with a clear message, and other videos are still asked. Only when several different videos in a row get
# YouTube's bot check is every YouTube link turned away, and then only briefly; a video YouTube handed over in the
# last half hour is still asked meanwhile (a job's clips keep coming). Saved YouTube cookies (Settings, Connected
# apps) are sent on every way, and saving or removing them forgets every refusal (reset_youtube_refusals).
YT_VIDEO_PAUSE = 180                # one video that every way refused
YT_PAUSE = 180                      # every YouTube link, once YT_SERVER_REFUSALS different videos in a row were refused
YT_SERVER_REFUSALS = 3
YT_STREAK_FOR = 1800                # refusals older than this no longer count towards that row
_yt_refused_until = 0.0
_ROUTE_REFUSED: dict = {}           # (route name, video) -> refused until
_VIDEOS_REFUSED: dict = {}          # video -> (refused until, what YouTube said)
_STREAK: dict = {}                  # video -> when: different videos refused with the bot check since one last worked
_VIDEOS_OK: dict = {}               # video -> when YouTube last handed it over to this server
_ROUTE_LAST = ""                    # the last route that worked: tried first next time
LAST_REFUSAL: dict = {}             # {"at", "video", "detail"}: the last time every way was refused, for admins
# The apps YouTube is asked as on the second way. Each of them can carry saved cookies (android_vr, which can't, and
# which needs a token YouTube rarely gives a server, is left out), so a run with cookies uses every one of them.
APP_CLIENTS = ["web_safari", "mweb", "web_embedded"]


def _routes() -> list:
    apps = {"extractor_args": {"youtube": {"player_client": list(APP_CLIENTS)}}}
    out = [("direct", {}), ("apps", apps)]
    for n, p in enumerate(config.YT_PROXIES):
        out.append((f"via{n}", {"proxy": p}))
        out.append((f"via{n}-apps", {"proxy": p, **apps}))
    # a few addresses from the Webshare list (PEAKCUT_WEBSHARE_KEY), the ones that worked lately first
    out += [(f"ws:{proxies.label(p)}", {"proxy": p}) for p in proxies.pick()]
    if _ROUTE_LAST.startswith("ws:"):
        # YouTube was refusing this server and a Webshare address got through: those are asked first now, instead
        # of waiting for this machine to be refused again on every video
        out.sort(key=lambda r: not r[0].startswith("ws:"))
    elif _ROUTE_LAST:
        out.sort(key=lambda r: r[0] != _ROUTE_LAST)
    return out


def _video_id(url: str) -> str:
    """Which YouTube video a link is (the same video whatever shape its link has), or the link itself."""
    from urllib.parse import parse_qs, urlparse
    u = urlparse((url or "").strip())
    v = (parse_qs(u.query).get("v") or [""])[0]
    parts = [p for p in u.path.split("/") if p]
    if not v and parts and (u.hostname or "").lower().endswith("youtu.be"):
        v = parts[0]
    elif not v and len(parts) >= 2 and parts[0] in ("shorts", "live", "embed", "v"):
        v = parts[1]
    return v or (url or "").strip()


def _tail(s, n=300) -> str:
    return " ".join(str(s).split())[-n:]


def _forget_old(now):
    for d in (_ROUTE_REFUSED, _VIDEOS_REFUSED):
        for k in [k for k, v in list(d.items()) if (v[0] if isinstance(v, tuple) else v) <= now]:
            d.pop(k, None)
    for d in (_STREAK, _VIDEOS_OK):
        for k in [k for k, t in list(d.items()) if t < now - YT_STREAK_FOR]:
            d.pop(k, None)


def _yt(url, work):
    """work(extra yt-dlp options) for a link. For YouTube, every route is tried in turn until one is not refused."""
    global _yt_refused_until, _ROUTE_LAST
    if not is_youtube(url):
        return work({})
    check_youtube(url)
    vid = _video_id(url)
    now = time.time()
    _forget_old(now)
    fails, last, bot = [], None, False
    for name, extra in _routes():
        if _ROUTE_REFUSED.get((name, vid), 0) > now:
            continue
        try:
            try:
                got = work(extra)
            except Exception as e:  # noqa: BLE001 - one refused download is often a hiccup: once more, on fresh links
                if not _DATA_REFUSED.search(str(e)) or _BOT_CHECK.search(str(e)):
                    raise
                time.sleep(3)
                got = work(extra)
        except Exception as e:  # noqa: BLE001
            said = str(e)
            down = bool(extra.get("proxy") and _PROXY_DOWN.search(said))
            if _BOT_CHECK.search(said) or _DATA_REFUSED.search(said) or down:
                _ROUTE_REFUSED[(name, vid)] = time.time() + YT_VIDEO_PAUSE
                if name.startswith("ws:"):
                    (proxies.unreachable if down else proxies.refused)(extra["proxy"])
                bot = bot or bool(_BOT_CHECK.search(said))
                fails.append(f"{name}: {_tail(said)}")
                last = e
                print(f"[youtube] {vid}: the {name} way was refused: {_tail(said)}", file=sys.stderr, flush=True)
                continue
            raise
        _ROUTE_LAST = name
        if name.startswith("ws:"):
            proxies.worked(extra["proxy"])
        _STREAK.clear()                 # YouTube is answering this server: the row of refusals starts again
        _VIDEOS_OK[vid] = time.time()
        return got
    # every way refused this video: it is turned away for a few minutes instead of each try waiting to fail
    detail = " | ".join(fails)[-1200:] or (_VIDEOS_REFUSED.get(vid) or (0, ""))[1]
    _VIDEOS_REFUSED[vid] = (time.time() + YT_VIDEO_PAUSE, detail)
    LAST_REFUSAL.update(at=time.time(), video=vid, detail=detail)
    if bot:
        _STREAK[vid] = time.time()
    if len(_STREAK) >= YT_SERVER_REFUSALS:   # many different videos in a row: YouTube is refusing this server
        _yt_refused_until = time.time() + YT_PAUSE
        print(f"[youtube] {len(_STREAK)} different videos refused in a row: every YouTube link waits {YT_PAUSE} s",
              file=sys.stderr, flush=True)
        _STREAK.clear()                 # after the pause it takes as many fresh refusals again to pause everyone
        raise YouTubeBlocked(YT_BLOCKED, detail) from last
    raise YouTubeBlocked(YT_VIDEO_BLOCKED, detail) from last


_PROXY_DOWN = re.compile(r"Unable to connect to proxy|ProxyError|Tunnel connection failed|Connection refused|"
                         r"407|Proxy Authentication|timed out|Connection reset|RemoteDisconnected", re.I)
YT_BLOCKED = ("YouTube isn't letting ClipHeist download videos right now. Upload the video file instead, or use a "
              "Twitch or Kick link. An admin can fix this by adding YouTube cookies under Settings, Connected apps. "
              "YouTube links will be tried again in a few minutes.")
YT_VIDEO_BLOCKED = ("YouTube isn't letting ClipHeist download this video right now. Upload the video file instead, or "
                    "use a Twitch or Kick link. An admin can fix this by adding YouTube cookies under Settings, "
                    "Connected apps. This video will be tried again in a few minutes.")
_BOT_CHECK = re.compile(r"not a bot|confirm you.?re not|sign in to confirm(?! your age)", re.I)
# YouTube can also hand over the page and then refuse the video itself ("unable to download video data:
# HTTP Error 403: Forbidden"): that is a refusal too, so the next way is tried
_DATA_REFUSED = re.compile(r"HTTP Error 403|403: Forbidden|ffmpeg exited with code 8", re.I)   # a stretch of a video comes through ffmpeg, which reports the same refusal this way


class YouTubeBlocked(RuntimeError):
    """str() is the message for users. .detail is what YouTube really said on each way, for the server log and admins."""
    def __init__(self, msg=YT_BLOCKED, detail=""):
        super().__init__(msg)
        self.detail = detail


def is_youtube(url: str) -> bool:
    from urllib.parse import urlparse
    host = (urlparse((url or "").strip()).hostname or "").lower()
    return host in ("youtube.com", "youtu.be") or host.endswith((".youtube.com", ".youtu.be"))


def youtube_paused() -> bool:
    """Is YouTube refusing this server broadly right now (many different videos in a row)?"""
    return time.time() < _yt_refused_until


def check_youtube(url: str):
    """Raise YouTubeBlocked straight away if YouTube is refusing this server, or this video, right now. A video
    YouTube handed over in the last half hour is still asked while every other link waits: the clips of a job that
    is being made from it keep coming."""
    if not is_youtube(url):
        return
    vid = _video_id(url)
    if youtube_paused() and _VIDEOS_OK.get(vid, 0) < time.time() - YT_STREAK_FOR:
        raise YouTubeBlocked(YT_BLOCKED, LAST_REFUSAL.get("detail", ""))
    until, detail = _VIDEOS_REFUSED.get(vid) or (0, "")
    if until > time.time():
        raise YouTubeBlocked(YT_VIDEO_BLOCKED, detail)


def reset_youtube_refusals():
    """Forget every refusal, so the next YouTube link is asked again every way at once (new cookies, for example)."""
    global _yt_refused_until, _ROUTE_LAST
    _yt_refused_until = 0.0
    _ROUTE_REFUSED.clear()
    _VIDEOS_REFUSED.clear()
    _STREAK.clear()
    _ROUTE_LAST = ""


def forget_video(url: str):
    """Forget one video's refusals, so the next try at it asks every way again."""
    vid = _video_id(url)
    _VIDEOS_REFUSED.pop(vid, None)
    for k in [k for k in list(_ROUTE_REFUSED) if k[1] == vid]:
        _ROUTE_REFUSED.pop(k, None)


def note_refusal(url: str, err) -> bool:
    """Is this error YouTube refusing the server? (The routes in _yt are already tried by then.)"""
    return bool(is_youtube(url) and (_BOT_CHECK.search(str(err)) or _DATA_REFUSED.search(str(err))))


def site_allowed(url: str) -> bool:
    """Links are fetched by the server, so only known video sites are accepted (never arbitrary addresses)."""
    from urllib.parse import urlparse
    try:
        u = urlparse(url.strip())
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    return u.scheme in ("http", "https") and any(host == s or host.endswith("." + s) for s in config.ALLOWED_SITES)


def run(cmd, cwd=None, timeout=3600):
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", creationflags=NO_WINDOW, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{Path(str(cmd[0])).name} took too long and was stopped.")
    if p.returncode != 0:
        raise RuntimeError(f"{Path(str(cmd[0])).name} failed: {p.stderr[-1500:]}")
    return p.stdout


_SAID: set = set()


def _say(tag, m):
    """One line in the server log, once per message (a busy server would otherwise repeat the same warning all day)."""
    key = tag + str(m)[:160]
    if key in _SAID:
        return
    if len(_SAID) > 200:
        _SAID.clear()
    _SAID.add(key)
    print(tag + _tail(m, 600), file=sys.stderr, flush=True)


class _Quiet:
    """yt-dlp's own output: its chatter is dropped, its warnings and errors go to the server log, each once. A missing
    JavaScript runtime, a failed "n challenge" or a missing PO token is only ever said as a warning, and is often the
    first sign that YouTube is about to refuse this server."""
    def debug(self, m): pass
    def info(self, m): pass
    def warning(self, m): _say("[yt-dlp] ", m)
    def error(self, m): _say("[yt-dlp error] ", m)


@contextlib.contextmanager
def youtube_cookies(url: str):
    """yt-dlp options with the YouTube cookies an admin saved (Settings, Connected apps), for a YouTube link; {} for
    any other link or when none are saved. yt-dlp writes its cookie file back every time it closes, so each use gets
    its own private copy, removed afterwards: downloads side by side never garble or wipe the saved file, and one
    still running when the admin replaces or removes the cookies can't bring the old ones back."""
    import os
    import tempfile
    try:
        data = config.YT_COOKIES.read_bytes() if is_youtube(url) else b""
    except OSError:                     # none saved (or just removed)
        data = b""
    if not data:
        yield {}
        return
    fd, path = tempfile.mkstemp(prefix="yt-cookies-", suffix=".txt")   # only this server's user can read it
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        yield {"cookiefile": path}
        _keep_fresh_cookies(data, path)
    finally:
        with contextlib.suppress(OSError):
            os.unlink(path)


def _cookie_values(data: bytes) -> set:
    """The cookies in a cookies.txt, as (domain, name, value), whatever its layout: yt-dlp writes the file back in
    its own layout even when nothing in it changed."""
    out = set()
    for line in data.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if line.startswith("#HttpOnly_"):
            line = line[len("#HttpOnly_"):]
        elif not line or line.startswith("#"):
            continue
        f = line.split("\t")
        if len(f) >= 7:
            out.add((f[0], f[5], f[6]))
    return out


def _keep_fresh_cookies(old: bytes, path: str):
    """YouTube swaps some of its cookies for new ones as they are used, and a saved set that is never updated stops
    working within days. What yt-dlp wrote back is saved, unless an admin replaced or removed the cookies meanwhile."""
    import os
    try:
        new = Path(path).read_bytes()
        if not new or b"youtube.com" not in new or _cookie_values(new) == _cookie_values(old) \
                or config.YT_COOKIES.read_bytes() != old:
            return
        tmp = config.YT_COOKIES.with_suffix(".new")
        tmp.write_bytes(new)
        os.chmod(tmp, 0o600)
        os.replace(tmp, config.YT_COOKIES)
    except OSError:
        pass


@contextlib.contextmanager
def _ydl(opts, url=""):
    """yt-dlp for one link (`url` decides whether the saved YouTube cookies go with it)."""
    import yt_dlp
    # a channel or playlist link is answered as "a list" straight away, never walked video by video. YouTube's
    # signature puzzles are solved with deno (the Docker image has it).
    with youtube_cookies(url) as cookies, yt_dlp.YoutubeDL(
            {"noplaylist": True, "quiet": True, "no_warnings": False, "logger": _Quiet(),
             "extract_flat": "in_playlist", "playlistend": 1, "socket_timeout": 20, "js_runtimes": {"deno": {}},
             "concurrent_fragment_downloads": 4, **cookies, **opts}) as ydl:
        yield ydl


def _video_format(height):
    return f"bv*[height<={height}][vcodec^=avc1]+ba[ext=m4a]/bv*[height<={height}]+ba/b[height<={height}]/b"


def _biggest(job_dir: Path, stem: str) -> Path:
    files = sorted((p for p in job_dir.glob(stem + ".*") if p.suffix not in (".part", ".ytdl")),
                   key=lambda p: p.stat().st_size, reverse=True)
    if not files:
        raise RuntimeError("Download finished but no file was produced.")
    return files[0]


def info(url: str) -> dict:
    """Title, channel and length, without downloading anything."""
    def work(x):
        with _ydl(x, url) as ydl:
            return ydl.extract_info(url, download=False)
    i = _yt(url, work)
    up = i.get("uploader") or i.get("channel") or ""
    if (i.get("extractor_key") or "") == "TwitchClips":   # on a Twitch clip 'uploader' is the viewer who clipped it
        up = i.get("channel") or next(iter(i.get("creators") or []), None) or i.get("creator") or up
    return {"title": i.get("title") or "", "uploader": up,
            "duration": float(i.get("duration") or 0), "is_live": bool(i.get("is_live")),
            "thumbnail": i.get("thumbnail") or "", "kind": i.get("_type") or "video",
            "channel_url": i.get("channel_url") or i.get("uploader_url") or ""}


def youtube_words(url: str):
    """YouTube's own transcript of a video, word by word: ([{'w', 's', 'e'}, ...], language), or None if the video
    has none. Only the transcript in the language that was spoken is used, never a translation."""
    if not is_youtube(url):
        return None
    import json
    def work(x):
        with _ydl(x, url) as ydl:
            i = ydl.extract_info(url, download=False)
            auto = i.get("automatic_captions") or {}
            # the track in the language that was spoken: never YouTube's translation of it into English
            lang = str(i.get("language") or "").strip().lower()
            base = lang.split("-")[0] if lang else ""
            candidates = [f"{lang}-orig", lang, f"{base}-orig", base]
            key = next((c for c in candidates if c and c in auto), None)
            if not key:
                key = next((k for k in auto if k.endswith("-orig")), None)
            track = next((f for f in auto.get(key) or [] if f.get("ext") == "json3" and f.get("url")), None) if key else None
            if not track:
                return None
            return track["url"], key, x
    got = _yt(url, work)
    if not got:
        return None
    track, key, x = got
    raw = _caption(track, x)
    if raw is None:
        return None
    return _caption_words(json.loads(raw)), key.replace("-orig", "")


def _caption(track_url: str, extra: dict):
    """A caption track's file, asked for the same way the video's details came through. Fetched outside _yt: YouTube
    often refuses its caption files (429, 403), and that only means no transcript to borrow, never that it refuses
    the video or this server."""
    try:
        with _ydl(extra, track_url) as ydl:
            return ydl.urlopen(track_url).read(40_000_000)
    except Exception as e:  # noqa: BLE001
        _say("[youtube] caption track not fetched: ", e)
        return None


def youtube_english_words(url: str):
    """YouTube's English captions of a video spoken in another language: ones a person wrote if there are any,
    otherwise YouTube's own translation of its transcript. Word list like youtube_words, or None."""
    if not is_youtube(url):
        return None
    import json
    def work(x):
        with _ydl(x, url) as ydl:
            i = ydl.extract_info(url, download=False)
            tracks = []
            for group in (i.get("subtitles") or {}, i.get("automatic_captions") or {}):
                for k in ("en", "en-US", "en-GB"):
                    tracks.append(next((f for f in group.get(k) or [] if f.get("ext") == "json3" and f.get("url")), None))
            track = next((t for t in tracks if t), None)
            return (track["url"], x) if track else None
    got = _yt(url, work)
    raw = _caption(*got) if got else None
    if not raw:
        return None
    words = _caption_words(json.loads(raw))
    return words or None


def _caption_words(data: dict) -> list:
    out = []
    for ev in data.get("events") or []:
        segs = [x for x in ev.get("segs") or [] if (x.get("utf8") or "").strip()]
        if not segs:
            continue
        t0, dur = float(ev.get("tStartMs") or 0), float(ev.get("dDurationMs") or 0)
        timed = len(segs) > 1 or "tOffsetMs" in segs[0]
        for x in segs:
            parts = x["utf8"].split()
            for n, w in enumerate(parts):
                if re.fullmatch(r"[\[(].*[\])]", w) or w in ("[", "]", "__"):
                    continue                      # [Music], [Applause], and words YouTube blanked out
                # a line with no word timings: its words are spread evenly over the time the line was on screen
                at = t0 + float(x.get("tOffsetMs") or 0) if timed else t0 + dur * n / max(1, len(parts))
                out.append({"w": w, "s": round(at / 1000, 2)})
    out.sort(key=lambda w: w["s"])
    for n, w in enumerate(out):
        nxt = out[n + 1]["s"] if n + 1 < len(out) else w["s"] + 0.4
        w["e"] = round(max(w["s"] + 0.08, min(nxt, w["s"] + 0.6)), 2)
    return out


_PREVIEWS: dict = {}


def _oembed(url: str) -> dict:
    """YouTube's public oEmbed answer for a video: title, channel and picture, without asking its player. Empty if
    it has none (a channel, a private video...)."""
    import urllib.parse
    import urllib.request
    try:
        q = "https://www.youtube.com/oembed?format=json&url=" + urllib.parse.quote(url, safe="")
        with urllib.request.urlopen(urllib.request.Request(q, headers={"User-Agent": "Mozilla/5.0"}), timeout=8) as r:
            d = json.loads(r.read(200_000))
    except Exception:  # noqa: BLE001
        return {}
    if not d.get("title"):
        return {}
    return {"title": d["title"], "uploader": d.get("author_name") or "", "duration": 0.0, "kind": "video",
            "is_live": "/live/" in urllib.parse.urlparse(url).path, "thumbnail": d.get("thumbnail_url") or ""}


def preview(url: str, deep: bool = True) -> dict:
    """What the user will get from a link, checked before any work starts. The thumbnail comes back inline
    (the page may only load images from this site). Cached, so retyping a link costs nothing. A YouTube link is
    looked up through oEmbed, never YouTube's player; with deep=False nothing else is ever asked."""
    url = url.strip()
    if url in _PREVIEWS:
        return _PREVIEWS[url]
    i = _oembed(url) if is_youtube(url) else {}
    if not i:
        if is_youtube(url) and not deep:
            raise ValueError("Couldn't open that video. Check the link is public and complete.")
        i = info(url)
    if i["kind"] != "video" or not i["title"]:
        raise ValueError("That link is a channel or playlist, not a single video.")
    thumb = ""
    t = i.get("thumbnail") or ""
    if t.startswith("https://"):
        import base64
        import urllib.request
        try:
            req = urllib.request.Request(t, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=6) as r:
                ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip()
                data = r.read(600_000 + 1)
            if ctype in ("image/jpeg", "image/png", "image/webp") and len(data) <= 600_000:
                thumb = f"data:{ctype};base64," + base64.b64encode(data).decode()
        except Exception:
            thumb = ""
    out = {"title": i["title"][:200], "uploader": i["uploader"][:120], "duration": i["duration"],
           "is_live": i["is_live"], "thumb": thumb}
    if len(_PREVIEWS) > 300:
        _PREVIEWS.pop(next(iter(_PREVIEWS)))
    _PREVIEWS[url] = out
    return out


def save_thumb(job_dir: Path, url: str = "", video: Path = None) -> bool:
    """A small picture for the video list: the link's own thumbnail, or a frame from an uploaded file."""
    import base64
    out = Path(job_dir) / "clips" / "thumb.jpg"
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        if url:
            p = _PREVIEWS.get(url.strip()) or preview(url)
            if not p.get("thumb"):
                return False
            out.write_bytes(base64.b64decode(p["thumb"].split(",", 1)[1]))
            return True
        if video:
            d = probe(video).get("duration") or 0
            run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{min(3.0, d / 3):.2f}", "-i", str(video),
                 "-frames:v", "1", "-vf", "scale=480:-2", "-q:v", "4", str(out)])
            return out.is_file()
    except Exception:
        return False
    return False


def download_audio(url: str, job_dir: Path, on_progress=None, start=None, end=None) -> Path:
    """Audio only: a few seconds even for long videos, and all the AI needs to pick clips."""
    def hook(d):
        total = d.get("total_bytes") or d.get("total_bytes_estimate")
        if on_progress and d.get("status") == "downloading" and total:
            on_progress(d.get("downloaded_bytes", 0) / total)

    extra = {}
    if start or end:          # only the chosen part of the video: much less to fetch
        from yt_dlp.utils import download_range_func
        extra["download_ranges"] = download_range_func(None, [(max(0.0, start or 0), end or float("inf"))])

    def work(x):
        with _ydl({"format": "ba[ext=m4a]/ba/worst", "outtmpl": str(job_dir / "audio_src.%(ext)s"),
                   "progress_hooks": [hook], **extra, **x}, url) as ydl:
            ydl.download([url])
    _yt(url, work)
    return _biggest(job_dir, "audio_src")


def download(url: str, job_dir: Path, height=720, on_progress=None) -> Path:
    """The whole video. Used for shorter videos, where this is quicker than fetching pieces."""
    def hook(d):
        total = d.get("total_bytes") or d.get("total_bytes_estimate")
        if on_progress and d.get("status") == "downloading" and total:
            on_progress(d.get("downloaded_bytes", 0) / total)

    def work(x):
        with _ydl({"format": _video_format(height), "merge_output_format": "mp4",
                   "outtmpl": str(job_dir / "source.%(ext)s"), "progress_hooks": [hook], **x}, url) as ydl:
            ydl.download([url])
    _yt(url, work)
    return _biggest(job_dir, "source")


def download_section(url: str, out_dir: Path, stem: str, start: float, end: float, height=720, exact=False) -> Path:
    """Just one stretch of the video. The cut lands on a keyframe, so find_offset() pins the true start; with
    exact=True the cut is made at exactly `start` instead (slower), for when there is nothing to match against."""
    from yt_dlp.utils import download_range_func
    out_dir.mkdir(parents=True, exist_ok=True)
    opts = {"format": _video_format(height), "merge_output_format": "mp4", "outtmpl": str(out_dir / (stem + ".%(ext)s")),
            "download_ranges": download_range_func(None, [(max(0.0, start), end)])}
    if exact:
        opts["force_keyframes_at_cuts"] = True

    def work(x):
        with _ydl({**opts, **x}, url) as ydl:
            ydl.download([url])
    _yt(url, work)
    p = _biggest(out_dir, stem)
    if p.stat().st_size < EMPTY_PIECE:
        # an old ffmpeg cuts a Twitch video (fragmented MP4) into a file with no picture in it, and says nothing
        p.unlink(missing_ok=True)
        raise RuntimeError("The site sent an empty stretch of this video, so this part could not be cut.")
    return p


EMPTY_PIECE = 10_000    # bytes: even a few seconds of the smallest video are far more than this


def find_offset(full: np.ndarray, part: np.ndarray, expected: float, search=20.0) -> float:
    """Where in the full audio (seconds) a downloaded piece really begins, by matching the sound itself."""
    n = min(len(part), 30 * 16000)
    a0 = max(0, int((expected - search) * 16000))
    hay = full[a0: int((expected + search) * 16000) + n].astype(np.float32)
    needle = part[:n].astype(np.float32)
    if n < 16000 or len(hay) < n or float(np.abs(needle).mean()) < 20:
        return expected  # too short or silent to match: trust the requested time
    size = 1 << (len(hay) + n).bit_length()
    corr = np.fft.irfft(np.fft.rfft(hay, size) * np.conj(np.fft.rfft(needle, size)), size)[: len(hay) - n + 1]
    return (a0 + int(np.argmax(corr))) / 16000


BROKEN_FILE = ("This file isn't a complete video. It may still be downloading or be damaged. Export or download it "
               "again and upload it.")
# what ffprobe says about a file that is cut short or is not a video at all
_BROKEN = re.compile(r"moov atom not found|Invalid data found when processing input|error reading header|"
                     r"End of file|could not find codec parameters", re.I)


def probe(path: Path) -> dict:
    try:
        out = run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)])
    except RuntimeError as e:          # ffprobe's own wording is kept in the error log, the user gets plain words
        if _BROKEN.search(str(e)):
            raise RuntimeError(BROKEN_FILE) from e
        raise
    data = json.loads(out)
    if not (data.get("format") or {}).get("duration"):
        raise RuntimeError(BROKEN_FILE)
    v = next((s for s in data["streams"] if s["codec_type"] == "video"), None)
    if not v:
        raise RuntimeError("This file has no video track.")
    if not any(s["codec_type"] == "audio" for s in data["streams"]):
        raise RuntimeError("This file has no audio track, so there is nothing to transcribe.")
    w, h = int(v["width"]), int(v["height"])
    if w * h > 3840 * 2160 or w < 16 or h < 16:
        raise RuntimeError("This video's resolution isn't supported (4K is the largest).")
    rot = str((v.get("side_data_list") or [{}])[0].get("rotation", "0"))
    if rot.lstrip("-") in ("90", "270"):
        w, h = h, w
    return {"width": w, "height": h, "duration": float(data["format"]["duration"])}


def extract_audio(src: Path, wav: Path):
    # first_pts=0 pads any gap before the audio starts, so second 0 of the wav is second 0 of the file
    # -t: never more audio than the longest video allowed, whatever the file claims about itself
    run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-t", str(int(config.MAX_VIDEO_HOURS * 3600) + 60),
         "-af", "aresample=async=1:first_pts=0", "-c:a", "pcm_s16le", str(wav)])


def load_audio(wav: Path) -> np.ndarray:
    data, sr = sf.read(str(wav), dtype="int16")
    assert sr == 16000
    return data


LOUDNESS_PIECE = 600       # seconds of audio worked out at a time


def loudness_per_second(audio: np.ndarray) -> np.ndarray:
    """RMS level in dB for each second of audio.

    Worked out ten minutes at a time. All at once, a day-long video needs a table of several gigabytes (one
    float per sample), which most computers cannot find room for; this way it needs about 40 MB, whatever the length."""
    n = len(audio) // 16000
    if n == 0:
        return np.zeros(1, dtype=np.float32)
    out = np.empty(n, dtype=np.float32)
    for a in range(0, n, LOUDNESS_PIECE):
        b = min(n, a + LOUDNESS_PIECE)
        x = audio[a * 16000: b * 16000].reshape(b - a, 16000).astype(np.float32) / 32768.0
        out[a:b] = 20 * np.log10(np.sqrt((x ** 2).mean(axis=1) + 1e-10))
    return out
