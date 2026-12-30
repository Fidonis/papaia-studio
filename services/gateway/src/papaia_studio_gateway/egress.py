"""Egress delivery: workflow webhooks (spec principle 4, ADR-0020).

Every egress channel is its own classified permission
(``egress:<channel>/<target>``). Before anything is delivered:

1. the core policy decides the scope (declared, approved, kill switches,
   preset ``egress_max_class`` against the frame label);
2. the target must be on the administrator's allowlist in the policy bundle;
3. the frame label must not exceed the target's own ``max_class``;
4. group-restricted data (reader clauses) may only go to targets whose
   ``audience_groups`` all satisfy every clause; a target with an unknown
   audience receives no restricted data at all.

Delivery (``workflow`` channel): one ``POST`` of a JSON envelope to the
target URL with a short-lived gateway token (``aud`` = ``egress:<channel>/
<target>``) so the receiver can verify the sender against the JWKS. No
redirects are followed, the response body is discarded (egress must not
become an inflow channel that bypasses labels), and only the status code is
reported back. Mail and web search are not delivered in this release; the
gate refuses them explicitly.

Delivery (``flow`` channel, ADR-0071): the person's token, exchanged for the
audience of the target's connector, starts a run of the target's workflow
(``POST /api/v1/runs``) or sends its one signal (``POST /api/v1/workflows/
{name}/signals``). The app chooses neither workflow nor signal. Of the answer
only the run id and its state (start) or the number of woken runs (signal)
come back, as typed values. Flow's module relay requires an
``Idempotency-Key`` on every write; the gateway derives it from the call, so
a repeated request of the same call starts no second run. The origin label
(``X-Papaia-Origin-Label: Studio / <app>``, plain ASCII, see
``flow_steps.origin_label``) tells Flow where the run came from. A target
without an address of its own uses the platform's Flow (ADR-0092); the channel
is then open without the switch, which keeps governing webhooks and mail.
Every delivery carries the correlation id of the request, the one in Studio's
audit row.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import quote

import httpx
from papaia_kit.correlation import correlation_headers

from papaia_studio_core.classes import parse_data_class
from papaia_studio_core.scopes import Scope, ScopeKind
from papaia_studio_gateway.controlplane import EgressTargetConfig, PolicyBundle
from papaia_studio_gateway.correlation import current_correlation_id
from papaia_studio_gateway.flow_steps import RUN_ID_PATTERN, FlowRefusal, read_refusal
from papaia_studio_gateway.ifc import IfcReason, Label

__all__ = [
    "MAX_EGRESS_BYTES",
    "EgressDeliveryError",
    "EgressGate",
    "EgressNotAllowedError",
    "EgressPayloadError",
    "FlowRefusedError",
    "FlowResult",
    "flow_request",
]

MAX_EGRESS_BYTES = 256 * 1024


class EgressNotAllowedError(PermissionError):
    """The target or the data may not leave; ``reason`` is an :class:`IfcReason`."""

    def __init__(self, reason: IfcReason, message: str) -> None:
        super().__init__(message)
        self.reason = reason


class EgressDeliveryError(RuntimeError):
    """The target could not be reached or refused the delivery.

    ``sent`` is ``False`` only when it is certain that no request left: the
    connection never stood. A lost answer says nothing about what the target did.
    """

    def __init__(self, message: str, *, sent: bool = True) -> None:
        super().__init__(message)
        self.sent = sent


class EgressPayloadError(ValueError):
    """The app's payload does not fit the target (for example a signal without correlation)."""


class FlowRefusedError(PermissionError):
    """Flow refused the person (``forbidden``), the input (``input``) or the start
    for a reason of its own (``refused``, see ``flow_steps.FLOW_REASONS``)."""

    def __init__(self, kind: str, refusal: FlowRefusal | None = None) -> None:
        super().__init__(kind)
        self.kind = kind
        self.refusal = refusal if refusal is not None else FlowRefusal(None, None)


