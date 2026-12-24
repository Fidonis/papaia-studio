"""'Meine Aufgaben' of the console: one list and one count (STU-22, PLT-81, RE-71).

Studio shows the same list and the same count as the personal area and Flow.
They are merged in exactly one place, the kit collector ``pk_tasks.collect()``;
this module only feeds it and shapes its result for the console:

* **Studio's own tasks** are read in process (``LocalSource``): the bodies of
  the control plane's ``GET /api/v1/me/tasks`` and ``/summary`` for the
  signed-in person, with the same principal assertion the API proxy sends.
  The control plane decides what the person sees.
* **Flow, Data and every other module with the task routes** are read where the
  platform catalog (``platform/services.json``) lists them. The person's token of this session
  is exchanged once per source for exactly that source's audience (RFC 8693,
  through the token-endpoint allowlist and the per-session cache of every
  exchange); an audience that is no task source of this very catalog is
  refused before the issuer is asked. Only the two task routes are read, without redirects.
* A source that is stopped, unreachable or answers outside the contract is
  left out and named in the hint line of the kit; no older answer is shown in
  its place. A source the catalog does not list gets no hint (STU-22-A5).
* **Data without a network path** is left out silently: the core joins no
  network between Studio and Data yet, so its host name does not resolve and a
  hint would stay on the page for good, with nobody able to act on it.
* **A module without a confirmed pairing** is left out silently as well: the
  catalog's list of approved callers does not name Studio, or the identity
  provider issues no token for the audience. The operator's ``doctor`` says so.
* Under the profile ``kritis`` a source without ``https`` is never asked: the
  person's token would travel in clear.

Nothing is kept between requests. The answer carries each item's title in
both languages, its module and where it opens: a console path, the Manager's
role page, or an ``https`` address in the module's own interface from the
catalog. An item without such an address names its module instead of a link
(STU-22-A3). Item contents and tokens are never logged.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import re
import socket
import time
from collections.abc import Awaitable, Callable, Collection, Coroutine, Mapping
from dataclasses import dataclass, replace
from typing import Any, Final
from urllib.parse import urlsplit

import httpx
from papaia_kit import tasks as pk_tasks
from papaia_kit.catalog import Catalog, Entry, default_lifetime
from papaia_kit.errors import ErrorClass, normalize_correlation_id
from papaia_kit.exchange import ExchangedToken, ExchangeError

from papaia_studio_core.observability import REQUEST_ID_HEADER
from papaia_studio_gateway.controlplane import TokenExchangeConfig
from papaia_studio_gateway.errors import ErrorCode, RpcError
from papaia_studio_gateway.suite_links import public_address
from papaia_studio_gateway.token_exchange import ExchangeNotAllowedError, TokenExchangeError

__all__ = ["LANGS", "OWN", "HostCheck", "MyTasks", "SessionExchanger", "shown_item"]

_LOG = logging.getLogger("papaia_studio.gateway.my_tasks")

OWN: Final = "studio"
_DATA: Final = "data"
LANGS: Final = ("de", "en")
_OWN_ONLY: Final = tuple(s for s in pk_tasks.SOURCES if s.name == OWN)
#: Flow's task ids; a step served by a Studio app opens at ``/tasks/<id>`` (S-18).
_STUDIO_TASK = re.compile(r"^flow:task:([0-9]{1,18})$")
_TASKS_PATH: Final = "/api/v1/me/tasks"
_SUMMARY_PATH: Final = "/api/v1/me/tasks/summary"
_EXCHANGE_GRACE = 1.0
#: How long the answer "this host name resolves" is reused.
_HOST_SECONDS: Final = 60.0
#: Exchanged tokens are cached per session for at most this long (spec S-04 no. 5).
_TOKEN_SECONDS = 60.0


def _empty_catalog() -> Catalog:
    return Catalog("", "", {}, (), {}, default_lifetime(None))


class HostCheck:
    """Whether a host name resolves on the gateway's networks, reused for a minute."""

    def __init__(
        self,
        resolve: Callable[[str], object] = lambda host: socket.getaddrinfo(host, None),
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._resolve = resolve
        self._clock = clock
        self._known: dict[str, tuple[bool, float]] = {}

    def __call__(self, host: str) -> bool:
        """Blocking; called from a worker thread."""
        known = self._known.get(host)
        if known is not None and self._clock() < known[1]:
            return known[0]
        try:
            self._resolve(host)
        except (OSError, UnicodeError):
            found = False
        else:
            found = True
        self._known = {host: (found, self._clock() + _HOST_SECONDS)}
        return found


class SessionExchanger:
    """The kit's ``Exchanger`` over the gateway's per-session exchange.

    ``exchange`` runs on the event loop (allowlist, cache, revocation
    handling); this adapter is called from the collector's worker threads.
    Only ``audiences`` and the session's own token are accepted. A
    refusal of the person's sign-in becomes the kit's ``unauthenticated``, so
    the collector raises it instead of hiding it behind a hint.
    """

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        exchange: Callable[[str], Coroutine[Any, Any, str]],
        *,
        subject_token: str,
        sub: str,
        audiences: Collection[str],
        timeout: float,
        clock: Callable[[], float] = time.time,
        on_exchange: Callable[[str, bool], None] = lambda _audience, _accepted: None,
    ) -> None:
        self._loop = loop
        self._exchange = exchange
        self._subject = subject_token
        self._sub = sub
        self._audiences = frozenset(audiences)
        self._on_exchange = on_exchange
        self._timeout = timeout
        self._clock = clock
        #: Audiences the identity provider gives Studio no token for.
        self.not_allowed: set[str] = set()

    def __repr__(self) -> str:
        return "<SessionExchanger>"

    def exchange(
        self, subject_token: str, audience: str, *, correlation_id: str | None = None
    ) -> ExchangedToken:
        cid = normalize_correlation_id(correlation_id)
        if audience not in self._audiences:
            raise ExchangeError(
                ErrorClass.FORBIDDEN_OR_NOT_FOUND,
                "audience_not_a_task_source",
                audience=None,
                correlation_id=cid,
            )
        if not hmac.compare_digest(subject_token.encode(), self._subject.encode()):
            raise ExchangeError(
                ErrorClass.UNAUTHENTICATED, "foreign_subject", audience=audience, correlation_id=cid
            )
        try:
            future = asyncio.run_coroutine_threadsafe(self._exchange(audience), self._loop)
        except RuntimeError:
            raise ExchangeError(
                ErrorClass.UPSTREAM_UNAVAILABLE,
                "loop_closed",
                audience=audience,
                correlation_id=cid,
            ) from None
        try:
            token = future.result(self._timeout + _EXCHANGE_GRACE)
        except TimeoutError:
            future.cancel()
            raise ExchangeError(
                ErrorClass.UPSTREAM_UNAVAILABLE, "timeout", audience=audience, correlation_id=cid
            ) from None
        except RpcError as exc:
            ended = exc.code is ErrorCode.SESSION_EXPIRED
            raise ExchangeError(
                ErrorClass.UNAUTHENTICATED if ended else ErrorClass.UPSTREAM_UNAVAILABLE,
                "session_expired" if ended else "exchange_refused",
                audience=audience,
                correlation_id=cid,
            ) from None
        except Exception as exc:  # noqa: BLE001 - every other failure: the source is unavailable
            if isinstance(exc, TokenExchangeError):
                self._on_exchange(audience, False)
            if isinstance(exc, ExchangeNotAllowedError):
                self.not_allowed.add(audience)
            raise ExchangeError(
                ErrorClass.UPSTREAM_UNAVAILABLE,
                f"exchange_{type(exc).__name__}"[:64],
                audience=audience,
                correlation_id=cid,
            ) from None
        self._on_exchange(audience, True)
        return ExchangedToken(
            access_token=token,
            audience=audience,
            sub=self._sub,
            expires_at=self._clock() + _TOKEN_SECONDS,
            correlation_id=cid,
        )


