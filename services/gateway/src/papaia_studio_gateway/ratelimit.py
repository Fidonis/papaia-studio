"""Token-bucket rate limiting (spec section 5.3 rule 8).

Two buckets are consulted for every allowed call: one per user and app
(protects the platform from a runaway app instance in one browser) and one per
app (protects downstream systems from an app that many people use at once).

With ``PAPAIA_STUDIO_REDIS_URL`` the buckets live in Redis and are shared by all
replicas; the refill and take happen atomically in a Lua script. Without Redis
an in-memory limiter is used, which is correct for a single replica only (the
effective limit multiplies with the replica count); deployments with more
than one replica therefore configure Redis. The same in-memory buckets serve
as fallback while Redis is unreachable.
"""

from __future__ import annotations

import logging
import math
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

import redis.asyncio as redis_asyncio
from redis.asyncio.retry import Retry
from redis.backoff import ExponentialWithJitterBackoff
from redis.exceptions import RedisError

__all__ = [
    "BucketSpec",
    "MemoryRateLimiter",
    "RateLimiter",
    "RedisRateLimiter",
    "TakeResult",
    "redis_client",
]

_LOG = logging.getLogger("papaia_studio.gateway.ratelimit")
_MAX_MEMORY_BUCKETS = 100_000

#: Seconds a Redis connect or command may take before the call falls back to
#: local buckets. Every gated request waits for the limiter, so this is short.
REDIS_TIMEOUT = 1.0
#: Retries of a failed Redis command (the client default retries ten times
#: with growing pauses, which would stall every request while Redis is down).
REDIS_RETRIES = 1


def redis_client(url: str) -> redis_asyncio.Redis:
    """Redis client for the shared buckets: short timeouts, one quick retry."""
    return redis_asyncio.from_url(
        url,
        socket_timeout=REDIS_TIMEOUT,
        socket_connect_timeout=REDIS_TIMEOUT,
        retry=Retry(ExponentialWithJitterBackoff(cap=0.2, base=0.05), REDIS_RETRIES),
    )


@dataclass(frozen=True, slots=True)
class BucketSpec:
    """Refill rate (tokens per second) and capacity (burst)."""

    rate: float
    burst: int

    def __post_init__(self) -> None:
        if self.rate <= 0 or self.burst < 1:
            raise ValueError("rate must be positive and burst at least 1")


@dataclass(frozen=True, slots=True)
class TakeResult:
    """Outcome of taking one token; ``retry_after`` in whole seconds when denied."""

    allowed: bool
    retry_after: int = 0


class RateLimiter(Protocol):
    """Takes one token from a named bucket."""

    async def take(self, key: str, spec: BucketSpec) -> TakeResult:
        """Take one token from bucket ``key``."""
        ...


def _retry_after(missing: float, rate: float) -> int:
    return max(1, math.ceil(missing / rate))


class MemoryRateLimiter:
    """In-process buckets with LRU eviction (single replica only)."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._buckets: OrderedDict[str, tuple[float, float]] = OrderedDict()

    async def take(self, key: str, spec: BucketSpec) -> TakeResult:
        """Refill by elapsed time, then take one token if available."""
        now = self._clock()
        tokens, stamp = self._buckets.get(key, (float(spec.burst), now))
        tokens = min(float(spec.burst), tokens + (now - stamp) * spec.rate)
        if tokens >= 1.0:
            self._buckets[key] = (tokens - 1.0, now)
            self._buckets.move_to_end(key)
            self._evict()
            return TakeResult(True)
        self._buckets[key] = (tokens, now)
        self._buckets.move_to_end(key)
        self._evict()
        return TakeResult(False, _retry_after(1.0 - tokens, spec.rate))

    def _evict(self) -> None:
        while len(self._buckets) > _MAX_MEMORY_BUCKETS:
            self._buckets.popitem(last=False)


# KEYS[1] = bucket key; ARGV = rate, burst, now (seconds, float), ttl (seconds)
_LUA = """
local data = redis.call('HMGET', KEYS[1], 't', 's')
local rate = tonumber(ARGV[1])
local burst = tonumber(ARGV[2])
local now = tonumber(ARGV[3])
local tokens = tonumber(data[1])
local stamp = tonumber(data[2])
if tokens == nil then tokens = burst; stamp = now end
tokens = math.min(burst, tokens + math.max(0, now - stamp) * rate)
local allowed = 0
if tokens >= 1 then tokens = tokens - 1; allowed = 1 end
redis.call('HSET', KEYS[1], 't', tostring(tokens), 's', tostring(now))
redis.call('EXPIRE', KEYS[1], tonumber(ARGV[4]))
return {allowed, tostring(tokens)}
"""


class RedisRateLimiter:
    """Buckets shared through Redis (atomic Lua script), with a local fallback.

    When Redis is unreachable the replica keeps limiting with in-memory
    buckets instead of failing every call: rate limits protect availability,
    not confidentiality, and per-replica buckets still bound the load (by the
    number of replicas). The outage is logged once per transition.
    """

    def __init__(
        self,
        client: Any,
        clock: Callable[[], float] = time.time,
        *,
        fallback: RateLimiter | None = None,
    ) -> None:
        self._client = client
        self._clock = clock
        self._script = client.register_script(_LUA)
        self._fallback = fallback or MemoryRateLimiter(clock=clock)
        self._degraded = False

    async def take(self, key: str, spec: BucketSpec) -> TakeResult:
        """Take one token from the shared bucket (local bucket while Redis is down)."""
        ttl = max(1, math.ceil(spec.burst / spec.rate) + 1)
        try:
            allowed, tokens = await self._script(
                keys=[f"papaia-studio:rl:{key}"], args=[spec.rate, spec.burst, self._clock(), ttl]
            )
        except (OSError, RedisError):
            if not self._degraded:
                _LOG.warning("redis unavailable; rate limits fall back to local buckets")
                self._degraded = True
            return await self._fallback.take(key, spec)
        if self._degraded:
            _LOG.info("redis reachable again; shared rate limits restored")
            self._degraded = False
        if int(allowed) == 1:
            return TakeResult(True)
        return TakeResult(False, _retry_after(1.0 - float(tokens), spec.rate))
