"""RPC errors and their mapping to the bridge protocol (PROTOCOL.md section 6).

The gateway answers every failure with the protocol envelope
``{"ok": false, "error": {"code", "message_key", "retry_after"?}}``. Codes are
the protocol's stable error codes; ``message_key`` points into a message
catalog with plain-language texts that never name resources:

* policy denials use the core catalog (``policy.<reason_code>``,
  :mod:`papaia_studio_core.messages`), so the wording is identical everywhere a
  decision is shown;
* failures that only the gateway can produce (session, CSRF, quota, upstream
  outage) use ``gateway.<code>`` keys from :mod:`papaia_studio_gateway.messages`.

Exception messages are for operators and logs only. They are never sent to the
client, because they may contain resource names.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from papaia_studio_core.decision import ReasonCode
from papaia_studio_gateway.halt import MODULE_CODE as HALT_MODULE_CODE
from papaia_studio_gateway.halt import REASON as HALT_REASON
from papaia_studio_gateway.halt import UPDATE_MODULE_CODE, UPDATE_REASON

__all__ = [
    "MODEL_OUTPUT_EFFECT",
    "MODEL_OUTPUT_MODULE_CODE",
    "STORE_NO_GRANT",
    "ErrorCode",
    "RpcError",
    "error_for_reason",
    "flow_error",
    "halt_error",
    "ifc_error",
    "entry_changed_error",
    "model_effect_error",
    "store_grant_error",
    "update_error",
]


class ErrorCode(StrEnum):
    """Protocol error codes produced by the gateway."""

    KILLED = "killed"
    UNDECLARED = "undeclared"
    UNAPPROVED = "unapproved"
    USER_FORBIDDEN = "user_forbidden"
    AUTHOR_CEILING = "author_ceiling"
    DATA_CLASS = "data_class"
    CONSTRAINT = "constraint"
    RATE_LIMITED = "rate_limited"
    QUOTA_EXCEEDED = "quota_exceeded"
    INVALID_PARAMS = "invalid_params"
    SCHEMA_DRIFT = "schema_drift"
    NOT_FOUND = "not_found"
    CONFLICT = "conflict"
    SESSION_EXPIRED = "session_expired"
    METHOD_NOT_ALLOWED = "method_not_allowed"
    PAYLOAD_TOO_LARGE = "payload_too_large"
    CSRF_FAILED = "csrf_failed"
    CONFIRMATION_REQUIRED = "confirmation_required"
    UNAVAILABLE = "unavailable"
    INTERNAL = "internal"
    #: The source refused the call for this person (M2); the gateway allowed it.
    DOWNSTREAM_DENIED = "downstream_denied"
    #: The person has no right for this operation on this app table (spec S-10).
    #: The class of the platform error envelope (architecture V-06): the answer
    #: never says whether the table, the rows or the right is missing.
    FORBIDDEN_OR_NOT_FOUND = "forbidden_or_not_found"


# Reason codes of the core map onto the protocol's (smaller) error vocabulary.
# ``class_policy`` and ``llm_route_unavailable`` are both "data class forbids
# the channel" for the app; ``tenant_mismatch`` must look like a missing app so
# that a foreign tenant's app ids cannot be probed.
_REASON_TO_CODE: dict[ReasonCode, ErrorCode] = {
    ReasonCode.KILLED: ErrorCode.KILLED,
    ReasonCode.UNDECLARED: ErrorCode.UNDECLARED,
    ReasonCode.UNAPPROVED: ErrorCode.UNAPPROVED,
    ReasonCode.USER_FORBIDDEN: ErrorCode.USER_FORBIDDEN,
    ReasonCode.AUTHOR_CEILING: ErrorCode.AUTHOR_CEILING,
    ReasonCode.CLASS_POLICY: ErrorCode.DATA_CLASS,
    ReasonCode.LLM_ROUTE_UNAVAILABLE: ErrorCode.DATA_CLASS,
    ReasonCode.CONSTRAINT: ErrorCode.CONSTRAINT,
    ReasonCode.RATE_LIMITED: ErrorCode.RATE_LIMITED,
    ReasonCode.SCHEMA_DRIFT: ErrorCode.SCHEMA_DRIFT,
    ReasonCode.TENANT_MISMATCH: ErrorCode.NOT_FOUND,
    # Release 0.2 (contract section 2.5): a capped service view is a data-class
    # refusal; kiosk and offline refusals are refusals of the method as used.
    ReasonCode.SERVICE_VIEW_CLASS: ErrorCode.DATA_CLASS,
    ReasonCode.KIOSK_NOT_ALLOWED: ErrorCode.METHOD_NOT_ALLOWED,
    ReasonCode.OFFLINE_NOT_ALLOWED: ErrorCode.METHOD_NOT_ALLOWED,
}

_HTTP_STATUS: dict[ErrorCode, int] = {
    ErrorCode.SESSION_EXPIRED: 401,
    ErrorCode.CSRF_FAILED: 403,
    ErrorCode.PAYLOAD_TOO_LARGE: 413,
    ErrorCode.UNAVAILABLE: 503,
    ErrorCode.INTERNAL: 500,
}


@dataclass
class RpcError(Exception):
    """A failure that is reported to the shell as a protocol error envelope."""

    code: ErrorCode
    message_key: str
    retry_after: int | None = None
    detail: str = ""
    reason: ReasonCode | None = None
    #: Gateway reason codes (information flow, volume, frames) beyond the core's.
    extra_reasons: tuple[str, ...] = ()
    #: Id of the decision-log record, so a user can quote it in a problem report.
    decision_id: str | None = None
    #: Module code of the platform error table (``STUDIO-<AREA>-<NR>``, V-06).
    module_code: str | None = None
    #: What the shell shows in its write confirmation, with the token (S-04 no. 3).
    #: The bridge takes it out before the answer reaches the app.
    confirmation: dict[str, object] | None = None
    #: Rules the entries broke, per field (``{field, rule, min?, max?}``); names the
    #: app sent itself, words of a closed list, never a value or a foreign text.
    fields: tuple[Mapping[str, object], ...] = ()

    @property
    def reason_codes(self) -> tuple[str, ...]:
        """Every reason code of this failure (core rule first)."""
        first = () if self.reason is None else (self.reason.value,)
        codes = first + self.extra_reasons
        return codes or (self.code.value,)

    def __str__(self) -> str:
        return f"{self.code.value}: {self.detail}" if self.detail else self.code.value

    @classmethod
    def gateway(
        cls, code: ErrorCode, detail: str = "", *, retry_after: int | None = None
    ) -> RpcError:
        """An error raised by the gateway itself (``gateway.<code>`` message key)."""
        return cls(code, f"gateway.{code.value}", retry_after, detail)

    @property
    def http_status(self) -> int:
        """HTTP status for the response; policy denials travel as 200 envelopes.

        Session, CSRF and size errors use the status codes the shell transport
        maps without an envelope (PROTOCOL.md section 5); everything else is a
        regular answer of the gateway with ``ok: false``.
        """
        if self.code is ErrorCode.RATE_LIMITED:
            return 429
        return _HTTP_STATUS.get(self.code, 200)

    def envelope(self) -> dict[str, object]:
        """The protocol error envelope."""
        error: dict[str, object] = {"code": self.code.value, "message_key": self.message_key}
        if self.retry_after is not None:
            error["retry_after"] = self.retry_after
        # Additive fields (the SDK ignores unknown keys): every reason code and
        # the decision id let the shell show "why" and let support find the
        # decision in the pseudonymous decision log.
        error["reason_codes"] = list(self.reason_codes)
        if self.decision_id is not None:
            error["decision_id"] = self.decision_id
        if self.module_code is not None:
            error["module_code"] = self.module_code
        if self.confirmation is not None:
            error["confirmation"] = self.confirmation
        if self.fields:
            error["fields"] = [dict(entry) for entry in self.fields]
        return {"ok": False, "error": error}


def error_for_reason(reason: ReasonCode, *, retry_after: int | None = None) -> RpcError:
    """Translate a core denial into an :class:`RpcError` with the core message key."""
    code = _REASON_TO_CODE.get(reason, ErrorCode.INTERNAL)
    return RpcError(code, reason.message_key, retry_after, f"policy denied: {reason.value}", reason)


def reason_error(reason: str, code: ErrorCode, detail: str = "") -> RpcError:
    """A gateway refusal with its own reason code and message key ``gateway.<reason>``."""
    return RpcError(code, f"gateway.{reason}", None, detail or reason, None, (reason,))


#: Protocol code of each reason papaia Flow's refusals map to (ADR-0092).
_FLOW_CODES: Final[Mapping[str, ErrorCode]] = {
    "flow_delegation_required": ErrorCode.DOWNSTREAM_DENIED,
    "flow_not_startable": ErrorCode.DOWNSTREAM_DENIED,
    "flow_sign_in_again": ErrorCode.DOWNSTREAM_DENIED,
    "flow_quota": ErrorCode.QUOTA_EXCEEDED,
    "flow_input_invalid": ErrorCode.INVALID_PARAMS,
    "flow_task_self_approval": ErrorCode.USER_FORBIDDEN,
    "flow_task_changed": ErrorCode.CONFLICT,
    "flow_request_invalid": ErrorCode.INVALID_PARAMS,
    "flow_request_limit": ErrorCode.CONFLICT,
}


def flow_error(
    reason: str,
    *,
    retry_after: int | None = None,
    fields: tuple[Mapping[str, object], ...] = (),
) -> RpcError:
    """A refusal of papaia Flow under Studio's own reason; never with Flow's text."""
    error = reason_error(reason, _FLOW_CODES.get(reason, ErrorCode.DOWNSTREAM_DENIED))
    error.retry_after = retry_after
    error.fields = fields
    return error


def ifc_error(reason: str, code: ErrorCode = ErrorCode.DATA_CLASS) -> RpcError:
    """A denial of the information-flow layer (message key ``gateway.<reason>``)."""
    return RpcError(code, f"gateway.{reason}", None, f"information flow: {reason}", None, (reason,))


#: Reason code of a refused app table operation (decision log, message key).
STORE_NO_GRANT = "store_no_grant"


def store_grant_error() -> RpcError:
    """The person may not run this operation on this app table (spec S-10).

    Neither the table nor the person is named, and the same answer is given
    whether the right or the rows are missing (``forbidden_or_not_found``).
    """
    return RpcError(
        ErrorCode.FORBIDDEN_OR_NOT_FOUND,
        f"gateway.{STORE_NO_GRANT}",
        None,
        "no table grant for this operation",
        None,
        (STORE_NO_GRANT,),
        module_code="STUDIO-STORE-001",
    )


#: Reason code of an effect refused because the frame holds model output (PLT-60).
MODEL_OUTPUT_EFFECT = "model_output_effect"
#: Module code of that refusal in the platform error table.
MODEL_OUTPUT_MODULE_CODE = "STUDIO-SAFE-001"


def model_effect_error(
    kind: str, operation: str, target: str, dialog: Mapping[str, object] | None = None
) -> RpcError:
    """A write, send or delete after a model answer, refused until the person confirms it.

    Model output is data, never an instruction (PLT-60): an app that received
    an answer of a language model cannot write, send or delete on its own.
    The envelope carries what the effect would do, taken from the call by the
    gateway (never from the model's text), so the shell can show it.
    ``dialog`` adds what the shell's confirmation needs, with its single-use
    token (ADR-0104); without it nobody can confirm (a channel without a shell).
    """
    return RpcError(
        ErrorCode.CONFIRMATION_REQUIRED,
        f"gateway.{MODEL_OUTPUT_EFFECT}",
        None,
        f"model output: {kind} needs the person's confirmation",
        None,
        (MODEL_OUTPUT_EFFECT,),
        module_code=MODEL_OUTPUT_MODULE_CODE,
        confirmation={
            "kind": kind,
            "operation": operation,
            "target": target[:256],
            **(dialog or {}),
        },
    )


def entry_changed_error(confirmation: Mapping[str, object] | None = None) -> RpcError:
    """A stored entry is no longer what its creator typed, so they see it before it goes out.

    ``confirmation`` is the shell's dialog as for :func:`model_effect_error`.
    """
    error = reason_error("entry_changed", ErrorCode.CONFIRMATION_REQUIRED)
    error.confirmation = None if confirmation is None else {**confirmation, "reason": "changed"}
    return error


def halt_error() -> RpcError:
    """The platform halt is active: the effect is refused (spec S-06 no. 3).

    ``killed`` is the protocol code apps already handle for a switched-off
    function; the reason code and the module code tell the halt apart.
    """
    return RpcError(
        ErrorCode.KILLED,
        f"gateway.{HALT_REASON}",
        None,
        "platform halt is active",
        None,
        (HALT_REASON,),
        module_code=HALT_MODULE_CODE,
    )


#: Seconds after which a caller may try again while the platform is updated.
UPDATE_RETRY_AFTER: Final = 60


def update_error() -> RpcError:
    """A platform update holds the write lock: the effect is refused for now (ADR-0100).

    ``unavailable`` is the code apps and the offline queue already treat as
    "try again later"; an entry kept on a device therefore stays there.
    """
    return RpcError(
        ErrorCode.UNAVAILABLE,
        f"gateway.{UPDATE_REASON}",
        UPDATE_RETRY_AFTER,
        "platform update is running",
        None,
        (UPDATE_REASON,),
        module_code=UPDATE_MODULE_CODE,
    )