class _LoopGet:
    """The collector's transport over the gateway's HTTP client and event loop."""

    def __init__(self, http: httpx.AsyncClient, loop: asyncio.AbstractEventLoop) -> None:
        self._http = http
        self._loop = loop

    async def _get(self, url: str, headers: Mapping[str, str], seconds: float) -> tuple[int, bytes]:
        try:
            async with self._http.stream(
                "GET",
                url,
                headers={**headers, "Accept": "application/json"},
                timeout=seconds,
                follow_redirects=False,
            ) as response:
                body = b""
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) > pk_tasks.MAX_BODY:
                        raise OSError("task source answer too large")
                return response.status_code, body
        except httpx.HTTPError as exc:
            raise OSError(f"task source unreachable: {type(exc).__name__}") from None

    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> tuple[int, bytes]:
        if urlsplit(url).scheme not in ("http", "https"):
            raise OSError("task route must use http or https")
        try:
            future = asyncio.run_coroutine_threadsafe(self._get(url, headers, timeout), self._loop)
        except RuntimeError:
            raise OSError("event loop closed") from None
        try:
            return future.result(timeout + _EXCHANGE_GRACE)
        except TimeoutError:
            future.cancel()
            raise OSError("task source timed out") from None


def _serving_entry(catalog: Catalog, source: pk_tasks.TaskSource) -> Entry | None:
    """The catalog entry behind ``source``: named by the source, else found by its audience."""
    if source.entry is not None:
        return catalog.entry(source.entry)
    entries = [e for e in catalog.entries.values() if e.data.get("audience") == source.audience]
    return next((e for e in entries if pk_tasks.serves_tasks(e)), entries[0] if entries else None)


