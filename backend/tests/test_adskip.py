"""Twitch ads are left out of recordings: pieces labelled as ads (by title or by an ad date range) never reach ffmpeg,
the pieces that do are numbered without gaps, a new stretch is marked after an ad, other sites are not touched,
and when the relay can't run the recording reads Twitch directly."""
import sys
sys.path.insert(0, ".")
from studio import adskip   # noqa: E402

fails = []


def check(n, ok, x=""):
    print(("PASS " if ok else "FAIL ") + n + (f"  {x}" if x and not ok else "")); ok or fails.append(n)


UP = "https://video-weaver.fra05.hls.ttvnw.net/v1/playlist/abc.m3u8"


def pl(seq, segs, extra=""):
    out = ["#EXTM3U", "#EXT-X-VERSION:3", "#EXT-X-TARGETDURATION:6", f"#EXT-X-MEDIA-SEQUENCE:{seq}", extra]
    for i, (name, title, t) in enumerate(segs):
        out += [f"#EXT-X-PROGRAM-DATE-TIME:2026-11-23T20:00:{t:02d}.000Z", f"#EXTINF:2.000,{title}", f"https://x.hls.ttvnw.net/v1/segment/{name}.ts"]
    return "\n".join(x for x in out if x) + "\n"


check("only Twitch streams go through the relay", adskip.url(UP).startswith("http://127.0.0.1:") and adskip.url("https://kick.com/x.m3u8") == "https://kick.com/x.m3u8")

# an ad by its title
out = adskip.relay(UP, pl(100, [("a", "live", 0), ("b", "live", 2), ("ad1", "Amazon|123", 4), ("ad2", "Amazon|124", 6)]))
check("ad pieces (by title) are left out", "ad1" not in out and "ad2" not in out and "/a.ts" in out and "/b.ts" in out, out)
out = adskip.relay(UP, pl(102, [("ad1", "Amazon|123", 4), ("ad2", "Amazon|124", 6), ("c", "live", 8), ("d", "live", 10)]))
segs = [l for l in out.splitlines() if l.startswith("https://")]
check("pieces are numbered with no gap", "#EXT-X-MEDIA-SEQUENCE:0" in out and segs[-2:] == ["https://x.hls.ttvnw.net/v1/segment/c.ts", "https://x.hls.ttvnw.net/v1/segment/d.ts"], out)
lines = out.splitlines()
check("a new stretch starts after an ad", lines[lines.index("https://x.hls.ttvnw.net/v1/segment/c.ts") - 3] == "#EXT-X-DISCONTINUITY", out)
check("the seconds of ads skipped are counted", adskip.skipped[UP] == 4.0, str(adskip.skipped[UP]))
out2 = adskip.relay(UP, pl(104, [("c", "live", 8), ("d", "live", 10), ("e", "live", 12)]))
check("a piece already handed on keeps its number", out2.count("/c.ts") == 1 and "/e.ts" in out2)

# an ad by its date range
UP2 = UP.replace("abc", "def")
dr = '#EXT-X-DATERANGE:ID="stitched-ad-1",CLASS="twitch-stitched-ad",START-DATE="2026-11-23T20:00:04.000Z",DURATION=4.0'
out = adskip.relay(UP2, pl(1, [("p", "live", 2), ("q", "live", 4), ("r", "live", 6), ("s", "live", 8)], dr))
check("ad pieces (by date range) are left out", "/q.ts" not in out and "/r.ts" not in out and "/p.ts" in out and "/s.ts" in out, out)

# fMP4 (CMAF) streams: the opening piece (#EXT-X-MAP) goes with the pieces it opens, the ad's own one is left out
UP3 = UP.replace("abc", "fmp4")
CDN = "https://d1m7jfoe9zdc1j.cloudfront.net/v1/segment"
def fm(seq, segs):
    out = ["#EXTM3U", "#EXT-X-VERSION:6", "#EXT-X-TARGETDURATION:2", f"#EXT-X-MEDIA-SEQUENCE:{seq}",
           "#EXT-X-TWITCH-ELAPSED-SECS:100.000"]
    for name, title, t, mp in segs:
        if mp:
            out.append(f'#EXT-X-MAP:URI="{mp}"')
        out += [f"#EXT-X-PROGRAM-DATE-TIME:2026-11-29T20:00:{t:02d}.000Z", f"#EXTINF:2.000,{title}", f"{CDN}/{name}.mp4"]
    return "\n".join(out) + "\n"
