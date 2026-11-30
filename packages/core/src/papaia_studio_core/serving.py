"""Graceful drain of the HTTP services (ADR-0067).

On the first ``SIGTERM`` or ``SIGINT`` a service marks itself *draining*:
``/readyz`` answers ``503`` with the status ``draining``, so the load balancer
or the orchestrator stops routing new requests to it. After
``PAPAIA_STUDIO_DRAIN_DELAY_S`` (default 5 s; the time a balancer needs to see
the failed probe) the listener closes and the requests in flight are finished,
at most ``PAPAIA_STUDIO_SHUTDOWN_TIMEOUT_S`` (default 20 s). A second signal
stops at once.

The ASGI server would otherwise take ``SIGTERM`` itself and close its
listener immediately, before the service could report that it drains;
:func:`serve` therefore takes the signal handling over. The ASGI server is
imported lazily, so this pure library gains no dependency: every service
that calls :func:`serve` depends on it already.

A service may open further listeners on the same application (the gateway's
internal TLS port, ADR-0073). They follow the first one: they share its drain
state, never take the signals themselves and close together with it.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
from collections.abc import Generator, Mapping, Sequence
from dataclasses import dataclass
from types import FrameType
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import uvicorn

__all__ = [
    "DEFAULT_DRAIN_DELAY_S",
    "DEFAULT_SHUTDOWN_TIMEOUT_S",
    "DrainState",
    "drain_state",
    "drain_timings",
    "serve",
]

logger = logging.getLogger(__name__)

DEFAULT_DRAIN_DELAY_S = 5.0
DEFAULT_SHUTDOWN_TIMEOUT_S = 20
_MAX_DRAIN_DELAY_S = 60.0
_MAX_SHUTDOWN_TIMEOUT_S = 300


@dataclass
class DrainState:
    """Whether this process is draining; read by the readiness probes."""

    draining: bool = False

    def begin(self) -> bool:
        """Mark the process draining; ``False`` when it already was."""
        if self.draining:
            return False
        self.draining = True
        return True

    def reset(self) -> None:
        """Back to serving (tests only: a process never leaves the draining state)."""
        self.draining = False


_STATE = DrainState()


def drain_state() -> DrainState:
    """The drain state of this process (one per process, shared by all probes)."""
    return _STATE


def drain_timings(env: Mapping[str, str], prefix: str = "PAPAIA_STUDIO_") -> tuple[float, int]:
    """``(drain delay, shutdown timeout)`` from the environment, validated.

    An invalid value refuses the start instead of falling back silently.
    """
    raw_delay = env.get(f"{prefix}DRAIN_DELAY_S", "") or str(DEFAULT_DRAIN_DELAY_S)
    raw_timeout = env.get(f"{prefix}SHUTDOWN_TIMEOUT_S", "") or str(DEFAULT_SHUTDOWN_TIMEOUT_S)
    try:
        delay = float(raw_delay)
        timeout = int(raw_timeout)
    except ValueError as exc:
        raise ValueError(f"{prefix}DRAIN_DELAY_S and _SHUTDOWN_TIMEOUT_S must be numbers") from exc
    if not 0 <= delay <= _MAX_DRAIN_DELAY_S:
        raise ValueError(f"{prefix}DRAIN_DELAY_S must be between 0 and {_MAX_DRAIN_DELAY_S:g}")
    if not 1 <= timeout <= _MAX_SHUTDOWN_TIMEOUT_S:
        raise ValueError(f"{prefix}SHUTDOWN_TIMEOUT_S must be between 1 and 300")
    return delay, timeout


def _follower_server(config: uvicorn.Config) -> uvicorn.Server:
    import uvicorn  # noqa: PLC0415 - see the module docstring

    class FollowerServer(uvicorn.Server):
        """A further listener: the first server owns the signals and stops it."""

        @contextlib.contextmanager
        def capture_signals(self) -> Generator[None]:
            yield

    return FollowerServer(config)


def _draining_server(
    config: uvicorn.Config,
    state: DrainState,
    delay: float,
    followers: Sequence[uvicorn.Server] = (),
) -> uvicorn.Server:
    import uvicorn  # noqa: PLC0415 - see the module docstring

    class DrainingServer(uvicorn.Server):
        """Marks the process draining on the first signal and stops after the delay."""

        def handle_exit(self, sig: int, frame: FrameType | None) -> None:  # noqa: ARG002
            if not state.begin():
                logger.warning("second stop signal: stopping at once")
                self.should_exit = True
                self.force_exit = True
                for follower in followers:
                    follower.should_exit = True
                    follower.force_exit = True
                return
            logger.info(
                "stop signal %s: draining, closing the listener in %.1f s",
                signal.Signals(sig).name,
                delay,
            )
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:  # pragma: no cover - signal outside the loop
                self.should_exit = True
                return
            # Thread-safe scheduling wakes the loop from inside the signal handler.
            loop.call_soon_threadsafe(loop.call_later, delay, self._stop)

        def _stop(self) -> None:
            self.should_exit = True
            for follower in followers:
                follower.should_exit = True

    return DrainingServer(config)


async def serve(
    app: Any,
    *,
    delay: float = DEFAULT_DRAIN_DELAY_S,
    shutdown_timeout: int = DEFAULT_SHUTDOWN_TIMEOUT_S,
    state: DrainState | None = None,
    extra_listeners: Sequence[tuple[Any, Mapping[str, Any]]] = (),
    **options: Any,
) -> None:
    """Serve ``app`` with uvicorn and drain on the first stop signal.

    ``extra_listeners`` are ``(app, options)`` pairs for further listeners in
    the same process; their options override ``options`` (typically port and
    TLS). They run without lifespan events (the first listener owns them) and
    stop with the first listener.
    """
    import uvicorn  # noqa: PLC0415 - see the module docstring

    config = uvicorn.Config(app, timeout_graceful_shutdown=shutdown_timeout, **options)
    followers = [
        _follower_server(
            uvicorn.Config(
                extra_app,
                timeout_graceful_shutdown=shutdown_timeout,
                **{**options, **extra, "lifespan": "off"},
            )
        )
        for extra_app, extra in extra_listeners
    ]
    primary = _draining_server(config, state or _STATE, delay, followers)

    async def run_primary() -> None:
        try:
            await primary.serve()
        finally:
            for follower in followers:
                follower.should_exit = True

    await asyncio.gather(run_primary(), *(follower.serve() for follower in followers))
