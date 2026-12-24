"""Canonical scope strings (spec section 5.2).

A scope is the unit of permission everywhere outside the manifest: in gateway
tokens (``ty_scope``), access logs, approvals and capability diffs. The
canonical forms are::

    tool:<connector>/<tool>:<access>
    view:<view>
    llm:<model>[:data]
    store:<table>
    export:<format>
    egress:<channel>/<target>
    media:<capture>          (release 0.2, ADR-0042)
    offline:<table>          (release 0.2, insert-only offline queue)
    assistant:<query>        (ADR-0072, a read-only query offered to assistants)

:func:`parse_scope` is strict: anything that :func:`format_scope` would not
produce is rejected, so that two different strings can never denote the same
permission (which would let a kill switch or an approval be sidestepped by an
alternative spelling).
"""

from __future__ import annotations

import functools
import re
from dataclasses import dataclass
from enum import StrEnum

from papaia_studio_core.manifest import (
    ASSISTANT_QUERY_PATTERN,
    EGRESS_TARGET_PATTERN,
    NAME_PATTERN,
    SQL_IDENT_PATTERN,
    Access,
    EgressChannel,
    EgressPermission,
    ExportFormat,
    ExportPermission,
    LlmPermission,
    Manifest,
    MediaCapture,
    MediaPermission,
    StorePermission,
    ToolPermission,
    ViewPermission,
)

__all__ = [
    "LLM_DATA_QUALIFIER",
    "Scope",
    "ScopeError",
    "ScopeKind",
    "format_scope",
    "format_scopes",
    "parse_scope",
    "parse_scopes",
    "scopes_from_manifest",
]

LLM_DATA_QUALIFIER = "data"

_NAME = re.compile(NAME_PATTERN)
_TARGET = re.compile(EGRESS_TARGET_PATTERN)
_SQL = re.compile(SQL_IDENT_PATTERN)
_QUERY = re.compile(ASSISTANT_QUERY_PATTERN)
_MAX_SCOPE_LENGTH = 300


class ScopeError(ValueError):
    """Raised for malformed scope strings."""


class ScopeKind(StrEnum):
    """First segment of a canonical scope string."""

    TOOL = "tool"
    VIEW = "view"
    LLM = "llm"
    STORE = "store"
    EXPORT = "export"
    EGRESS = "egress"
    #: Shell-mediated device capture (``media:photo``, ``media:speech``). Like any
    #: other capability it appears in the diff and in the approved scope set.
    MEDIA = "media"
    #: Offline-queued inserts into one store table (``offline:<table>``).
    OFFLINE = "offline"
    #: One read-only query the app offers to assistants (``assistant:<query>``,
    #: ADR-0072). Reviewed, approved and killed like every other scope.
    ASSISTANT = "assistant"


