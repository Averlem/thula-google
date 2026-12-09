"""In-memory token-bucket rate limits for the expensive endpoints (model calls, OCR/STT, TTS, the solver).

Wire a route with `dependencies=[Depends(rate_limit("ai"))]`. The bucket key is the caller's verified uid, or the
client IP for anonymous callers; our own service accounts (role "service") are not limited. Over the limit -> 429
with Retry-After (whole seconds).

Environment:
  THULA_RATELIMIT          on | off       ("" = off in local mode and tests, on in cloud mode)
  THULA_RATELIMIT_AI       N/SECONDS      default 30/60   assistant + Ask Thula, letter back-translate and read-aloud
  THULA_RATELIMIT_INTAKE   N/SECONDS      default 10/60   intake text/upload/ocr/stt
  THULA_RATELIMIT_SOLVE    N/SECONDS      default 6/60    plan solve, appeal simulation, policy-lab scenarios
A bucket holds N tokens and refills at N per SECONDS, so N is also the burst size.

Limits are per process: Cloud Run may run several instances (and restarts reset the buckets), so the effective
limit across the service is up to N x instances. This is a cost guard against runaway clients, not a quota.
"""

from __future__ import annotations

import logging
import math
import os
import threading
import time
from collections import OrderedDict

from fastapi import Depends, HTTPException, Request

from thula.api.deps import Principal, principal
from thula.config import settings

log = logging.getLogger("thula.api.ratelimit")

DEFAULTS = {"ai": "30/60", "intake": "10/60", "solve": "6/60"}
MAX_KEYS = 10_000  # per group; least recently used keys are dropped beyond this


def enabled() -> bool:
    v = os.environ.get("THULA_RATELIMIT", "").strip().lower()
    if v in ("on", "1", "true", "yes"):
        return True
    if v in ("off", "0", "false", "no"):
        return False
    return settings().mode == "cloud"


def parse_limit(spec: str) -> tuple[int, float]:
    """'N/SECONDS' -> (capacity, refill per second). Raises ValueError on nonsense."""
    n, _, secs = spec.strip().partition("/")
    cap, period = int(n), float(secs or 60)
    if cap < 1 or period <= 0:
        raise ValueError(spec)
    return cap, cap / period


def limit_for(group: str) -> tuple[int, float]:
    spec = os.environ.get(f"THULA_RATELIMIT_{group.upper()}", "") or DEFAULTS[group]
    try:
        return parse_limit(spec)
    except ValueError:
        log.warning("bad THULA_RATELIMIT_%s=%r; using %s", group.upper(), spec, DEFAULTS[group])
        return parse_limit(DEFAULTS[group])


class TokenBucket:
    """Buckets for one group, keyed by caller. Thread-safe (sync routes run in a thread pool)."""

    def __init__(self, capacity: int, rate: float, max_keys: int = MAX_KEYS) -> None:
        self.capacity, self.rate, self.max_keys = capacity, rate, max_keys
        self._b: OrderedDict[str, tuple[float, float]] = OrderedDict()  # key -> (tokens, last refill time)
        self._lock = threading.Lock()

    def take(self, key: str, now: float | None = None) -> float:
        """Spend one token. Returns 0 when allowed, else the seconds until a token is available."""
        now = time.monotonic() if now is None else now
        with self._lock:
            tokens, last = self._b.pop(key, (float(self.capacity), now))
            tokens = min(float(self.capacity), tokens + (now - last) * self.rate)
            wait = 0.0
            if tokens >= 1:
                tokens -= 1
            else:
                wait = (1 - tokens) / self.rate
            self._b[key] = (tokens, now)
            while len(self._b) > self.max_keys:
                self._b.popitem(last=False)
            return wait


_buckets: dict[str, TokenBucket] = {}
_buckets_lock = threading.Lock()


def _bucket(group: str) -> TokenBucket:
    cap, rate = limit_for(group)
    with _buckets_lock:
        b = _buckets.get(group)
        if b is None or (b.capacity, b.rate) != (cap, rate):  # limits changed (tests): start a fresh bucket
            b = _buckets[group] = TokenBucket(cap, rate)
        return b


def reset() -> None:
    """Forget every bucket (tests)."""
    with _buckets_lock:
        _buckets.clear()


def caller_key(request: Request, p: Principal) -> str:
    if p.role != "public" and p.uid != "anonymous":
        return f"uid:{p.uid}"
    # Anonymous callers share one bucket. Not keyed by IP: behind Cloud Run's front end and the web sidecar the
    # address comes from X-Forwarded-For, whose left part the client writes, so a per-IP key could be dodged with a
    # new header per request. One shared bucket cannot be dodged; anonymous calls are refused before any cost.
    return "anonymous"


def rate_limit(group: str):
    """Dependency factory: one token from `group`'s bucket per request, keyed by caller."""
    if group not in DEFAULTS:
        raise ValueError(f"unknown rate-limit group {group}")

    def dep(request: Request, p: Principal = Depends(principal)) -> None:
        # Share the verified principal with routers that read it off the Request (one token verification).
        request.state.thula_principal = p
        if not enabled() or p.role == "service":
            return
        wait = _bucket(group).take(f"{group}:{caller_key(request, p)}")
        if wait > 0:
            retry = max(1, math.ceil(wait))
            log.warning("rate limit %s hit by %s (retry in %ss)", group, caller_key(request, p), retry)
            raise HTTPException(429, f"too many requests; try again in {retry} s",
                                headers={"Retry-After": str(retry)})

    return dep