class EgressGate:
    """Allowlist and label checks plus delivery of egress payloads."""

    def __init__(
        self,
        *,
        enabled: bool,
        http: httpx.AsyncClient | None = None,
        timeout: float = 10.0,
        flow_enabled: Callable[[], bool] | None = None,
    ) -> None:
        self._enabled = enabled
        self._flow_enabled = flow_enabled
        self._http = http
        self._timeout = timeout

    @property
    def enabled(self) -> bool:
        """Whether the deployment delivers egress at all (``PAPAIA_STUDIO_EGRESS_ENABLED``)."""
        return self._enabled

    @property
    def flow_allowed(self) -> bool:
        """Whether apps may reach Flow: egress is on, or the platform offers Flow.

        Webhooks and mail stay governed by the switch alone.
        """
        return self._enabled or (self._flow_enabled is not None and self._flow_enabled())

    def target(self, bundle: PolicyBundle, scope: Scope) -> EgressTargetConfig:
        """The allowlisted target of ``scope``; raises when it is not allowlisted."""
        if scope.kind is not ScopeKind.EGRESS or scope.channel is None or scope.target is None:
            raise EgressNotAllowedError(IfcReason.EGRESS_TARGET, "not an egress scope")
        target = bundle.egress_target(scope.channel.value, scope.target)
        if target is None:
            raise EgressNotAllowedError(IfcReason.EGRESS_TARGET, "target is not allowlisted")
        return target

    @staticmethod
    def check_label(target: EgressTargetConfig, label: Label) -> None:
        """Target ceiling and reader clauses against the frame label."""
        if target.max_class is not None and label.data_class > parse_data_class(target.max_class):
            raise EgressNotAllowedError(IfcReason.EGRESS_LABEL, "label above target ceiling")
        audience = frozenset(target.audience_groups)
        for clause in label.readers:
            # Every audience member must satisfy the clause: each audience
            # group has to be one of the clause's groups.
            if not audience or not audience <= clause:
                raise EgressNotAllowedError(
                    IfcReason.EGRESS_RESTRICTED, "restricted data cannot reach this audience"
                )

    async def deliver(
        self,
        target: EgressTargetConfig,
        *,
        token: str,
        envelope: Mapping[str, Any],
        request_id: str,
    ) -> int:
        """POST ``envelope`` to a workflow target; returns the HTTP status."""
        if not self._enabled or self._http is None:
            raise EgressNotAllowedError(IfcReason.EGRESS_TARGET, "egress is disabled")
        if target.channel != "workflow" or target.url is None:
            raise EgressNotAllowedError(
                IfcReason.EGRESS_TARGET, "only workflow webhooks are delivered in this release"
            )
        body = json.dumps(envelope, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        if len(body) > MAX_EGRESS_BYTES:
            raise EgressDeliveryError("payload too large")
        try:
            response = await self._http.post(
                target.url,
                content=body,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {token}",
                    "X-Request-Id": request_id,
                    **correlation_headers(current_correlation_id()),
                },
                timeout=self._timeout,
                follow_redirects=False,
            )
        except httpx.HTTPError as exc:
            raise EgressDeliveryError(f"target unreachable: {type(exc).__name__}") from exc
        if response.status_code >= 300:  # noqa: PLR2004
            raise EgressDeliveryError(f"target answered {response.status_code}")
        return response.status_code

    async def deliver_flow(  # noqa: PLR0913 - the parts of one delivery
        self,
        target: EgressTargetConfig,
        *,
        token: str,
        payload: Any,
        request_id: str,
        idempotency_key: str,
        origin: str,
        base_url: str | None = None,
    ) -> FlowResult:
        """Start a run or send the target's signal as the person (``token``).

        ``base_url`` is the platform's Flow for a target without an address.
        """
        if not self.flow_allowed or self._http is None:
            raise EgressNotAllowedError(IfcReason.EGRESS_TARGET, "egress is disabled")
        base = target.url if target.url is not None else base_url
        if target.channel != "flow" or base is None:
            raise EgressNotAllowedError(IfcReason.EGRESS_TARGET, "not a flow target")
        try:
            path, body = flow_request(target, payload)
        except ValueError as exc:
            raise EgressPayloadError(str(exc)) from exc
        data = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        if len(data) > MAX_EGRESS_BYTES:
            raise EgressDeliveryError("payload too large", sent=False)
        try:
            response = await self._http.post(
                str(base).rstrip("/") + path,
                content=data,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {token}",
                    "X-Request-Id": request_id,
                    "Idempotency-Key": idempotency_key,
                    "X-Papaia-Origin-Label": origin,
                    **correlation_headers(current_correlation_id()),
                },
                timeout=self._timeout,
                follow_redirects=False,
            )
        except httpx.HTTPError as exc:
            raise EgressDeliveryError(
                f"target unreachable: {type(exc).__name__}",
                sent=not isinstance(exc, httpx.ConnectError | httpx.ConnectTimeout),
            ) from exc
        if response.status_code >= 400:  # noqa: PLR2004
            refusal = read_refusal(response, names=_sent_names(target.mode, body))
            if refusal.reason is not None:
                raise FlowRefusedError("refused", refusal)
        if response.status_code in {403, 404}:
            # Flow (or its relay) refused the person: no right to start or signal.
            raise FlowRefusedError("forbidden")
        if response.status_code == 422:  # noqa: PLR2004
            # The input does not fit the workflow's input schema; nothing started.
            raise FlowRefusedError("input", refusal)
        if response.status_code >= 300:  # noqa: PLR2004
            raise EgressDeliveryError(f"target answered {response.status_code}")
        try:
            answer = response.json() if len(response.content) <= 64 * 1024 else None
        except ValueError:
            answer = None
        return _flow_result(target.mode or "start", answer)


