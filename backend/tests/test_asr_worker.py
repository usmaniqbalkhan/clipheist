"""The speech machine starts fresh when the card's memory fills: right away when a request fails for lack of card
memory, and when idle once the memory is nearly full. It holds no data, so a restart loses nothing."""
import os, sys
os.environ["PEAKCUT_ASR_TOKEN"] = "t"
sys.path.insert(0, ".")
import numpy as np                                   # noqa: E402
from fastapi.testclient import TestClient           # noqa: E402
from studio import asr_worker, transcribe            # noqa: E402

fails = []


def check(n, got, want=True):
    ok = got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}")); ok or fails.append(n)


restarts = []
asr_worker._restart = lambda why: restarts.append(why)
asr_worker.fetch_model.ready = lambda lang=None: True   # no real model is needed here: decoding is faked below
c = TestClient(asr_worker.app)
body = (np.zeros(16000, dtype="<i2")).tobytes()
H = {"authorization": "Bearer t", "x-lens": "16000"}

transcribe.decode_pieces = lambda pieces, lang=None: [(["hi"], [0.1]) for _ in pieces]
asr_worker._card_share = lambda: 0.40
r = c.post("/decode", content=body, headers=H)
check("a normal request is answered", (r.status_code, r.json()["pieces"][0]["tokens"]), (200, ["hi"]))
check("...and nothing restarts while the card has room", restarts, [])

asr_worker._card_share = lambda: 0.90
r = c.post("/decode", content=body, headers=H)
check("nearly full: the request is still answered", r.status_code, 200)
check("...then the machine starts fresh, while idle", len(restarts), 1)


def boom(pieces, lang=None):
    raise RuntimeError("CUBLAS failure 3: the resource allocation failed")


transcribe.decode_pieces = boom
asr_worker._card_share = lambda: 0.50
restarts.clear()
r = c.post("/decode", content=body, headers=H)
check("out of card memory: the caller is told to go elsewhere for now", r.status_code, 503)
check("...and the machine starts fresh", len(restarts), 1)

check("health shows how full the card is", "card_memory" in c.get("/healthz").json())

# ClipHeist: a card the speech library cannot use (its CUDA part did not load) is not reported as in use
real_provider, real_ok = transcribe.PROVIDER, asr_worker.CUDA_OK
transcribe.PROVIDER, asr_worker.CUDA_OK = "cuda", False
check("CUDA asked for but not loaded: health says it runs on the processor", c.get("/healthz").json()["provider"], "cpu (CUDA did not load)")
transcribe.PROVIDER, asr_worker.CUDA_OK = "cuda", True
check("...and 'cuda' only when it really loaded", c.get("/healthz").json()["provider"], "cuda")
transcribe.PROVIDER, asr_worker.CUDA_OK = real_provider, real_ok
# the check: loading the models must take room on the card (the English one takes over a gigabyte)
loaded, real_rec, real_mem = [], transcribe._recognizer, asr_worker._card_memory
transcribe._recognizer = lambda lang="en": loaded.append(lang)
transcribe.PROVIDER = "cuda"
mem = iter([(420.0, 23028.0), (2900.0, 23028.0)])
asr_worker._card_memory = lambda: next(mem)
check("models that went onto the card: CUDA is in use", (asr_worker.load_models(), loaded), (True, asr_worker.LANGS))
mem = iter([(420.0, 23028.0), (424.0, 23028.0)])
check("models that stayed off the card (CUDA did not load): not in use", asr_worker.load_models(), False)
asr_worker._card_memory = lambda: None
check("no card to read at all: not in use", asr_worker.load_models(), False)
transcribe.PROVIDER, asr_worker.CUDA_OK, transcribe._recognizer, asr_worker._card_memory = real_provider, real_ok, real_rec, real_mem

# ClipHeist: the Modal speech machine has a model for every language the app offers (others are done on the server)
from pathlib import Path                             # noqa: E402
from studio import fetch_model                       # noqa: E402
deploy = Path(__file__).resolve().parent.parent / "deploy" / "modal_asr.py"
langs = next(line.split("=", 1)[1].strip().strip('"') for line in deploy.read_text().splitlines() if line.startswith("LANGS ="))
check("the Modal speech machine has every language the app offers", sorted(langs.split(",")), sorted(fetch_model.MODELS))
check("...and it is told so (PEAKCUT_ASR_LANGS)", '"PEAKCUT_ASR_LANGS": LANGS' in deploy.read_text(), True)
r = c.post("/decode", content=body, headers={**H, "x-lang": "fr"})
check("a language it has no model for is answered 409, so the server does it", r.status_code, 409)

print("ALL PASSED" if not fails else f"{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