@functools.total_ordering
@dataclass(frozen=True, slots=True)
class Scope:
    """A parsed scope.

    ``resource`` is the kind-specific identifier: ``<connector>/<tool>`` for
    tools, ``<channel>/<target>`` for egress, the plain name otherwise.
    ``qualifier`` is the access mode for tools and ``"data"`` for LLM use with
    data; it is ``None`` for all other kinds. Construct instances through the
    ``tool``/``view``/... factories or :func:`parse_scope`; the constructor
    validates the combination.
    """

    kind: ScopeKind
    resource: str
    qualifier: str | None = None

    def __post_init__(self) -> None:
        _validate(self.kind, self.resource, self.qualifier)

    # -- factories ---------------------------------------------------------
    @classmethod
    def tool(cls, connector: str, tool: str, access: Access | str = Access.READ) -> Scope:
        """Scope for one connector tool with an access mode."""
        return cls(ScopeKind.TOOL, f"{connector}/{tool}", Access(access).value)

    @classmethod
    def view(cls, view: str) -> Scope:
        """Scope for a data view."""
        return cls(ScopeKind.VIEW, view)

    @classmethod
    def llm(cls, model: str, *, with_data: bool = False) -> Scope:
        """Scope for an LLM model alias, optionally with data in prompts."""
        return cls(ScopeKind.LLM, model, LLM_DATA_QUALIFIER if with_data else None)

    @classmethod
    def store(cls, table: str) -> Scope:
        """Scope for an app store table."""
        return cls(ScopeKind.STORE, table)

    @classmethod
    def export(cls, fmt: ExportFormat | str) -> Scope:
        """Scope for one export format."""
        return cls(ScopeKind.EXPORT, ExportFormat(fmt).value)

    @classmethod
    def egress(cls, channel: EgressChannel | str, target: str) -> Scope:
        """Scope for one egress target on a channel."""
        return cls(ScopeKind.EGRESS, f"{EgressChannel(channel).value}/{target}")

    @classmethod
    def media(cls, capture: MediaCapture | str = MediaCapture.PHOTO) -> Scope:
        """Scope for one kind of shell-mediated media capture."""
        return cls(ScopeKind.MEDIA, MediaCapture(capture).value)

    @classmethod
    def offline(cls, table: str) -> Scope:
        """Scope for offline-queued inserts into one store table."""
        return cls(ScopeKind.OFFLINE, table)

    @classmethod
    def assistant(cls, query: str) -> Scope:
        """Scope for one query the app offers to assistants."""
        return cls(ScopeKind.ASSISTANT, query)

    # -- accessors ---------------------------------------------------------
    @property
    def connector(self) -> str | None:
        """Connector id for tool scopes."""
        return self.resource.split("/", 1)[0] if self.kind is ScopeKind.TOOL else None

    @property
    def tool_name(self) -> str | None:
        """Tool name for tool scopes."""
        return self.resource.split("/", 1)[1] if self.kind is ScopeKind.TOOL else None

    @property
    def access(self) -> Access | None:
        """Access mode for tool scopes."""
        if self.kind is not ScopeKind.TOOL or self.qualifier is None:
            return None
        return Access(self.qualifier)

    @property
    def with_data(self) -> bool:
        """True for ``llm:<model>:data``."""
        return self.kind is ScopeKind.LLM and self.qualifier == LLM_DATA_QUALIFIER

    @property
    def channel(self) -> EgressChannel | None:
        """Egress channel for egress scopes."""
        if self.kind is not ScopeKind.EGRESS:
            return None
        return EgressChannel(self.resource.split("/", 1)[0])

    @property
    def target(self) -> str | None:
        """Egress target for egress scopes."""
        return self.resource.split("/", 1)[1] if self.kind is ScopeKind.EGRESS else None

    @property
    def is_mutating(self) -> bool:
        """True for tool scopes with write or delete access."""
        access = self.access
        return access is not None and access.is_mutating

    def __str__(self) -> str:
        return format_scope(self)

    def __lt__(self, other: object) -> bool:
        # Ordered by canonical string so that sorted scope lists (tokens, logs,
        # diffs) are deterministic and readable.
        if not isinstance(other, Scope):
            return NotImplemented
        return format_scope(self) < format_scope(other)


def _validate(kind: ScopeKind, resource: str, qualifier: str | None) -> None:  # noqa: PLR0912 - one branch per scope kind
    if not isinstance(kind, ScopeKind):
        raise ScopeError(f"unknown scope kind {kind!r}")
    if kind is ScopeKind.TOOL:
        connector, sep, tool = resource.partition("/")
        if not sep or not _NAME.fullmatch(connector) or not _NAME.fullmatch(tool):
            raise ScopeError("tool scope needs '<connector>/<tool>'")
        if qualifier not in {a.value for a in Access}:
            raise ScopeError("tool scope needs an access mode (read|write|delete)")
        return
    if kind is ScopeKind.EGRESS:
        channel, sep, target = resource.partition("/")
        if not sep or channel not in {c.value for c in EgressChannel}:
            raise ScopeError("egress scope needs '<channel>/<target>' with a known channel")
        if not _TARGET.fullmatch(target):
            raise ScopeError("invalid egress target")
    elif kind is ScopeKind.LLM:
        if not _NAME.fullmatch(resource):
            raise ScopeError("invalid model alias")
        if qualifier not in {None, LLM_DATA_QUALIFIER}:
            raise ScopeError("llm scope qualifier must be 'data' or absent")
        return
    elif kind in {ScopeKind.STORE, ScopeKind.OFFLINE}:
        if not _SQL.fullmatch(resource):
            raise ScopeError("invalid table name")
    elif kind is ScopeKind.ASSISTANT:
        if not _QUERY.fullmatch(resource):
            raise ScopeError("invalid assistant query name")
    elif kind is ScopeKind.MEDIA:
        if resource not in {c.value for c in MediaCapture}:
            raise ScopeError("unknown media capture kind")
    elif kind is ScopeKind.EXPORT:
        if resource not in {f.value for f in ExportFormat}:
            raise ScopeError("unknown export format")
    elif not _NAME.fullmatch(resource):
        raise ScopeError("invalid view name")
    if qualifier is not None:
        raise ScopeError(f"{kind.value} scopes take no qualifier")


