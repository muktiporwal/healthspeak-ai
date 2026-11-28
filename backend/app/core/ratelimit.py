"""Small in-memory sliding-window rate limiter for the public (not-logged-in) endpoints.

Why in memory: it needs no database table, so it adds no schema change and no write per blocked request.
Limits therefore apply PER SERVER PROCESS (with N workers the real limit is up to N times higher) and are
forgotten on restart. That is acceptable for slowing down password guessing, spraying and mass sign-ups; it is
not a billing-grade quota.

Client address: whatever the ASGI server reports as the client. Uvicorn (default --proxy-headers) already replaces
the connecting address with the visitor's `X-Forwarded-For` address when the connection comes from 127.0.0.1, taking
the rightmost untrusted entry, so a same-PC tunnel such as cloudflared works and a forged header cannot win. This
module reads `X-Forwarded-For` ITSELF only when TRUSTED_PROXY_HOPS > 0 (for a proxy on another machine, or when
uvicorn runs with --no-proxy-headers), and then only the entry your own proxy added, counted from the right.
"""

import hashlib
import logging
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable

from fastapi import HTTPException, Request, status

from app.core.config import get_settings
from app.core.security import normalize_email, normalize_phone

log = logging.getLogger("healthspeak.ratelimit")

MAX_KEYS = 50_000  # memory bound: an attacker inventing keys cannot grow the table forever


class SlidingWindowLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic, max_keys: int = MAX_KEYS):
        self._clock = clock
        self._max_keys = max_keys
        self._hits: OrderedDict[tuple, deque[float]] = OrderedDict()
        self._lock = threading.Lock()

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()

    def _live(self, key: tuple, window: float, now: float) -> deque[float]:
        q = self._hits.get(key)
        if q is None:
            return deque()
        while q and q[0] <= now - window:
            q.popleft()
        if not q:
            del self._hits[key]
            return deque()
        return q

    def retry_after(self, key: tuple, limit: int, window: float) -> int:
        """Seconds until one more hit is allowed (0 = allowed now). Does not count anything."""
        with self._lock:
            now = self._clock()
            q = self._live(key, window, now)
            if len(q) < limit:
                return 0
            return max(1, int(q[0] + window - now) + 1)

    def hit(self, key: tuple, window: float) -> None:
        """Count one event for `key`."""
        with self._lock:
            now = self._clock()
            q = self._live(key, window, now)
            if not q:
                self._hits[key] = q
                if len(self._hits) > self._max_keys:
                    self._hits.popitem(last=False)  # forget the oldest key
            q.append(now)
            self._hits.move_to_end(key)

    def clear(self, key: tuple) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def check_and_hit(self, key: tuple, limit: int, window: float) -> int:
        """Count the event unless the limit is already reached. Returns 0 if allowed, else retry-after seconds."""
        wait = self.retry_after(key, limit, window)
        if wait == 0:
            self.hit(key, window)
        return wait


limiter = SlidingWindowLimiter()


def client_ip(request: Request) -> str:
    hops = get_settings().trusted_proxy_hops
    peer = request.client.host if request.client else "unknown"
    if hops > 0:
        parts = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
        if len(parts) >= hops:
            return parts[-hops]
    return peer


def too_many(bucket: str, wait: int) -> HTTPException:
    log.warning("rate limit hit: %s", bucket)  # never the address, name or number
    return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                         "Too many attempts. Please wait a few minutes and try again.",
                         headers={"Retry-After": str(wait)})


def enforce(bucket: str, request: Request, limit: int, window_seconds: int) -> None:
    """Allow `limit` requests per client address per window, else raise 429. No-op when disabled."""
    if not get_settings().rate_limit_enabled or limit <= 0:
        return
    wait = limiter.check_and_hit((bucket, client_ip(request)), limit, window_seconds)
    if wait:
        raise too_many(bucket, wait)


def source_account_key(request: Request, identifier: str) -> tuple:
    """(address, account) key for failed-login counting. The identifier is hashed so it is never kept readable."""
    ident = identifier.strip()
    if "@" in ident:
        canonical = normalize_email(ident)
    else:  # "98765 43210", "+91 98765-43210" and "09876543210"-style spellings are the same account
        canonical = normalize_phone(ident, get_settings().default_phone_country_code) or ident.lower()
    digest = hashlib.sha256(canonical.encode()).hexdigest()[:24]
    return ("login-fail", client_ip(request), digest)
