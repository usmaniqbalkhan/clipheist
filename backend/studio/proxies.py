"""The proxy addresses YouTube is asked through when it refuses this server.

YouTube turns most data-centre servers away with its bot check ("sign in to confirm you're not a bot"). Asking
through proxies on home and mobile connections (residential proxies) gets past that without any YouTube cookies.

    PEAKCUT_WEBSHARE_KEY     a Webshare (webshare.io) API key: its proxy list is fetched and kept fresh
    PEAKCUT_YT_PROXIES       proxies of your own, comma separated (http://user:pass@host:port); used as well
    PEAKCUT_YT_PROXY_TRIES   how many different addresses one video is tried through (default 4)

Each address is one fixed exit (a fixed IP), so the page YouTube sends and the video it points to come through the
same address, which YouTube requires. An address that can't be reached is left out for a while. The one that
worked last is tried first, so a run of videos keeps using an address YouTube accepts.
"""
import random
import sys
import threading
import time
from urllib.parse import quote

import httpx

from . import config

LIST_URL = "https://proxy.webshare.io/api/v2/proxy/list/"
REFRESH = 1800              # the Webshare list is fetched again after this long
RETRY = 120                 # after a failed fetch, try again this soon
BENCH = 900                 # an address that could not be reached is left out this long
MAX = 500                   # addresses kept from the list at most
_lock = threading.Lock()
_state = {"at": 0.0, "list": [], "error": ""}
_benched: dict = {}         # url -> left out until
_good: list = []            # urls that recently got a video, the latest last


def _url(user, password, host, port) -> str:
    auth = f"{quote(str(user), safe='')}:{quote(str(password), safe='')}@" if user else ""
    return f"http://{auth}{host}:{port}"


def _fetch(key: str) -> list:
    """Every usable address on the Webshare account. Residential plans only answer in "backbone" mode: there each
    entry is a username that keeps one exit, reached through p.webshare.io."""
    out = []
    with httpx.Client(timeout=20, headers={"Authorization": f"Token {key}"}) as c:
        for mode in ("direct", "backbone"):
            page = 1
            while page and len(out) < MAX:
                r = c.get(LIST_URL, params={"mode": mode, "page": page, "page_size": 100})
                if r.status_code == 400 and not out and mode == "direct":
                    break                   # a residential plan refuses direct mode: backbone is asked next
                r.raise_for_status()
                j = r.json()
                for p in j.get("results") or []:
                    if p.get("valid") is False:
                        continue
                    host = p.get("proxy_address") or ("p.webshare.io" if mode == "backbone" else "")
                    if host and p.get("port"):
                        out.append(_url(p.get("username"), p.get("password"), host, p["port"]))
                page = page + 1 if j.get("next") else 0
            if out:
                break
    return out[:MAX]


def _webshare() -> list:
    key = config.WEBSHARE_KEY
    if not key:
        return []
    now = time.time()
    with _lock:
        fresh = _state["list"] and now - _state["at"] < REFRESH
        waiting = not _state["list"] and now - _state["at"] < RETRY
        if fresh or waiting:
            return list(_state["list"])
        _state["at"] = now                  # one fetch at a time; others use what is there meanwhile
    try:
        got = _fetch(key)
        with _lock:
            _state.update(list=got or _state["list"], error="" if got else "the Webshare account has no proxies")
    except Exception as e:  # noqa: BLE001 - Webshare down or the key wrong: keep the last list
        with _lock:
            _state["error"] = f"{type(e).__name__}: {e}"[:300]
        print(f"[proxies] could not fetch the Webshare proxy list: {_state['error']}", file=sys.stderr, flush=True)
    with _lock:
        return list(_state["list"])


def pick(n: int = 0) -> list:
    """Up to n Webshare addresses to try, best first: the ones that worked lately, then others at random. Addresses
    that could not be reached lately are left out (unless nothing else is left). Proxies of your own
    (PEAKCUT_YT_PROXIES) are not in this: they are always all tried (media._routes)."""
    n = n or config.YT_PROXY_TRIES
    now = time.time()
    every = _webshare()
    if not every:
        return []
    usable = [p for p in every if _benched.get(p, 0) <= now] or every
    good = [p for p in reversed(_good) if p in usable]
    rest = [p for p in usable if p not in good]
    random.shuffle(rest)
    return (good + rest)[:n]


def worked(p: str):
    _benched.pop(p, None)
    if p in _good:
        _good.remove(p)
    _good.append(p)
    del _good[:-20]


def unreachable(p: str):
    _benched[p] = time.time() + BENCH
    if p in _good:
        _good.remove(p)


def refused(p: str):
    """YouTube turned this address away for a video: it is no longer the first one tried."""
    if p in _good:
        _good.remove(p)


def status() -> dict:
    """For admins: how many addresses there are and whether the Webshare list could be fetched."""
    every = _webshare() + list(config.YT_PROXIES)
    now = time.time()
    return {"count": len(every), "resting": sum(1 for p in every if _benched.get(p, 0) > now),
            "webshare": bool(config.WEBSHARE_KEY), "error": _state["error"]}


def label(p: str) -> str:
    """An address without its password, for logs."""
    return p.split("@", 1)[-1]
