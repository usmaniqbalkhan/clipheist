# Build context is the repo root (see docker-compose.yml).
# PeakCut: one image with the web server, the clip pipeline and ffmpeg.
FROM python:3.11-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates bzip2 fontconfig fonts-noto-core fonts-noto-cjk fonts-noto-color-emoji \
 && rm -rf /var/lib/apt/lists/*
# ffmpeg is a current static build, not Debian's. Twitch sends its videos as fragmented MP4 (fMP4 HLS), and Debian's
# ffmpeg (7.1) cuts a stretch of one into an empty file without saying so. This is ffmpeg 9.1, pinned by its
# fingerprint (the tag "9.1" of mwader/static-ffmpeg), and deploy/modal_render.py uses the very same one.
COPY --from=mwader/static-ffmpeg@sha256:dd09509d8c2152bfa601c8c20e3dd166bde906d37951b9f7e8bbd922267f5ac9 /ffmpeg /ffprobe /usr/local/bin/
RUN ffmpeg -hide_banner -version | head -1
# yt-dlp needs a JavaScript runtime for YouTube
COPY --from=denoland/deno:bin /deno /usr/local/bin/deno

WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/studio studio
COPY peakcut-ui web

ENV PEAKCUT_DATA=/data \
    PEAKCUT_WEB_DIR=/app/web \
    PEAKCUT_HOST=0.0.0.0 \
    PEAKCUT_PORT=8765 \
    PEAKCUT_TRUST_PROXY=1 \
    PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/healthz', timeout=4)"
# the first start downloads the speech model into /data/models by itself (about 480 MB)
CMD ["python", "-m", "studio.server"]
