"""ClipHeist speech-to-text on a Modal GPU.

Runs studio/asr_worker.py (same /decode protocol the main server already speaks) on a GPU, scaling to zero when
idle, so you pay only for the seconds it is working.

Deploy (from backend/):
    ~/.venvs/modal/bin/modal secret create clipheist-asr PEAKCUT_ASR_TOKEN=<long random secret>
    ~/.venvs/modal/bin/modal deploy deploy/modal_asr.py
Then in backend/.env:
    PEAKCUT_ASR_URL=<the https://...modal.run address printed by deploy>
    PEAKCUT_ASR_TOKEN=<same secret>
If the GPU is away or slow to answer, the main server transcribes on its own CPU instead (studio/transcribe.py).
Languages: the same ones the app offers (studio/fetch_model.MODELS); asked for any other, the worker says so (409)
and the main server decodes that video itself.
"""
from pathlib import Path

import modal

HERE = Path(__file__).resolve().parent.parent
WHEEL = "sherpa-onnx==2.0.1+cuda12.cudnn9.onnxruntime1.28.2"
LANGS = "en,ar"

# The NVIDIA libraries the speech library loads, as pip packages (as deploy/gpu/Dockerfile does). Its CUDA part needs
# CUDA 12.5 or newer: on the old nvidia/cuda:12.4.1 image it quietly ran on the processor while the card was paid for.
NVIDIA = ["nvidia-cublas-cu12==12.9.3.13", "nvidia-cudnn-cu12==9.28.1.4", "nvidia-cufft-cu12==11.4.1.4",
          "nvidia-curand-cu12==10.3.10.19", "nvidia-cuda-runtime-cu12==12.9.79", "nvidia-cuda-nvrtc-cu12==12.9.86",
          "nvidia-nvjitlink-cu12==12.9.86"]
_N = "/usr/local/lib/python3.12/site-packages/nvidia"

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("libasound2", "bzip2")
    .pip_install("numpy==2.2.6", "fastapi==0.162.5", "uvicorn==0.54.0", "anyio", *NVIDIA)
    .run_commands(f"pip install '{WHEEL}' -f https://k2-fsa.github.io/sherpa/onnx/cuda.html")
    .env({"LD_LIBRARY_PATH": ":".join(f"{_N}/{d}/lib" for d in ("cublas", "cudnn", "cufft", "curand", "cuda_runtime",
                                                                "cuda_nvrtc", "nvjitlink")),
          "PEAKCUT_ASR_PROVIDER": "cuda", "PEAKCUT_DATA": "/data", "PEAKCUT_MODELS": "/models",
          # one piece at a time: this speech library crashes the machine (segmentation fault) on the card when it
          # decodes several pieces together. One at a time it is steady and still about 120x real time on an A10.
          "PEAKCUT_ASR_BATCH": "1", "PEAKCUT_ASR_MODEL": "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-fp16",
          "PEAKCUT_ASR_LANGS": LANGS})
    .add_local_dir(HERE / "studio", "/root/studio", copy=True,
                   ignore=["__pycache__", "fonts", "*.pyc"])
    .run_commands(*[f"cd /root && python -m studio.fetch_model {lang}" for lang in LANGS.split(",")])
)

app = modal.App("clipheist-asr", image=image)


@app.function(gpu=["L4", "A10G", "T4", "L40S"], cpu=4.0, secrets=[modal.Secret.from_name("clipheist-asr")],
              scaledown_window=120, timeout=600, max_containers=4)
@modal.concurrent(max_inputs=6)
@modal.web_server(9000, startup_timeout=300)
def web():
    """The speech machine runs as its own program (python -m studio.asr_worker), as on any server with a card: run
    inside Modal's own process the same code decoded ten times slower. It loads every language's model before it
    answers. If the models did not go onto the card it stops (PEAKCUT_ASR_REQUIRE_CUDA), and so does this container:
    a card that is not used is never paid for, and the main server decodes meanwhile. The same when it restarts
    itself because the card's memory is full: Modal starts a fresh container."""
    import os
    import subprocess
    import threading
    p = subprocess.Popen(["python", "-m", "studio.asr_worker"], cwd="/root",
                         env={**os.environ, "PEAKCUT_ASR_REQUIRE_CUDA": "1", "PEAKCUT_ASR_PORT": "9000"})
    threading.Thread(target=lambda: (p.wait(), os._exit(1)), daemon=True).start()