def _ui_address(catalog: Catalog, name: str) -> str | None:
    """The ``https`` address of the user interface of the source ``name``, if listed."""
    source = next((s for s in pk_tasks.task_sources(catalog) if s.name == name), None)
    entry = None if source is None else _serving_entry(catalog, source)
    return None if entry is None else public_address(catalog, entry.provider) or None


def _studio_step(task_id: str, item: Mapping[str, Any]) -> str:
    """The console page of a step a Studio app serves; for an absent person as their deputy."""
    ref = item.get("ref")
    deputy = isinstance(ref, Mapping) and ref.get("on_behalf_of")
    return f"/tasks/{task_id}?deputy=1" if deputy else f"/tasks/{task_id}"


def _link(item: Mapping[str, Any], catalog: Catalog) -> dict[str, str] | None:
    """Where the console opens the item, or ``None`` when only its module can say."""
    source = str(item["source"])
    href = str(item["href"])
    opens = item.get("open_in")
    if isinstance(opens, Mapping):
        if opens.get("module") == "manager":
            return {"kind": "manager"}
        if opens.get("module") == OWN and opens.get("target") == "task":
            match = _STUDIO_TASK.fullmatch(str(opens.get("id", "")))
            if match is not None:
                return {"kind": "studio", "path": _studio_step(match.group(1), item)}
    if source == OWN:
        return {"kind": "studio", "path": href}
    base = _ui_address(catalog, source)
    return None if base is None else {"kind": "module", "url": base + href}


def shown_item(
    item: Mapping[str, Any],
    catalog: Catalog,
    label: Callable[[str, str], str] = lambda name, _lang: name,
) -> dict[str, Any]:
    """One item as the console shows it: no ``ref``, no deciding action.

    ``label`` gives the display name of a source in a language (``Collected.label``).
    """
    source = str(item["source"])
    title = item["title"]
    return {
        "id": item["id"],
        "source": source,
        "source_label": label(source, "de"),
        #: Flow, Data and Studio are named alike; an add-on may translate its name.
        "source_labels": {lang: label(source, lang) for lang in LANGS},
        "kind": item["kind"],
        "title": {lang: title[lang] for lang in LANGS if lang in title},
        "subject": item.get("subject"),
        "folder": item.get("folder"),
        "created_at": item.get("created_at"),
        "due_at": item.get("due_at"),
        "risk_level": item.get("risk_level"),
        "link": _link(item, catalog),
    }


@dataclass(frozen=True, slots=True)
class _Own:
    tasks: object
    summary: object


