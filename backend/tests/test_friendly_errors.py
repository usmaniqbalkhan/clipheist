"""yt-dlp's raw developer wording ("No video formats found!; please report this issue on github...") never reaches
users: video and live recording errors are turned into plain sentences. Nothing leaves this machine."""
import os, sys, tempfile
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-errors-"); os.environ["DATABASE_URL"] = ""
sys.path.insert(0, ".")
import yt_dlp
from studio import live, media, safe
fails = []
def check(n, ok, x=""):
    print(("PASS " if ok else "FAIL ") + n + (f"  {x}" if x and not ok else "")); ok or fails.append(n)

RAW = ("ERROR: [youtube] abcDEF12345: No video formats found!; please report this issue on  "
       "https://github.com/yt-dlp/yt-dlp/issues?q= , filling out the appropriate issue template. "
       "Confirm you are on the latest version using  yt-dlp -U")
msg = safe.friendly(RAW)
check("no formats becomes a plain sentence", msg == safe.NO_FORMATS, msg)
check("...without github or yt-dlp in it", "github" not in msg.lower() and "yt-dlp" not in msg.lower(), msg)

other = safe.friendly("ERROR: [twitch:stream] somebody: The channel is not currently live; please report this "
                      "issue on  https://github.com/yt-dlp/yt-dlp/issues?q= , filling out the template")
check("other yt-dlp errors lose the 'please report' tail and the ERROR prefix",
      other == "The channel is not currently live", other)
check("ordinary errors are left alone", safe.friendly(RuntimeError("Disk full")) == "Disk full")
check("file paths are still hidden", "[file]" in safe.friendly("ffmpeg failed: /data/users/1/a.mp4 broken"))


class FakeYDL:
    def __init__(self, opts): pass
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def extract_info(self, url, download=False):
        raise yt_dlp.utils.DownloadError(RAW)


yt_dlp.YoutubeDL = FakeYDL
try:
    live.resolve("https://www.youtube.com/@someone/live")
    check("a live stream with no formats is refused", False)
except live.NotLive as e:
    check("a live stream with no formats gives the plain sentence", str(e) == safe.NO_FORMATS, str(e))
check("...and does not pause YouTube for everyone", not media.youtube_paused())


# a deleted or stale Kick video: the same plain sentence the link check gives, not Kick's NOT_FOUND code
gone = safe.friendly("ERROR: [kick:vod] e72430b9-c0ca-4d53-8857-799d284ef81d: NOT_FOUND: Requested resource not found")
check("a video that is not there (Kick NOT_FOUND) is said in plain words", gone == safe.GONE, gone)
check("...but an AI service's own NOT_FOUND is left as it is", "not found" in safe.friendly("404 NOT_FOUND: models/x is not found").lower())

# a damaged or half-downloaded file: plain words, ffprobe's own text stays in the error log (the cause)
import pathlib, random  # noqa: E401,E402
bad = pathlib.Path(os.environ["PEAKCUT_DATA"]) / "garbage.mp4"
bad.write_bytes(bytes(random.Random(1).randrange(256) for _ in range(20000)))
try:
    media.probe(bad)
    got, cause = "", None
except RuntimeError as e:
    got, cause = str(e), e.__cause__
check("a file that isn't a complete video gets a plain sentence", got == media.BROKEN_FILE, got)
check("...with no ffprobe wording in it", "ffprobe" not in got and "moov" not in got and "@ 0x" not in got, got)
check("...and ffprobe's own text kept as the cause, for the error log", cause is not None and "ffprobe" in str(cause), str(cause))

# a Twitch clip names the streamer, not the viewer who clipped it (and so does its channel hashtag)
from studio import hashtags  # noqa: E402
answer = {}


class InfoYDL:
    def __init__(self, opts): pass
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def extract_info(self, url, download=False): return dict(answer)


real = media._ydl
media._ydl = lambda opts, url="": InfoYDL(opts)
answer.update(extractor_key="TwitchClips", title="clip", uploader="RedCoins", channel="summit1g", duration=30)
up = media.info("https://clips.twitch.tv/HyperEnchantingBubbleteaWTRuck-1gWddqvIijy9Qpxg")["uploader"]
check("a Twitch clip's uploader is the streamer", up == "summit1g", up)
check("...so its channel hashtag is the streamer's", hashtags.channel_tag(up) == "summit1g", hashtags.channel_tag(up))
answer.clear(); answer.update(extractor_key="Kick", title="vod", uploader="n3on", channel="other", duration=30)
up = media.info("https://kick.com/n3on/videos/x")["uploader"]
check("other sites keep their uploader", up == "n3on", up)
media._ydl = real

sys.exit(1 if fails else 0)
