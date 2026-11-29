"""ClipHeist clip maker on Modal: each clip downloads its own stretch of the video and renders on its own machine,
all clips at once, so a whole video takes about as long as one clip.

Deploy (from backend/; deploy/ship.sh does this after every ship):
    MODAL_PROFILE=newacct <modal CLI> deploy deploy/modal_render.py
Then in backend/.env:
    PEAKCUT_RENDER_URL=<the https://...modal.run address printed by deploy>
(The token is the same clipheist-asr secret.) If Modal fails, the main server makes the clip itself.
"""
from pathlib import Path

import modal

HERE = Path(__file__).resolve().parent.parent
# The same ffmpeg as backend/Dockerfile: 9.1, a static build pinned by its fingerprint. Debian's own cuts a stretch
# of a Twitch video (fragmented MP4) into an empty file.
FFMPEG = "mwader/static-ffmpeg@sha256:dd09509d8c2152bfa601c8c20e3dd166bde906d37951b9f7e8bbd922267f5ac9"

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("ca-certificates", "curl", "unzip", "fontconfig",
                 "fonts-noto-core", "fonts-noto-cjk", "fonts-noto-color-emoji")   # the same fonts as backend/Dockerfile
    .dockerfile_commands([f"COPY --from={FFMPEG} /ffmpeg /ffprobe /usr/local/bin/", "RUN ffmpeg -hide_banner -version | head -1"])
    .run_commands("curl -fsSL https://deno.land/install.sh | DENO_INSTALL=/usr/local sh -s -- -y")
    .pip_install("numpy==2.4.6", "fastapi==0.165.0", "uvicorn==0.54.0", "soundfile==0.14.0", "httpx==0.28.1",
                 "yt-dlp[default]==2026.11.23", "pillow==13.0.0")
    .env({"PEAKCUT_DATA": "/data"})
    .add_local_dir(HERE / "studio", "/root/studio", copy=True, ignore=["__pycache__", "*.pyc"])
)

app = modal.App("clipheist-render", image=image)


@app.function(cpu=8.0, memory=4096, secrets=[modal.Secret.from_name("clipheist-asr")], scaledown_window=90,
              timeout=300, max_containers=40)    # the main server stops waiting after 180 s (PEAKCUT_RENDER_WAIT)
@modal.concurrent(max_inputs=1)
@modal.asgi_app()
def web():
    import sys
    sys.path.insert(0, "/root")
    from studio import render_worker
    return render_worker.app