@dataclass(frozen=True, slots=True)
class FlowResult:
    """What an app learns from Flow: the run (start) or how many runs woke (signal)."""

    run_id: str | None = None
    state: str | None = None
    woken: int | None = None

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {"delivered": True}
        if self.run_id is not None:
            result["run_id"] = self.run_id
        if self.state is not None:
            result["state"] = self.state
        if self.woken is not None:
            result["woken"] = self.woken
        return result


_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_RUN_ID = re.compile(RUN_ID_PATTERN)


def flow_request(target: EgressTargetConfig, payload: Any) -> tuple[str, dict[str, Any]]:
    """``(path, body)`` of the Flow API call for ``target``; raises ``ValueError``."""
    if target.workflow is None or target.mode is None:
        raise ValueError("flow target incomplete")
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    if target.mode == "start":
        return "/api/v1/runs", {"workflow": target.workflow, "input": payload}
    correlation = payload.get("correlation")
    data = payload.get("payload", {})
    extra = set(payload) - {"correlation", "payload"}
    if not isinstance(correlation, str) or not 1 <= len(correlation) <= 512:  # noqa: PLR2004
        raise ValueError("a signal needs a correlation of 1 to 512 characters")
    if extra or not isinstance(data, dict):
        raise ValueError("a signal carries only correlation and payload")
    return (
        f"/api/v1/workflows/{quote(target.workflow, safe='')}/signals",
        {"signal": target.signal, "correlation": correlation, "payload": data},
    )


def _sent_names(mode: str | None, body: Mapping[str, Any]) -> set[str]:
    """Names of the entries the app sent: the only ones an error may name."""
    sent = body.get("input" if mode == "start" else "payload")
    return set(sent) if isinstance(sent, dict) else set()


def _flow_result(mode: str, answer: Any) -> FlowResult:
    if not isinstance(answer, dict):
        return FlowResult()
    if mode == "start":
        run = answer.get("run_id", answer.get("id"))
        state = answer.get("state")
        return FlowResult(
            run_id=(
                str(run)
                if isinstance(run, (int, str))
                and not isinstance(run, bool)
                and _RUN_ID.fullmatch(str(run))
                else None
            ),
            state=state if isinstance(state, str) and _ID.fullmatch(state) else None,
        )
    woken = answer.get("woken")
    return FlowResult(woken=woken if isinstance(woken, int) and woken >= 0 else None)


def egress_envelope(
    *, app_id: str, release_id: str, sent_at: datetime, payload: Any, label: Label
) -> dict[str, Any]:
    """What the target receives: app, release, time, the label's class and the payload."""
    return {
        "app_id": app_id,
        "release_id": release_id,
        "sent_at": sent_at.isoformat(),
        "data_class": label.data_class.value,
        "payload": payload,
    }