class MyTasks:
    """Collects 'Meine Aufgaben' for one console session at a time.

    ``catalog`` returns the platform catalog (``None``: Studio stand-alone,
    the list is Studio's own); ``exchange`` returns the gateway's client and
    token endpoint for the other sources (``None``: Studio's own list only).
    Both are asked at every call, so an installed or removed module takes
    effect without a restart. ``resolves`` tells whether a host name resolves,
    ``on_exchange`` learns whether a token for an audience was issued. ``admits``
    says whether a listed module is asked at all, ``require_https`` whether a
    token may only travel over TLS.
    """

    def __init__(
        self,
        http: httpx.AsyncClient,
        *,
        catalog: Callable[[], Catalog | None],
        exchange: Callable[[], TokenExchangeConfig | None],
        timeout: float = 5.0,
        resolves: Callable[[str], bool] | None = None,
        on_exchange: Callable[[str, bool], None] = lambda _audience, _accepted: None,
        admits: Callable[[Entry], bool] = lambda _entry: True,
        require_https: bool = False,
    ) -> None:
        self._http = http
        self._admits = admits
        self._require_https = require_https
        self._catalog = catalog
        self._exchange = exchange
        self._timeout = timeout
        self._on_exchange = on_exchange
        self._resolves = resolves if resolves is not None else HostCheck()

    def exchange_config(self, audience: str) -> TokenExchangeConfig:
        """The exchange settings for one task source's audience."""
        exchange = self._exchange()
        if exchange is None:
            raise RpcError.gateway(ErrorCode.UNAVAILABLE, "task source exchange not configured")
        # Exactly one audience per token; which ones, the exchanger decides.
        return exchange.model_copy(update={"audience": audience})

    def _reachable(self, catalog: Catalog, source: pk_tasks.TaskSource) -> bool:
        """False for a module Studio may not ask, and for Data while its host leads nowhere."""
        entry = _serving_entry(catalog, source)
        if source.name != OWN and entry is not None and not self._admits(entry):
            _LOG.debug("task source not connected: %s", source.name)
            return False
        if source.name != _DATA:
            return True
        host = urlsplit(str(entry.data.get("address", ""))).hostname if entry else None
        return host is None or self._resolves(host)

    def _sources(self, catalog: Catalog) -> tuple[pk_tasks.TaskSource, ...]:
        return tuple(s for s in pk_tasks.task_sources(catalog) if self._reachable(catalog, s))

    async def read_own(self, client: httpx.AsyncClient, assertion: str, request_id: str) -> _Own:
        """The control plane's answers for the person behind ``assertion``.

        Raises ``LookupError`` when they could not be read; the collector then
        names Studio in its hint line.
        """
        headers = {
            "X-Papaia-Studio-Principal": assertion,
            REQUEST_ID_HEADER: request_id,
            "Accept": "application/json",
        }
        bodies: list[object] = []
        for path in (_TASKS_PATH, _SUMMARY_PATH):
            try:
                response = await client.get(
                    path, headers=headers, timeout=self._timeout, follow_redirects=False
                )
            except httpx.HTTPError as exc:
                raise LookupError(f"control plane unreachable: {type(exc).__name__}") from None
            if response.status_code != 200:  # noqa: PLR2004
                raise LookupError(f"control plane answered {response.status_code}")
            try:
                bodies.append(json.loads(response.content))
            except ValueError:
                raise LookupError("control plane answer is not JSON") from None
        return _Own(bodies[0], bodies[1])

    async def collect(
        self,
        own: Callable[[], Awaitable[_Own]],
        *,
        subject_token: Callable[[], str],
        sub: str,
        exchange: Callable[[str], Coroutine[Any, Any, str]],
        correlation_id: str,
    ) -> dict[str, Any]:
        """The person's list, count and hint lines.

        ``subject_token`` returns the session's own IdP token (called only
        when another source is read); ``exchange`` exchanges it for one
        audience. Raises ``ExchangeError`` when the person's sign-in is no
        longer valid.
        """
        try:
            own_answer: _Own | None = await own()
        except LookupError as exc:
            _LOG.info("own tasks unavailable: %s correlation_id=%s", exc, correlation_id)
            own_answer = None

        def read(part: str) -> object:
            if own_answer is None:
                raise LookupError("own task routes unavailable")
            return getattr(own_answer, part)

        local = pk_tasks.LocalSource(
            OWN, tasks=lambda: read("tasks"), summary=lambda: read("summary")
        )
        catalog = self._catalog() if self._exchange() is not None else None
        sources = _OWN_ONLY
        if catalog is not None:
            sources = await asyncio.to_thread(self._sources, catalog)
        catalog = catalog if catalog is not None else _empty_catalog()
        loop = asyncio.get_running_loop()
        token = subject_token() if len(sources) > 1 else ""
        exchanger = SessionExchanger(
            loop,
            exchange,
            subject_token=token,
            sub=sub,
            audiences=[s.audience for s in sources if s.name != OWN],
            timeout=self._timeout,
            on_exchange=self._on_exchange,
        )
        result = await asyncio.to_thread(
            pk_tasks.collect,
            token,
            catalog=catalog,
            exchange=exchanger,
            http=_LoopGet(self._http, loop),
            local=local,
            sources=sources,
            correlation_id=correlation_id,
            timeout=self._timeout,
            require_https=self._require_https,
        )
        if exchanger.not_allowed:
            # Not connected is no outage: nobody who reads the list can change it.
            result = replace(
                result,
                unavailable=tuple(
                    s for s in result.unavailable if s.audience not in exchanger.not_allowed
                ),
            )
        _LOG.info(
            "my tasks: %d items, unavailable=%s correlation_id=%s",
            len(result.tasks),
            ",".join(s.name for s in result.unavailable) or "-",
            correlation_id,
        )
        return {
            "tasks": [shown_item(item, catalog, result.label) for item in result.tasks],
            "count": result.count,
            "overdue": result.overdue,
            "unavailable": [s.name for s in result.unavailable],
            "hints": {lang: list(result.hints(lang)) for lang in LANGS},
        }