MAP = f'#EXT-X-MAP:URI="{CDN}/init-live.mp4"'
out = adskip.relay(UP3, fm(10, [("f1", "live", 0, f"{CDN}/init-live.mp4"), ("f2", "live", 2, None)]))
lines = out.splitlines()
check("an fMP4 list keeps its opening piece, before the first piece", MAP in lines and lines.index(MAP) < lines.index(f"{CDN}/f1.mp4"), out)
check("...and says the format version that allows it", "#EXT-X-VERSION:6" in lines and "#EXT-X-VERSION:3" not in lines, out)
check("...given once while it does not change", out.count("#EXT-X-MAP") == 1, out)
out = adskip.relay(UP3, fm(11, [("f2", "live", 2, f"{CDN}/init-live.mp4"), ("fad1", "Amazon|9", 4, f"{CDN}/init-ad.mp4"),
                                ("fad2", "Amazon|9", 6, None), ("f3", "live", 8, f"{CDN}/init-live.mp4"), ("f4", "live", 10, None)]))
lines = out.splitlines()
check("an ad's own opening piece is left out with the ad", "init-ad" not in out and "fad1" not in out, out)
i3 = lines.index(f"{CDN}/f3.mp4")
check("after the ad, a new stretch starts with the opening piece again",
      "#EXT-X-DISCONTINUITY" in lines[:i3] and lines.index("#EXT-X-DISCONTINUITY") < lines.index(MAP, lines.index("#EXT-X-DISCONTINUITY")) < i3, out)
rel = adskip.parse('#EXTM3U\n#EXT-X-MAP:URI="init.mp4",BYTERANGE="720@0"\n#EXTINF:2.0,live\nseg1.mp4\n', UP)[2]
check("a relative opening-piece address is made whole, other attributes kept",
      rel[0]["map"] == '#EXT-X-MAP:URI="https://video-weaver.fra05.hls.ttvnw.net/v1/playlist/init.mp4",BYTERANGE="720@0"', rel)
check(".ts streams are as before: no opening piece, version 3", "#EXT-X-MAP" not in adskip.relay(UP, pl(106, [("g", "live", 14)])) and
      "#EXT-X-VERSION:3" in adskip.relay(UP, pl(106, [("g", "live", 14)])))

# each process serves its own relay: a taken port (another app copy) means a free one, never someone else's relay
import socket  # noqa: E402
import urllib.request  # noqa: E402
held = socket.socket()
try:
    held.bind(("127.0.0.1", adskip.PORT))
    held.listen(1)
    taken = True
except OSError:              # something else already has it: the same situation
    taken = False
check("the relay starts even when its usual port is taken", adskip.ensure() and adskip._server is not None)
check("...on a port of its own", adskip._port != adskip.PORT or not taken, (adskip._port, adskip.PORT))
cmd = adskip.prepare(["ffmpeg", "-i", adskip.url(UP3), "-c", "copy", "x.ts"])
check("...and the command reads through this process's relay", cmd[2].startswith(f"http://127.0.0.1:{adskip._port}/hls.m3u8?u="), cmd)
check("the relay answers there", urllib.request.urlopen(f"http://127.0.0.1:{adskip._port}/ping", timeout=5).read() == b"peakcut-adskip")
held.close()
adskip._server.shutdown()
adskip._server = None

# the relay can't run: the recording reads Twitch directly
cmd = ["ffmpeg", "-i", adskip.url(UP), "-c", "copy", "x.ts"]
adskip.ensure = lambda: False
check("without the relay, ffmpeg reads Twitch directly", adskip.prepare(cmd)[2] == UP)
check("a command without Twitch is left as it is", adskip.prepare(["ffmpeg", "-i", "a.mp4"]) == ["ffmpeg", "-i", "a.mp4"])

print("\nALL PASS" if not fails else f"\n{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
