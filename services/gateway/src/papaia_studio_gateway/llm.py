"""LLM proxy to chat-completions compatible backends (spec section 9).

Routing: a logical model alias (``default``, ``summarize``) has one or more
backends in preference order, each with a processing ``location`` (local, EU,
third country) and the highest data class it is cleared for. The gateway
determines the data class of the request context and picks the first backend
the active preset allows for that class (:func:`papaia_studio_core.policy.route_llm`).
The core policy then re-validates that very backend, so the router and the
policy cannot disagree; for ``special`` data under the built-in presets only
``local`` backends qualify.

System prompts reviewed with the release are prepended to every request; the
app cannot remove them.

Budgets: monthly token budgets per app and per team (policy bundle). The
check happens before the call against usage so far, usage is added afterwards
from the backend's report (or a conservative estimate). Concurrent calls can
overshoot a budget by at most their own size; budgets are a cost control,
not a security boundary.

Streaming to the shell is not used: the protocol lets the shell deliver the
whole answer as one chunk (PROTOCOL.md section 4.1).

Class of the request (STU-04-A3, PLT-06-A3): every request names the class of
the call in ``x-papaia-data-class``. The caller computes it (the frame label
of an app call, the builder's context class); an app never sets it. The
platform's model gateway refuses a request above the class of its route; its
refusals are recognised by their code, never by the status alone or the text
(:func:`gateway_refusal_code`).

Documents (ADR-0103): :meth:`LlmProxy.read_document` sends the pages of a
document as images to ``/chat/completions`` of a backend marked ``images``.

Speech (ADR-0090): :meth:`LlmProxy.transcribe` sends a recording to
``/audio/transcriptions`` of a backend of the same catalog, with the same class
header, budgets and refusals. Neither the recording nor the text appears in an
exception raised here.
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Final, Protocol

import httpx
from psycopg_pool import AsyncConnectionPool

from papaia_studio_core.classes import DataClass
from papaia_studio_core.model_routes import PlatformRoutes
from papaia_studio_core.policy import route_llm
from papaia_studio_core.presets import Preset
from papaia_studio_gateway.controlplane import (
    Budgets,
    LlmBackendConfig,
    LlmModelConfig,
    backend_entry,
)
from papaia_studio_gateway.outbound import ResponseTooLargeError, capped_request
from papaia_studio_gateway.secrets import SecretResolver
from papaia_studio_gateway.speech import Recording

__all__ = [
    "CLASS_EXCEEDED",
    "DATA_CLASS_HEADER",
    "MEMORY_HEADER",
    "ERROR_CODE_HEADER",
    "GATEWAY_REFUSAL_CODES",
    "INVALID_DATA_CLASS",
    "MAX_TRANSCRIPT_CHARS",
    "ROUTE_CLASS_UNKNOWN",
    "SPEECH_TOKENS_PER_SECOND",
    "BackendStatusError",
    "BackendTimeoutError",
    "BackendUnreachableError",
    "BudgetExceededError",
    "BudgetLedger",
    "GatewayRefusalError",
    "LlmBackendError",
    "LlmProxy",
    "MemoryBudgetLedger",
    "PostgresBudgetLedger",
    "choose_backend",
    "gateway_refusal_code",
]

#: Request header naming the class of a model request (one name of the scale).
DATA_CLASS_HEADER: Final = "x-papaia-data-class"
#: Asks the model gateway to add what the company keeps, up to the class above (ADR-0102).
MEMORY_HEADER: Final = "x-papaia-memory"
#: Response header in which the model gateway names the code of a refusal.
ERROR_CODE_HEADER: Final = "x-papaia-error-code"
#: Refusal codes of the model gateway's class guard.
CLASS_EXCEEDED: Final = "class_exceeded"
INVALID_DATA_CLASS: Final = "invalid_data_class"
ROUTE_CLASS_UNKNOWN: Final = "route_class_unknown"
GATEWAY_REFUSAL_CODES: Final = frozenset({CLASS_EXCEEDED, INVALID_DATA_CLASS, ROUTE_CLASS_UNKNOWN})


class LlmBackendError(RuntimeError):
    """The backend failed or answered outside the chat-completions contract."""


class BackendUnreachableError(LlmBackendError):
    """No connection: name, address, port or certificate."""


class BackendTimeoutError(LlmBackendError):
    """Connected, and no complete answer within the time allowed."""


class BackendStatusError(LlmBackendError):
    """The backend answered with a failure status.

    ``code`` is one of :data:`KNOWN_ERROR_CODES` or ``None``, never foreign text.
    """

    def __init__(self, status: int, code: str | None = None) -> None:
        super().__init__(f"backend answered {status}")
        self.status = status
        self.code = code


#: Error codes that say which part of a model entry is wrong (ADR-0110).
KNOWN_ERROR_CODES: Final = frozenset({"key_model_access_denied", "model_not_found"})


#: Status codes with which backends refuse an unsupported ``response_format``.
_FORMAT_REFUSED: Final = frozenset({400, 415, 422, 501})


class GatewayRefusalError(LlmBackendError):
    """The model gateway refused the request with one of :data:`GATEWAY_REFUSAL_CODES`."""

    def __init__(self, code: str) -> None:
        super().__init__(f"model gateway refused: {code}")
        self.code = code


def gateway_refusal_code(response: httpx.Response) -> str | None:
    """The class guard's code of a refused answer; ``None`` for any other answer.

    The header ``x-papaia-error-code`` counts when present. Otherwise the body:
    the pinned gateway keeps the code in ``error.provider_specific_fields.error.code``
    (its ``error.code`` is the HTTP status), the decision's literal form has it in
    ``error.code``. Only an exact known code counts; the message is never read.
    """
    header = response.headers.get(ERROR_CODE_HEADER)
    if header is not None:
        return header if header in GATEWAY_REFUSAL_CODES else None
    try:
        data = response.json()
    except ValueError:
        return None
    error = data.get("error") if isinstance(data, dict) else None
    if not isinstance(error, dict):
        return None
    provider = error.get("provider_specific_fields")
    nested = provider.get("error") if isinstance(provider, dict) else None
    candidates = (nested.get("code") if isinstance(nested, dict) else None, error.get("code"))
    for code in candidates:
        if isinstance(code, str) and code in GATEWAY_REFUSAL_CODES:
            return code
    return None


def _known_error_code(response: httpx.Response) -> str | None:
    """An exact known code in ``error.type`` or ``error.code``; the message is never read."""
    try:
        data = response.json()
    except ValueError:
        return None
    error = data.get("error") if isinstance(data, dict) else None
    if not isinstance(error, dict):
        return None
    for code in (error.get("type"), error.get("code")):
        if isinstance(code, str) and code in KNOWN_ERROR_CODES:
            return code
    return None


class BudgetExceededError(RuntimeError):
    """A token budget is used up for the current period."""


def choose_backend(
    model: LlmModelConfig,
    data_class: DataClass,
    preset: Preset,
    routes: PlatformRoutes | None = None,
    *,
    images: bool = False,
) -> LlmBackendConfig | None:
    """First backend whose location and clearance fit ``data_class`` under ``preset``.

    With ``routes`` (the papaia stack) each backend's clearance is bounded by
    the class the platform catalog gives its route. ``images`` leaves only the
    backends the catalog marks as able to read images (ADR-0103).
    """
    entries = [
        backend_entry(f"{model.alias}#{index}", b, routes)
        for index, b in enumerate(model.backends)
        if b.images or not images
    ]
    route = route_llm(entries, data_class, preset)
    if route.model is None:
        return None
    index = int(route.model.alias.rsplit("#", 1)[1])
    return model.backends[index]


class BudgetLedger(Protocol):
    """Token usage per tenant, subject and period."""

    async def used(self, tenant: str, kind: str, subject: str, period: str) -> int:
        """Tokens used so far."""
        ...

    async def add(self, tenant: str, kind: str, subject: str, period: str, tokens: int) -> None:
        """Add usage."""
        ...


class MemoryBudgetLedger:
    """Process-local ledger (tests, single replica)."""

    def __init__(self) -> None:
        self._usage: dict[tuple[str, str, str, str], int] = {}

    async def used(self, tenant: str, kind: str, subject: str, period: str) -> int:
        """Tokens used so far."""
        return self._usage.get((tenant, kind, subject, period), 0)

    async def add(self, tenant: str, kind: str, subject: str, period: str, tokens: int) -> None:
        """Add usage."""
        key = (tenant, kind, subject, period)
        self._usage[key] = self._usage.get(key, 0) + tokens


class PostgresBudgetLedger:
    """Ledger in ``gateway.llm_usage`` shared by all replicas."""

    def __init__(self, pool: AsyncConnectionPool[Any]) -> None:
        self._pool = pool

    async def used(self, tenant: str, kind: str, subject: str, period: str) -> int:
        """Tokens used so far."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                """
                SELECT tokens FROM gateway.llm_usage
                WHERE tenant_id = %s AND subject_kind = %s AND subject = %s AND period = %s
                """,
                (tenant, kind, subject, period),
            )
            row = await result.fetchone()
        return int(row[0]) if row is not None else 0

    async def add(self, tenant: str, kind: str, subject: str, period: str, tokens: int) -> None:
        """Add usage atomically."""
        async with self._pool.connection() as conn:
            await conn.execute(
                """
                INSERT INTO gateway.llm_usage (tenant_id, subject_kind, subject, period, tokens)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (tenant_id, subject_kind, subject, period)
                DO UPDATE SET tokens = gateway.llm_usage.tokens + EXCLUDED.tokens
                """,
                (tenant, kind, subject, period, tokens),
            )


def _raise_for_status(response: httpx.Response) -> None:
    """A refusal of the model gateway by its code, any other failed answer as today."""
    if response.status_code == 200:  # noqa: PLR2004
        return
    code = gateway_refusal_code(response)
    if code is not None:
        raise GatewayRefusalError(code)
    raise BackendStatusError(response.status_code, _known_error_code(response))


def _estimate_tokens(messages: Sequence[dict[str, str]], completion: str) -> int:
    # Roughly four characters per token; deliberately rounded up.
    chars = sum(len(m.get("content", "")) for m in messages) + len(completion)
    return max(1, math.ceil(chars / 4))


#: Tokens booked per second of speech when the backend reports no usage: the
#: encoder steps per second of the common recognition models.
SPEECH_TOKENS_PER_SECOND: Final = 50
#: Longest text accepted for a recording (a minute of speech has about 1,000 characters).
MAX_TRANSCRIPT_CHARS: Final = 4_000
_TRANSCRIPTION_CAP: Final = 256 * 1024
_LIST_TIMEOUT: Final = 10.0


def _speech_tokens(usage: Any, recording: Recording, text: str) -> int:
    """Reported tokens, else an estimate from the length of the recording."""
    if isinstance(usage, dict):
        total = usage.get("total_tokens")
        if isinstance(total, int) and not isinstance(total, bool) and total > 0:
            return total
    return max(1, math.ceil(recording.booked_seconds * SPEECH_TOKENS_PER_SECOND + len(text) / 4))


def _clean_transcript(value: Any) -> str:
    """The recognised words on one line, without control characters."""
    if not isinstance(value, str):
        raise LlmBackendError("backend answer has no text")
    text = " ".join("".join(c if c.isprintable() else " " for c in value).split())
    if len(text) > MAX_TRANSCRIPT_CHARS:
        raise LlmBackendError("recognised text is too long for the recording")
    return text


class LlmProxy:
    """Calls backends and accounts usage against budgets."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        secrets: SecretResolver,
        ledger: BudgetLedger,
        *,
        max_tokens: int,
        timeout: float,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._http = http
        self._secrets = secrets
        self._ledger = ledger
        self._max_tokens = max_tokens
        self._timeout = timeout
        self._clock = clock
        #: Backends (address, model) that refused a JSON Schema for documents.
        self._no_schema: set[tuple[str, str]] = set()

    def period(self) -> str:
        """Budget period key (calendar month, UTC)."""
        return self._clock().strftime("%Y-%m")

    async def check_budget(self, *, tenant: str, app_id: str, team: str, budgets: Budgets) -> None:
        """Raise :class:`BudgetExceededError` when app or team budget is used up."""
        period = self.period()
        for kind, subject, limit in (
            ("app", app_id, budgets.app_limit(app_id)),
            ("team", team, budgets.team_limit(team)),
        ):
            if (
                limit is not None
                and await self._ledger.used(tenant, kind, subject, period) >= limit
            ):
                raise BudgetExceededError(f"{kind} budget exhausted")

    async def chat(
        self,
        backend: LlmBackendConfig,
        *,
        alias: str,
        data_class: DataClass,
        system_prompts: Sequence[str],
        messages: Sequence[dict[str, str]],
        opts: dict[str, Any],
        company_memory: bool = False,
    ) -> tuple[dict[str, Any], int]:
        """One completion; returns the protocol ``ChatResult`` and tokens used.

        ``data_class`` is the class of the call, sent as ``x-papaia-data-class``.
        ``company_memory`` asks the model gateway to add the company's entries up to
        that class; Studio never sees them.
        A refusal of the model gateway raises :class:`GatewayRefusalError`.
        """
        full = [{"role": "system", "content": p} for p in system_prompts] + list(messages)
        body: dict[str, Any] = {
            "model": backend.model,
            "messages": full,
            "stream": False,
            "max_tokens": min(int(opts.get("max_tokens", self._max_tokens)), self._max_tokens),
        }
        if "temperature" in opts:
            body["temperature"] = opts["temperature"]
        if opts.get("stop"):
            body["stop"] = list(opts["stop"])
        if opts.get("response_format") == "json":
            body["response_format"] = {"type": "json_object"}
        content, finish, usage_out = await self._complete(
            backend, data_class, body, wait=self._timeout, company=company_memory
        )
        tokens = (
            usage_out["prompt_tokens"] + usage_out["completion_tokens"]
            if usage_out is not None
            else _estimate_tokens(full, content)
        )
        result = {
            "message": {"role": "assistant", "content": content},
            "model": alias,
            "finish_reason": finish,
            "usage": usage_out,
        }
        return result, tokens

    async def _complete(
        self,
        backend: LlmBackendConfig,
        data_class: DataClass,
        body: dict[str, Any],
        *,
        wait: float,
        company: bool = False,
    ) -> tuple[str, str | None, dict[str, int] | None]:
        """Text, finish reason and reported usage of one chat completion."""
        response = await self._post(
            backend, "/chat/completions", data_class, wait=wait, json=body, company=company
        )
        try:
            data = response.json()
            choice = data["choices"][0]
            content = choice["message"]["content"] or ""
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LlmBackendError("backend answer is not a chat completion") from exc
        if not isinstance(content, str):
            raise LlmBackendError("backend answer has no text content")
        finish = choice.get("finish_reason")
        if finish not in {"stop", "length", "content_filter", None}:
            finish = "error" if finish == "error" else "stop"
        usage = data.get("usage") if isinstance(data, dict) else None
        usage_out: dict[str, int] | None = None
        if isinstance(usage, dict):
            prompt = usage.get("prompt_tokens")
            completion = usage.get("completion_tokens")
            if isinstance(prompt, int) and isinstance(completion, int):
                usage_out = {"prompt_tokens": prompt, "completion_tokens": completion}
        return content, finish, usage_out

    async def read_document(  # noqa: PLR0913 - the parts of one reading
        self,
        backend: LlmBackendConfig,
        *,
        data_class: DataClass,
        messages: Sequence[dict[str, Any]],
        schema: Mapping[str, Any],
        image_tokens: int,
        max_tokens: int,
        max_seconds: float,
    ) -> tuple[str | None, int]:
        """The model's answer about the pages in ``messages`` and the tokens used (ADR-0103).

        ``None`` stands for an answer cut off by the token limit: half a
        document is no reading, but its tokens count. ``image_tokens`` stands
        in for the images when the backend reports no usage. A backend that
        refuses ``schema`` is asked for a JSON object, also the next time.
        """
        strict = {"name": "document", "schema": dict(schema), "strict": True}
        constrained = {"type": "json_schema", "json_schema": strict}
        plain = {"type": "json_object"}
        place = (str(backend.base_url), backend.model)
        by_schema = place not in self._no_schema
        body: dict[str, Any] = {
            "model": backend.model,
            "messages": list(messages),
            "stream": False,
            "max_tokens": max_tokens,
            "temperature": 0,
            "response_format": constrained if by_schema else plain,
        }
        try:
            async with asyncio.timeout(max_seconds):
                try:
                    content, finish, usage = await self._complete(
                        backend, data_class, body, wait=max_seconds
                    )
                except BackendStatusError as exc:
                    if not by_schema or exc.status not in _FORMAT_REFUSED:
                        raise
                    content, finish, usage = await self._complete(
                        backend, data_class, {**body, "response_format": plain}, wait=max_seconds
                    )
                    self._no_schema.add(place)
        except TimeoutError:
            raise BackendTimeoutError("reading the document took too long") from None
        tokens = (
            usage["prompt_tokens"] + usage["completion_tokens"]
            if usage is not None
            else image_tokens + math.ceil(len(content) / 4)
        )
        return None if finish == "length" else content, max(1, tokens)

    async def transcribe(
        self,
        backend: LlmBackendConfig,
        *,
        data_class: DataClass,
        recording: Recording,
        language: str,
        max_seconds: float,
    ) -> tuple[str, int]:
        """The words of ``recording`` and the tokens used (ADR-0090).

        ``max_seconds`` bounds the whole recognition, so a backend that answers
        byte by byte cannot hold the recording in memory for longer.
        """
        try:
            async with asyncio.timeout(max_seconds):
                response = await self._post(
                    backend,
                    "/audio/transcriptions",
                    data_class,
                    wait=max_seconds,
                    cap=_TRANSCRIPTION_CAP,
                    data={
                        "model": backend.model,
                        "language": language,
                        "response_format": "json",
                    },
                    files={"file": (recording.filename, recording.data, recording.mime)},
                )
        except TimeoutError:
            raise BackendTimeoutError("speech recognition took too long") from None
        try:
            answer = response.json()
        except ValueError:
            # ``from None``: the decoding error carries the whole answer.
            raise LlmBackendError("backend answer is not a transcription") from None
        if not isinstance(answer, dict):
            raise LlmBackendError("backend answer is not a transcription")
        text = _clean_transcript(answer.get("text"))
        return text, _speech_tokens(answer.get("usage"), recording, text)

    async def listed_models(self, backend: LlmBackendConfig) -> frozenset[str] | None:
        """Names the backend lists for this key; ``None`` when it gives no usable list."""
        headers = {"Accept": "application/json"}
        if backend.api_key_ref is not None:
            headers["Authorization"] = f"Bearer {self._secrets.resolve(backend.api_key_ref)}"
        try:
            response = await capped_request(
                self._http,
                "GET",
                str(backend.base_url).rstrip("/") + "/models",
                headers=headers,
                timeout=_LIST_TIMEOUT,
                follow_redirects=False,
            )
            data = response.json() if response.status_code == 200 else None  # noqa: PLR2004
        except (httpx.HTTPError, ResponseTooLargeError, ValueError):
            return None
        entries = data.get("data") if isinstance(data, dict) else None
        if not isinstance(entries, list):
            return None
        return frozenset(
            e["id"] for e in entries if isinstance(e, dict) and isinstance(e.get("id"), str)
        )

    async def _post(
        self,
        backend: LlmBackendConfig,
        path: str,
        data_class: DataClass,
        *,
        wait: float,
        company: bool = False,
        **request: Any,
    ) -> httpx.Response:
        """One request to a backend with its key and the class of the call."""
        headers = {"Accept": "application/json", DATA_CLASS_HEADER: data_class.value}
        if company:
            headers[MEMORY_HEADER] = "company"
        if backend.api_key_ref is not None:
            headers["Authorization"] = f"Bearer {self._secrets.resolve(backend.api_key_ref)}"
        try:
            response = await capped_request(
                self._http,
                "POST",
                str(backend.base_url).rstrip("/") + path,
                headers=headers,
                timeout=wait,
                follow_redirects=False,
                **request,
            )
        except ResponseTooLargeError as exc:
            raise LlmBackendError("backend answer is too large") from exc
        except httpx.HTTPError as exc:
            slow = isinstance(exc, httpx.TimeoutException) and not isinstance(
                exc, httpx.ConnectTimeout
            )
            kind = BackendTimeoutError if slow else BackendUnreachableError
            raise kind(f"backend unreachable: {type(exc).__name__}") from exc
        _raise_for_status(response)
        return response

    async def record_usage(self, *, tenant: str, app_id: str, team: str, tokens: int) -> None:
        """Account ``tokens`` to app and team."""
        period = self.period()
        await self._ledger.add(tenant, "app", app_id, period, tokens)
        await self._ledger.add(tenant, "team", team, period, tokens)
