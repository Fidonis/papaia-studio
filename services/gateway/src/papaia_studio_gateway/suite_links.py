"""Studio's links to Flow and Data, read from the platform catalog (ADR-0091).

In the papaia stack an operator installs the modules and confirms their
pairings; nobody types addresses. The core publishes every installed module in
``platform/services.json``, so Studio finds its neighbours there:

* **Flow** is the entry with the audience ``flow`` that declares
  ``GET /api/v1/me/tasks``; the console address is the public address of its
  own user interface, if the catalog lists one.
* **Data** is the entry with the audience ``papaia-data``.
* The **exchange** uses the client the gateway signs people in with, at the
  realm's token endpoint. Every token gets exactly one audience.

Rules, in this order:

1. Explicit settings win: ``PAPAIA_STUDIO_FLOW_*`` and ``PAPAIA_STUDIO_DATA_*``
   work as before, with and without a catalog.
2. An explicit off wins as well: ``PAPAIA_STUDIO_FLOW_TASKS_ENABLED=false`` or
   ``PAPAIA_STUDIO_EGRESS_ENABLED=false`` keeps a listed Flow unused.
3. Otherwise the catalog decides, in the mode ``suite`` only.

Everything is read when it is asked for, never kept: installing, stopping or
removing a module takes effect without a restart of Studio. Outgoing mail and
web hooks do not belong here; their own switches govern them.

For the operator's ``doctor`` :meth:`SuiteLinks.states` says how each link stands,
and :class:`SuiteTransport` lets calls to Flow and Data trust the platform's own
CA (security profile ``kritis``, where the catalog names ``https`` addresses).

An entry counts only when its module owns the audience in the suite's register
of names (or the core provides it). An add-on that merely names the audience
``flow`` must never receive a person's token.

Two kinds of listed modules are treated as not connected, quietly for people and
named by ``doctor``: one whose list of approved callers (``azp``, from the
confirmed pairings) leaves the gateway out, and, under ``kritis``, one whose
address is not ``https``, because the person's token would travel in clear.
"""

from __future__ import annotations

import asyncio
import ssl
import time
from collections.abc import Callable
from typing import Final, Literal
from urllib.parse import urlsplit

import httpx
from papaia_kit.catalog import Catalog, Entry, State
from papaia_kit.names import lookup
from papaia_kit.tasks import serves_tasks
from papaia_kit.ui.address import DELEGATION_TARGET, target_url

from papaia_studio_gateway.config import Settings
from papaia_studio_gateway.controlplane import TokenExchangeConfig
from papaia_studio_gateway.data_client import DataMetrics
from papaia_studio_gateway.flow_steps import FlowTasksConfig
from papaia_studio_gateway.secrets import PLATFORM_OIDC_SECRET_REF

__all__ = [
    "DATA_AUDIENCE",
    "FLOW_AUDIENCE",
    "LinkStatus",
    "SuiteLinks",
    "SuiteTransport",
    "public_address",
]

#: How a link stands, for the operator: ``unreachable`` means no answer from the
#: address, ``refused`` that it does not answer as a healthy module, or that the
#: identity provider issued no token for it (the pairing is not confirmed).
#: ``insecure``: the profile ``kritis`` sends no token to an address without TLS.
LinkStatus = Literal["off", "absent", "stopped", "unreachable", "refused", "insecure", "reachable"]

FLOW_AUDIENCE: Final = "flow"
DATA_AUDIENCE: Final = "papaia-data"
#: Every address in the catalog answers here without a sign-in (kit contract).
_PROBE_PATH: Final = "/healthz"
#: 404 is an answer as well: the relay of Flow 0.1 forwards the module routes
#: only and knows no health check. It says nothing about the pairing.
_ANSWERS: Final = frozenset({200, 404})
_PROBE_TIMEOUT: Final = 3.0
_PROBE_SECONDS: Final = 10.0
#: Longest list of approved callers the catalog carries; a full one may be cut.
_AZP_MAX: Final = 100
_TOKEN_PATH: Final = "/protocol/openid-connect/token"  # noqa: S105 - a path


def _owned(entry: Entry, audience: str) -> bool:
    """Whether the module behind ``entry`` may receive tokens for ``audience``."""
    if entry.provider.startswith("core:"):
        return True
    registered = lookup(audience, "audience")
    return registered is not None and entry.provider == registered.owner


def _serving(catalog: Catalog, audience: str) -> list[Entry]:
    return [
        entry
        for entry in catalog.entries.values()
        if entry.data.get("audience") == audience
        and "address" in entry.data
        and _owned(entry, audience)
    ]


def public_address(catalog: Catalog, provider: str) -> str:
    """The public ``https`` address of a module's own interface, or an empty string."""
    for surface in sorted(catalog.surfaces, key=lambda s: (s.order, s.id)):
        entry = catalog.entry(surface.entry_id)
        if entry is None or entry.provider != provider:
            continue
        address = surface.public_url.rstrip("/")
        parts = urlsplit(address)
        if parts.scheme == "https" and parts.hostname and not parts.query and not parts.fragment:
            return address
    return ""


