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
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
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

__all__ = [
    "CLASS_EXCEEDED",
    "DATA_CLASS_HEADER",
    "MEMORY_HEADER",
    "ERROR_CODE_HEADER",
    "GATEWAY_REFUSAL_CODES",
    "INVALID_DATA_CLASS",
    "ROUTE_CLASS_UNKNOWN",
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
#: Asks the model gateway to add what the company keeps, up to the class above (ADR-0088).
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


class BudgetExceededError(RuntimeError):
    """A token budget is used up for the current period."""


def choose_backend(
    model: LlmModelConfig,
    data_class: DataClass,
    preset: Preset,
    routes: PlatformRoutes | None = None,
) -> LlmBackendConfig | None:
    """First backend whose location and clearance fit ``data_class`` under ``preset``.

    With ``routes`` (the papaia stack) each backend's clearance is bounded by
    the class the platform catalog gives its route.
    """
    entries = [
        backend_entry(f"{model.alias}#{index}", b, routes) for index, b in enumerate(model.backends)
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
    raise LlmBackendError(f"backend answered {response.status_code}")


def _estimate_tokens(messages: Sequence[dict[str, str]], completion: str) -> int:
    # Roughly four characters per token; deliberately rounded up.
    chars = sum(len(m.get("content", "")) for m in messages) + len(completion)
    return max(1, math.ceil(chars / 4))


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
        headers = {"Accept": "application/json", DATA_CLASS_HEADER: data_class.value}
        if company_memory:
            headers[MEMORY_HEADER] = "company"
        if backend.api_key_ref is not None:
            headers["Authorization"] = f"Bearer {self._secrets.resolve(backend.api_key_ref)}"
        url = backend.base_url.rstrip("/") + "/chat/completions"
        try:
            response = await capped_request(
                self._http,
                "POST",
                url,
                json=body,
                headers=headers,
                timeout=self._timeout,
                follow_redirects=False,
            )
        except ResponseTooLargeError as exc:
            raise LlmBackendError("backend answer is too large") from exc
        except httpx.HTTPError as exc:
            raise LlmBackendError(f"backend unreachable: {type(exc).__name__}") from exc
        _raise_for_status(response)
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

    async def record_usage(self, *, tenant: str, app_id: str, team: str, tokens: int) -> None:
        """Account ``tokens`` to app and team."""
        period = self.period()
        await self._ledger.add(tenant, "app", app_id, period, tokens)
        await self._ledger.add(tenant, "team", team, period, tokens)
