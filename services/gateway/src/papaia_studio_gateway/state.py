"""Cached control-plane state: kill switches, policy bundles and releases.

Kill switches must take effect within 2 seconds (spec section 6.5). The poller
asks the control plane for the kill-switch *version* every
``killswitch_poll_interval`` seconds (default 1) and refetches the full set
only when the version changed. The same version document carries a
``policy_version``; when it changes, cached policy bundles and releases are
dropped, so approvals, catalog edits and preset changes propagate on the same
timescale.

The version document also carries ``revocation_seq`` (M6, ADR-0036). When it
grows, the registered revocation listener fetches and applies the new feed
entries in the same poll cycle, so a deactivated person loses access within
about two seconds on every gateway replica.

Failing closed: if no successful poll happened for ``max_staleness`` seconds,
the gateway cannot know whether a kill switch was pulled and therefore refuses
every app call with ``unavailable`` until the control plane answers again.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any

from papaia_studio_core.channels import BuilderClients
from papaia_studio_core.decision import ReasonCode
from papaia_studio_core.policy import KillSwitchSet
from papaia_studio_gateway.config import MAX_RELEASE_CACHE_SECONDS
from papaia_studio_gateway.controlplane import (
    BuilderRegistration,
    ControlPlaneClient,
    ControlPlaneError,
    PolicyBundle,
    ReleaseDocument,
    ReleaseKilledError,
)
from papaia_studio_gateway.errors import ErrorCode, RpcError, error_for_reason

__all__ = [
    "MAX_RELEASE_CACHE_SECONDS",
    "KillSwitchListener",
    "PolicyState",
    "RevocationListener",
]

_LOG = logging.getLogger("papaia_studio.gateway.state")

KillSwitchListener = Callable[[KillSwitchSet, KillSwitchSet], Awaitable[None]]
#: Called with the control plane's current ``revocation_seq`` when it grew.
RevocationListener = Callable[[int], Awaitable[object]]


@dataclass(slots=True)
class _CachedRelease:
    release: ReleaseDocument
    fetched_at: float


#: Seconds an unresolvable release is answered from memory.
_MISSING_TTL = 5.0
#: Upper bound of cached entries per cache; the oldest entry goes first.
_CACHE_LIMIT = 20_000


def _bounded_put(cache: dict[Any, Any], key: Any, value: Any) -> None:
    """Insert into an insertion-ordered dict and drop the oldest beyond the bound."""
    cache.pop(key, None)
    cache[key] = value
    while len(cache) > _CACHE_LIMIT:
        cache.pop(next(iter(cache)))


class PolicyState:
    """Process-local cache of control-plane state with a background poller."""

    def __init__(
        self,
        client: ControlPlaneClient,
        *,
        poll_interval: float,
        max_staleness: float,
        release_ttl: float,
        bundle_ttl: float = 60.0,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = client
        self._interval = poll_interval
        self._max_staleness = max_staleness
        # Bounded whatever the caller passes: share decisions ride on this cache.
        self._release_ttl = min(release_ttl, MAX_RELEASE_CACHE_SECONDS)
        self._bundle_ttl = bundle_ttl
        self._now = monotonic
        self._switches = KillSwitchSet()
        self._policy_version: int | None = None
        self._last_ok: float | None = None
        self._bundles: dict[str, tuple[PolicyBundle, float]] = {}
        self._registries: dict[str, tuple[Mapping[str, BuilderRegistration], float]] = {}
        self._releases: dict[tuple[str, str, str, str], _CachedRelease] = {}
        #: Recently unresolvable releases (SR-09): random slugs must not turn
        #: into one control-plane lookup each.
        self._missing: dict[tuple[str, ...], float] = {}
        self._listeners: list[KillSwitchListener] = []
        self._revocation_listener: RevocationListener | None = None
        self._revocation_seq: int | None = None
        self._task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()

    # -- kill switches -----------------------------------------------------
    def add_listener(self, listener: KillSwitchListener) -> None:
        """Called with ``(old, new)`` whenever the active set changes."""
        self._listeners.append(listener)

    def set_revocation_listener(self, listener: RevocationListener) -> None:
        """Apply the revocation feed whenever ``revocation_seq`` grows."""
        self._revocation_listener = listener

    async def poll_once(self) -> None:
        """One poll cycle; raises :class:`ControlPlaneError` on failure."""
        async with self._lock:
            info = await self._client.killswitch_version()
            if info.version != self._switches.version or self._last_ok is None:
                document = await self._client.killswitches()
                old, new = self._switches, document.to_core()
                self._switches = new
                if old.switches != new.switches:
                    _LOG.info("kill switch set changed", extra={"version": new.version})
                    for listener in self._listeners:
                        await listener(old, new)
            if self._policy_version is not None and info.policy_version != self._policy_version:
                self._bundles.clear()
                self._registries.clear()
                self._releases.clear()
                self._missing.clear()
            self._policy_version = info.policy_version
            self._last_ok = self._now()
            if self._revocation_listener is not None and (
                self._revocation_seq is None or info.revocation_seq > self._revocation_seq
            ):
                # A failing feed must not make the kill-switch state stale;
                # the listener persists its own position and retries next cycle.
                try:
                    await self._revocation_listener(info.revocation_seq)
                    self._revocation_seq = info.revocation_seq
                except Exception:
                    _LOG.exception("revocation feed could not be applied")

    async def _run(self) -> None:
        while True:
            try:
                await self.poll_once()
            except ControlPlaneError as exc:
                _LOG.warning("kill switch poll failed", extra={"error": str(exc)})
            except Exception:  # pragma: no cover - keep the poller alive on bugs
                _LOG.exception("kill switch poll crashed")
            await asyncio.sleep(self._interval)

    def start(self) -> None:
        """Start the background poller (idempotent)."""
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(), name="papaia-studio-killswitch-poller")

    async def stop(self) -> None:
        """Stop the poller."""
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    def killswitches(self) -> KillSwitchSet:
        """The active set; fails closed when the last good poll is too old."""
        if self._last_ok is None or self._now() - self._last_ok > self._max_staleness:
            raise RpcError.gateway(
                ErrorCode.UNAVAILABLE, "kill switch state is stale", retry_after=2
            )
        return self._switches

    @property
    def healthy(self) -> bool:
        """True while kill-switch state is fresh (readiness probe)."""
        return self._last_ok is not None and self._now() - self._last_ok <= self._max_staleness

    # -- bundles and releases ----------------------------------------------
    def tenants(self) -> list[str]:
        """Tenants whose policy bundle this gateway has loaded (the ones it serves)."""
        return sorted(self._bundles)

    async def bundle(self, tenant: str) -> PolicyBundle:
        """Policy bundle of ``tenant`` (cached until the policy version changes)."""
        cached = self._bundles.get(tenant)
        if cached is not None and self._now() - cached[1] <= self._bundle_ttl:
            return cached[0]
        try:
            bundle = await self._client.policy_bundle(tenant)
        except ControlPlaneError as exc:
            raise RpcError.gateway(ErrorCode.UNAVAILABLE, str(exc), retry_after=2) from exc
        self._bundles[tenant] = (bundle, self._now())
        return bundle

    async def builder_clients(self, tenant: str) -> BuilderClients:
        """Whether ``tenant`` allows external builder clients (``builder_clients_enabled``).

        Fails closed like an app call: stale state, an unreachable control plane or
        an invalid preset give ``UNKNOWN``, which nobody may treat as allowed.
        """
        try:
            self.killswitches()  # raises when the last good poll is too old
            preset = (await self.bundle(tenant)).parsed_preset()
        except Exception as exc:  # noqa: BLE001 - whatever the reason, the switch is unread
            _LOG.warning("builder client switch unreadable", extra={"error": type(exc).__name__})
            return BuilderClients.UNKNOWN
        return BuilderClients.ON if preset.builder_clients_enabled else BuilderClients.OFF

    async def builder_registry(self, tenant: str) -> Mapping[str, BuilderRegistration] | None:
        """Registered chat clients of ``tenant`` by client id (ADR-0099), or ``None``.

        Kept as long as a policy bundle and dropped with it when the policy version
        changes. ``None`` means unread (stale state, unreachable control plane, an
        answer off the contract) and nobody may treat it as "nothing registered".
        """
        try:
            self.killswitches()  # raises when the last good poll is too old
            cached = self._registries.get(tenant)
            if cached is not None and self._now() - cached[1] <= self._bundle_ttl:
                return cached[0]
            version = self._policy_version
            registry = await self._client.builder_registry(tenant)
        except Exception as exc:  # noqa: BLE001 - whatever the reason, the registry is unread
            _LOG.warning("builder client registry unreadable", extra={"error": type(exc).__name__})
            return None
        if version == self._policy_version:
            # A poll that saw a newer policy meanwhile has cleared the cache: an answer
            # from before must not come back into it.
            self._registries[tenant] = (registry, self._now())
        return registry

    async def release(  # noqa: PLR0913 - keyword-only identity of one lookup
        self,
        *,
        tenant: str,
        slug: str,
        release_id: str,
        sub: str,
        assertion: str,
        groups: frozenset[str] = frozenset(),
    ) -> ReleaseDocument:
        """Resolve a release for one user; raises ``not_found`` when unknown or invisible.

        The cache key includes the subject because visibility is per user. The
        short "not resolvable" memory also includes the person's groups: a
        person just added to the group an app is shared with signs in again
        with new groups and must not get the answer remembered for the old ones.
        """
        key = (tenant, slug, release_id, sub)
        cached = self._releases.get(key)
        if cached is not None and self._now() - cached.fetched_at <= self._release_ttl:
            return cached.release
        missing_key = (*key, *sorted(groups))
        missing = self._missing.get(missing_key)
        if missing is not None and self._now() - missing <= _MISSING_TTL:
            raise RpcError.gateway(ErrorCode.NOT_FOUND, "release not resolvable")
        try:
            release = await self._client.resolve_release(
                tenant=tenant, slug=slug, release_id=release_id, assertion=assertion
            )
        except ReleaseKilledError as exc:
            # Not cached: lifting the switch must take effect on the next call.
            raise error_for_reason(ReasonCode.KILLED) from exc
        except ControlPlaneError as exc:
            raise RpcError.gateway(ErrorCode.UNAVAILABLE, str(exc), retry_after=2) from exc
        if release is None:
            _bounded_put(self._missing, missing_key, self._now())
            raise RpcError.gateway(ErrorCode.NOT_FOUND, "release not resolvable")
        _bounded_put(self._releases, key, _CachedRelease(release, self._now()))
        return release

    def forget_subject(self, tenant: str, sub: str) -> None:
        """Drop cached releases resolved for one person (group change, deactivation)."""
        for key in [k for k in self._releases if k[0] == tenant and k[3] == sub]:
            self._releases.pop(key, None)

    def forget_app(self, app_id: str) -> None:
        """Drop cached releases of one app (kill switch, revocation)."""
        for key in [k for k, v in self._releases.items() if v.release.app_id == app_id]:
            self._releases.pop(key, None)