class SuiteLinks:
    """Where Flow and Data are right now, and how the gateway reaches them as the person."""

    def __init__(self, settings: Settings, catalog: Callable[[], Catalog | None]) -> None:
        self._settings = settings
        self._catalog = catalog
        #: The gateway's outbound client, for :meth:`states` only.
        self.client: httpx.AsyncClient | None = None
        self._refused: set[str] = set()
        self._seen: tuple[float, dict[str, LinkStatus]] | None = None
        self._probing = asyncio.Lock()

    def catalog(self) -> Catalog | None:
        """The platform catalog as it is now, or ``None`` outside the stack."""
        return self._catalog()

    def _switched_off(self, name: Literal["flow_tasks_enabled", "egress_enabled"]) -> bool:
        """The operator set the switch to false; the default false does not count."""
        return name in self._settings.model_fields_set and not getattr(self._settings, name)

    def _derived(self) -> Catalog | None:
        # Without the secret of the sign-in client no exchange can work.
        if self._settings.mode != "suite" or self._settings.oidc_client_secret is None:
            return None
        return self._catalog()

    def _exchange(self, audience: str) -> TokenExchangeConfig:
        return TokenExchangeConfig.model_validate(
            {
                "kind": "rfc8693",
                "token_endpoint": self._settings.oidc_issuer.rstrip("/") + _TOKEN_PATH,
                "client_id": self._settings.oidc_client_id,
                "client_secret_ref": PLATFORM_OIDC_SECRET_REF,
                "audience": audience,
            }
        )

    def _barred(self, entry: Entry) -> LinkStatus | None:
        """Why the gateway does not call a listed module with a person's token, if so."""
        if entry.state is State.STOPPED:
            return "stopped"
        address = urlsplit(str(entry.data.get("address", "")))
        if self.strict and address.scheme.lower() != "https":
            return "insecure"
        # Without the list nobody knows: an older core, or no pairing at all. The
        # identity provider then decides at the exchange.
        callers = entry.data.get("azp")
        if (
            isinstance(callers, list | tuple)
            and 0 < len(callers) < _AZP_MAX
            and self._settings.oidc_client_id not in callers
        ):
            return "refused"
        return None

    @property
    def strict(self) -> bool:
        """Whether a person's token may travel over ``https`` only (``kritis``)."""
        return self._settings.security_profile.strict

    def admits(self, entry: Entry) -> bool:
        """Whether the task list asks this module; a stopped one is named by its hint."""
        barred = self._barred(entry)
        if barred == "refused" and self._settings.flow_tasks_enabled:
            # Typed settings may use another client than the catalog knows.
            return True
        return barred in {None, "stopped"}

    # ------------------------------------------------------------------ Flow
    def _flow_entry(self) -> tuple[Catalog, Entry] | None:
        if self._switched_off("flow_tasks_enabled") or self._switched_off("egress_enabled"):
            return None
        catalog = self._derived()
        if catalog is None:
            return None
        entry = next((e for e in _serving(catalog, FLOW_AUDIENCE) if serves_tasks(e)), None)
        return None if entry is None else (catalog, entry)

    def flow_state(self) -> Literal["absent", "stopped", "ready"]:
        """``absent``: not installed, switched off or not connected; ``stopped``: not running."""
        if self._settings.flow_tasks_enabled:
            return "ready"
        found = self._flow_entry()
        if found is None:
            return "absent"
        barred = self._barred(found[1])
        if barred is None:
            return "ready"
        return "stopped" if barred == "stopped" else "absent"

    def flow(self) -> FlowTasksConfig | None:
        """Flow's address and exchange, or ``None`` while :meth:`flow_state` is not ``ready``."""
        settings = self._settings
        if settings.flow_tasks_enabled:
            # The settings validator guarantees every value when the flag is set.
            assert settings.flow_url and settings.flow_console_url  # noqa: S101
            return FlowTasksConfig(
                api_url=settings.flow_url,
                console_url=settings.flow_console_url.rstrip("/"),
                exchange=TokenExchangeConfig.model_validate(
                    {
                        "kind": "rfc8693",
                        "token_endpoint": settings.flow_token_endpoint,
                        "client_id": settings.flow_client_id,
                        "client_secret_ref": settings.flow_client_secret_ref,
                        "audience": settings.flow_audience,
                    }
                ),
            )
        found = self._flow_entry()
        if found is None or self._barred(found[1]) is not None:
            return None
        catalog, entry = found
        return FlowTasksConfig(
            api_url=str(entry.data["address"]),
            console_url=public_address(catalog, entry.provider),
            exchange=self._exchange(FLOW_AUDIENCE),
        )

    def delegation_page(self) -> str | None:
        """Where the person grants Flow the delegation, or ``None`` when nothing is listed."""
        catalog = self._catalog()
        if catalog is None or self.flow() is None:
            return None
        url = target_url(catalog, FLOW_AUDIENCE, DELEGATION_TARGET)
        return url if url is not None and url.startswith("https://") else None

    def flow_starts(self) -> bool:
        """Whether apps may start workflows; an explicitly closed exit stays closed."""
        return not self._switched_off("egress_enabled") and self.flow() is not None

    # ------------------------------------------------------------------ Data
    def data(self) -> DataMetrics | None:
        """Data's query API, or ``None`` while Data is not installed or stopped."""
        settings = self._settings
        if settings.data_configured:
            assert settings.data_url  # noqa: S101 - data_configured guarantees it
            return DataMetrics(
                data_url=settings.data_url,
                exchange=TokenExchangeConfig.model_validate(
                    {
                        "kind": "rfc8693",
                        "token_endpoint": settings.data_token_endpoint,
                        "client_id": settings.data_client_id,
                        "client_secret_ref": settings.data_client_secret_ref,
                        "audience": settings.data_audience,
                    }
                ),
                export_class_max=settings.data_export_class_max,
            )
        catalog = self._derived()
        if catalog is None:
            return None
        entry = next(iter(_serving(catalog, DATA_AUDIENCE)), None)
        if entry is None or self._barred(entry) is not None:
            return None
        return DataMetrics(
            data_url=str(entry.data["address"]),
            exchange=self._exchange(DATA_AUDIENCE),
            export_class_max=settings.data_export_class_max,
        )

    # ----------------------------------------------------------------- tasks
    def task_exchange(self) -> TokenExchangeConfig | None:
        """The exchange of the task list; its caller sets the one audience per source."""
        if self._settings.flow_tasks_enabled:
            configured = self.flow()
            assert configured is not None  # noqa: S101 - set explicitly
            exchange: TokenExchangeConfig = configured.exchange
            return exchange
        if self._switched_off("flow_tasks_enabled") or self._derived() is None:
            return None
        return self._exchange(FLOW_AUDIENCE)

    # -------------------------------------------------------------- operator
    def exchanged(self, audience: str, accepted: bool) -> None:
        """Remember whether the identity provider last issued a token for ``audience``."""
        if accepted:
            self._refused.discard(audience)
        else:
            self._refused.add(audience)

    def origins(self) -> frozenset[str]:
        """``host:port`` of Flow and Data as configured or listed right now."""
        flow, data = self.flow(), self.data()
        addresses = [flow.api_url if flow else "", data.data_url if data else ""]
        return frozenset(urlsplit(a).netloc.lower() for a in addresses if a)

    def _flow_status(self) -> LinkStatus:
        if self._switched_off("flow_tasks_enabled") or self._switched_off("egress_enabled"):
            return "off"
        found = self._flow_entry()
        return "absent" if found is None else self._barred(found[1]) or "absent"

    def _data_status(self) -> LinkStatus:
        catalog = self._derived()
        entries = [] if catalog is None else _serving(catalog, DATA_AUDIENCE)
        return "absent" if not entries else self._barred(entries[0]) or "absent"

    async def _probe(self, address: str, audience: str) -> LinkStatus:
        if self.client is None:
            return "unreachable"
        try:
            response = await self.client.get(
                address.rstrip("/") + _PROBE_PATH, timeout=_PROBE_TIMEOUT, follow_redirects=False
            )
        except httpx.HTTPError:
            return "unreachable"
        if response.status_code not in _ANSWERS or audience in self._refused:
            return "refused"
        return "reachable"

    async def states(self) -> dict[str, LinkStatus]:
        """How Flow and Data stand, asked without a token; reused for a few seconds."""
        async with self._probing:
            if self._seen is not None and time.monotonic() < self._seen[0]:
                return self._seen[1]
            flow, data = self.flow(), self.data()
            states: dict[str, LinkStatus] = {
                "flow": (
                    await self._probe(flow.api_url, FLOW_AUDIENCE) if flow else self._flow_status()
                ),
                "data": (
                    await self._probe(data.data_url, DATA_AUDIENCE) if data else self._data_status()
                ),
            }
            self._seen = (time.monotonic() + _PROBE_SECONDS, states)
            return states


class SuiteTransport(httpx.AsyncBaseTransport):
    """Checks Flow and Data against the platform CA, every other host as before.

    Under the security profile ``kritis`` the core lists Flow with an ``https``
    address whose certificate the suite PKI issued. That CA vouches for the
    addresses :meth:`SuiteLinks.origins` names and for nothing else.
    """

    def __init__(
        self,
        links: SuiteLinks,
        ca_file: str,
        inner: httpx.AsyncBaseTransport,
        platform: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._links = links
        self._inner = inner
        self._platform = platform or httpx.AsyncHTTPTransport(
            verify=ssl.create_default_context(cafile=ca_file)
        )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        """Send ``request`` over the transport its host belongs to."""
        url = request.url
        suite = url.scheme == "https" and url.netloc.decode("ascii").lower() in (
            self._links.origins()
        )
        return await (self._platform if suite else self._inner).handle_async_request(request)

    async def aclose(self) -> None:
        """Close both transports."""
        await self._platform.aclose()
        await self._inner.aclose()