def format_scope(scope: Scope) -> str:
    """Canonical string form of a scope."""
    if scope.qualifier is None:
        return f"{scope.kind.value}:{scope.resource}"
    return f"{scope.kind.value}:{scope.resource}:{scope.qualifier}"


def parse_scope(text: str) -> Scope:
    """Parse a canonical scope string; raise :class:`ScopeError` otherwise."""
    if not text or len(text) > _MAX_SCOPE_LENGTH:
        raise ScopeError("scope must be a non-empty string of bounded length")
    kind_text, sep, rest = text.partition(":")
    if not sep:
        raise ScopeError("scope must start with '<kind>:'")
    try:
        kind = ScopeKind(kind_text)
    except ValueError as exc:
        raise ScopeError(f"unknown scope kind {kind_text!r}") from exc
    if kind is ScopeKind.TOOL:
        resource, sep, qualifier = rest.rpartition(":")
        if not sep:
            raise ScopeError("tool scope needs an access mode")
        scope = Scope(kind, resource, qualifier)
    elif kind is ScopeKind.LLM:
        model, sep, qualifier = rest.partition(":")
        scope = Scope(kind, model, qualifier if sep else None)
    else:
        # Egress targets may contain ':' (e.g. "n8n:purchase-approval"); all
        # other kinds reject it through their identifier pattern.
        scope = Scope(kind, rest)
    if format_scope(scope) != text:  # pragma: no cover - defensive round-trip guard
        raise ScopeError("scope is not in canonical form")
    return scope


def parse_scopes(text: str) -> frozenset[Scope]:
    """Parse a space-separated scope list as carried in the ``ty_scope`` claim."""
    return frozenset(parse_scope(item) for item in text.split())


def format_scopes(scopes: frozenset[Scope] | set[Scope] | list[Scope]) -> str:
    """Deterministic space-separated form (sorted) for tokens and logs."""
    return " ".join(sorted(format_scope(s) for s in scopes))


def scopes_from_manifest(manifest: Manifest) -> frozenset[Scope]:
    """All scopes a manifest declares.

    An LLM permission ``with_data`` grants both ``llm:<m>`` and
    ``llm:<m>:data``: a request without context data is strictly less
    capable than one with data.
    """
    result: set[Scope] = set()
    for permission in manifest.spec.permissions:
        if isinstance(permission, ToolPermission):
            result.update(
                Scope.tool(permission.connector, tool, permission.access)
                for tool in permission.tools
            )
        elif isinstance(permission, ViewPermission):
            result.add(Scope.view(permission.view))
        elif isinstance(permission, LlmPermission):
            for model in permission.models:
                result.add(Scope.llm(model))
                if permission.with_data:
                    result.add(Scope.llm(model, with_data=True))
        elif isinstance(permission, StorePermission):
            result.update(Scope.store(table) for table in permission.tables)
        elif isinstance(permission, ExportPermission):
            result.update(Scope.export(fmt) for fmt in permission.formats)
        elif isinstance(permission, EgressPermission):
            result.update(Scope.egress(permission.channel, t) for t in permission.targets)
        elif isinstance(permission, MediaPermission):
            result.update(Scope.media(capture) for capture in permission.capture)
    if manifest.spec.offline is not None:
        result.update(Scope.offline(table) for table in manifest.spec.offline.tables)
    result.update(Scope.assistant(query.name) for query in manifest.assistant_queries)
    return frozenset(result)
