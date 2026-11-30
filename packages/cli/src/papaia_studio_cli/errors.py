"""Errors of the CLI and their plain-language texts.

Every failure that reaches a person is a :class:`CliError` with a message
written like the console's own texts: what happened and what to do next,
without stack traces, without internal identifiers and without names of
resources the person may not be allowed to see. Denials carrying a policy
reason code are rendered through :mod:`papaia_studio_core.messages`, so the CLI,
the builder MCP server and the console say exactly the same thing.

Exit codes follow a simple, scriptable convention:

* ``0`` success;
* ``1`` the command ran but the result is negative (blocking findings,
  a denied request, a conflict);
* ``2`` the command could not run (usage error, configuration problem,
  unreachable server, unexpected server failure).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Final

from papaia_studio_cli.messages import code_message, normalize_locale, status_message
from papaia_studio_core.decision import ReasonCode
from papaia_studio_core.messages import message

__all__ = [
    "EXIT_FAILURE",
    "EXIT_NEGATIVE",
    "EXIT_OK",
    "ApiError",
    "CliError",
    "error_json",
    "plain_message_for",
]

EXIT_OK: Final = 0
EXIT_NEGATIVE: Final = 1
EXIT_FAILURE: Final = 2

_HTTP_TOO_MANY: Final = 429
_MAX_FIELDS: Final = 3

_REASON_CODES: Final = frozenset(code.value for code in ReasonCode)


class CliError(Exception):
    """A failure with a plain-language message, an exit code and an optional reason code.

    ``code`` is a stable identifier (for example ``not_logged_in``) that
    ``--json`` output and support staff can rely on; the message is for people.
    """

    def __init__(
        self, message_text: str, exit_code: int = EXIT_FAILURE, code: str | None = None
    ) -> None:
        super().__init__(message_text)
        self.message = message_text
        self.exit_code = exit_code
        self.code = code


class ApiError(Exception):
    """An RFC 9457 problem (or a bare HTTP failure) returned by the server.

    ``code`` is the stable problem code (``draft_moved``), ``reason_code`` the
    policy reason of a denial (``user_forbidden``). ``detail`` is the
    server's English explanation, which the server guarantees not to contain
    resource names the caller may not see. ``fields`` lists the locations of
    schema validation errors (``body.team``) so an author can find the
    offending field; values are never echoed.
    """

    def __init__(
        self,
        status: int,
        code: str | None = None,
        title: str | None = None,
        detail: str | None = None,
        retry_after: int | None = None,
        *,
        reason_code: str | None = None,
        fields: Sequence[str] = (),
        findings: Sequence[Mapping[str, Any]] = (),
    ) -> None:
        super().__init__(status, code)
        self.status = status
        self.code = code
        self.title = title
        self.detail = detail
        self.retry_after = retry_after
        self.reason_code = reason_code
        self.fields = tuple(fields)
        self.findings = tuple(findings)

    @property
    def effective_code(self) -> str:
        """The most specific code: policy reason, problem code, else ``http_<status>``."""
        return self.reason_code or self.code or f"http_{self.status}"

    def __str__(self) -> str:
        return plain_message_for(self)


def plain_message_for(error: ApiError, locale: str | None = None) -> str:
    """Plain-language text for an API failure, as the console would show it."""
    for candidate in (error.reason_code, error.code):
        if candidate in _REASON_CODES:
            return message(ReasonCode(candidate).message_key, normalize_locale(locale))
    text = code_message(error.code, locale) or status_message(error.status, locale)
    if error.status == _HTTP_TOO_MANY and error.retry_after:
        wait = (
            f" Bitte {error.retry_after} Sekunden warten."
            if normalize_locale(locale) == "de"
            else f" Wait {error.retry_after} seconds."
        )
        text += wait
    if error.fields:
        label = "Felder" if normalize_locale(locale) == "de" else "Fields"
        text += f" ({label}: {', '.join(error.fields[:_MAX_FIELDS])})"
    return text


def error_json(message_text: str, code: str | None, status: int | None = None) -> dict[str, Any]:
    """Machine-readable error object printed by ``--json`` commands."""
    body: dict[str, Any] = {"message": message_text, "code": code}
    if status is not None:
        body["status"] = status
    return {"error": body}
