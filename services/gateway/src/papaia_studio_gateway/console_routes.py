"""The console's route table: title and breadcrumb of every console page (UXB-P11, S-24).

The console build writes ``dist/routes.json`` from its router table (one
source; the build fails on a page without a title key). The gateway image
carries it next to the Vite manifest (``PAPAIA_STUDIO_CONSOLE_ROUTES``) and
reads it once at start; without a valid one the gateway does not start.

For every console document the gateway matches the path against the table
the way the console's router does (static segments before parameters before
the splat) and renders ``h1``, ``<title>`` and breadcrumb in the request
language from the texts the file carries. The catch-all row ``/*`` is the
console's "not found" page: the document answers 404.

Nothing in the file is trusted as markup: texts are single-line labels the
kit escapes, and breadcrumb targets are own paths built from the row's
pattern and the request's own path segments.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Final, Literal
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

__all__ = [
    "CATCH_ALL",
    "DEFAULT_ROUTES",
    "ROUTES_FORMAT",
    "Match",
    "Route",
    "RouteTable",
    "RoutesError",
    "load_routes",
    "parse_routes",
]

ROUTES_FORMAT: Final = "papaia-studio.console-routes/1"
DEFAULT_ROUTES: Final = "/usr/share/papaia-studio/console-routes.json"
#: The console's catch-all page ("not found").
CATCH_ALL: Final = "/*"
LANGUAGES: Final = ("de", "en")
MAX_ROUTES_BYTES: Final = 1024 * 1024
MAX_ROUTES: Final = 500
#: ``page/breadcrumb`` of ``papaia.shell-input/1``.
MAX_CRUMBS: Final = 8
MAX_TEXT: Final = 200
#: Values of a route parameter the gateway uses (object ids, breadcrumb targets).
MAX_PARAM: Final = 128

_SEGMENT = r"(?:[A-Za-z0-9._~-]{1,80}|:[A-Za-z][A-Za-z0-9]{0,40})"
_PATTERN = re.compile(rf"/(?:{_SEGMENT}(?:/{_SEGMENT})*)?(?:/\*|(?<=/)\*)?")
_HREF = re.compile(rf"/(?:{_SEGMENT}(?:/{_SEGMENT})*)?")
_PARAM = re.compile(r":([A-Za-z][A-Za-z0-9]{0,40})")
_KEY = r"^[A-Za-z][A-Za-z0-9_]{0,63}(?:\.[A-Za-z0-9_]{1,64}){0,5}$"
_TEXT = re.compile(r"[^\x00-\x1f\x7f]{1,200}")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")

Key = Annotated[str, Field(pattern=_KEY)]


class RoutesError(ValueError):
    """The route table is missing or does not describe the console's routes."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class _Crumb(_Strict):
    key: Key
    href: Annotated[str, Field(max_length=200)]
    named: Literal[True] | None = None


class _Object(_Strict):
    kind: Literal["app"]
    param: Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9]{0,40}$")]
    title_key: Key | None = None


class _Row(_Strict):
    pattern: Annotated[str, Field(max_length=200)]
    title_key: Key
    breadcrumb_keys: Annotated[list[_Crumb], Field(max_length=MAX_CRUMBS)]
    object: _Object | None = None

    @model_validator(mode="after")
    def _paths(self) -> _Row:
        if not _PATTERN.fullmatch(self.pattern):
            raise ValueError(f"pattern {self.pattern[:80]!r} is not a console path")
        params = set(_PARAM.findall(self.pattern))
        for crumb in self.breadcrumb_keys:
            if not _HREF.fullmatch(crumb.href) or not set(_PARAM.findall(crumb.href)) <= params:
                raise ValueError(f"breadcrumb {crumb.href[:80]!r} of {self.pattern!r} is not own")
        if self.object is not None and self.object.param not in params:
            raise ValueError(f"object parameter {self.object.param!r} is not in {self.pattern!r}")
        return self


class _Document(_Strict):
    format: Literal["papaia-studio.console-routes/1"]
    routes: Annotated[list[_Row], Field(min_length=1, max_length=MAX_ROUTES)]
    messages: dict[str, dict[str, str]]


@dataclass(frozen=True)
class Crumb:
    """One page above the current one."""

    key: str
    href: str
    named: bool


@dataclass(frozen=True)
class Route:
    """One row of the table, ready to match."""

    pattern: str
    title_key: str
    crumbs: tuple[Crumb, ...]
    #: The route parameter holding the id of the app the page names, if any.
    object_param: str | None
    #: Title with ``{name}`` for a page whose object the person may read.
    named_title_key: str | None
    segments: tuple[str, ...]
    splat: bool
    score: int

    @property
    def not_found(self) -> bool:
        """Whether this is the console's catch-all page."""
        return self.pattern == CATCH_ALL


@dataclass(frozen=True)
class Match:
    """A route and the parameter values of one path."""

    route: Route
    params: Mapping[str, str]

    def object_id(self) -> str | None:
        """The id of the object the page names, when it is a well-formed id."""
        if self.route.object_param is None:
            return None
        value = self.params.get(self.route.object_param, "")
        return value if _ID.fullmatch(value) else None

    def href(self, pattern: str) -> str:
        """``pattern`` with this path's parameter values, as an own path."""
        return _PARAM.sub(lambda m: quote(self.params.get(m.group(1), ""), safe=""), pattern)


def _score(segments: tuple[str, ...], splat: bool) -> int:
    """The console router's ranking: static over parameter over splat, longer first."""
    score = len(segments) - (2 if splat else 0)
    for segment in segments:
        score += 3 if segment.startswith(":") else 10
    return score


def _route(row: _Row) -> Route:
    pattern = row.pattern
    splat = pattern.endswith("*")
    body = pattern[:-1] if splat else pattern
    segments = tuple(s for s in body.split("/") if s)
    return Route(
        pattern=pattern,
        title_key=row.title_key,
        crumbs=tuple(Crumb(c.key, c.href, c.named is True) for c in row.breadcrumb_keys),
        object_param=row.object.param if row.object else None,
        named_title_key=row.object.title_key if row.object else None,
        segments=segments,
        splat=splat,
        score=_score(segments, splat),
    )


@dataclass(frozen=True)
class RouteTable:
    """The console's routes and the texts of their keys in German and English."""

    routes: tuple[Route, ...]
    messages: Mapping[str, Mapping[str, str]]

    def match(self, path: str) -> Match | None:
        """The best route for ``path`` (a decoded request path), as the router picks it."""
        parts = [p for p in path.split("/") if p]
        best: Match | None = None
        for route in self.routes:
            params = _match(route, parts)
            if params is not None and (best is None or route.score > best.route.score):
                best = Match(route, params)
        return best

    def text(self, lang: str, key: str) -> str:
        """The text of ``key`` in ``lang`` (both exist for every key of the table)."""
        return self.messages[lang][key]


def _match(route: Route, parts: list[str]) -> dict[str, str] | None:
    if len(parts) < len(route.segments) or (len(parts) > len(route.segments) and not route.splat):
        return None
    params: dict[str, str] = {}
    for segment, part in zip(route.segments, parts, strict=False):
        if segment.startswith(":"):
            if len(part) > MAX_PARAM:
                return None
            params[segment[1:]] = part
        elif segment.lower() != part.lower():
            return None
    return params


def _messages(doc: _Document, keys: set[str], named: set[str]) -> dict[str, dict[str, str]]:
    if set(doc.messages) != set(LANGUAGES):
        raise RoutesError("the route table must carry texts in exactly de and en")
    out: dict[str, dict[str, str]] = {}
    for lang in LANGUAGES:
        texts = doc.messages[lang]
        missing = sorted(keys - set(texts))
        if missing:
            raise RoutesError(f"the route table has no {lang} text for {missing[0][:80]!r}")
        for key in keys:
            text = texts[key]
            if not _TEXT.fullmatch(text):
                raise RoutesError(f"the {lang} text of {key!r} is not a single-line label")
            if key in named and text.count("{name}") != 1:
                raise RoutesError(f"the {lang} text of {key!r} must name {{name}} once")
        out[lang] = {key: texts[key] for key in keys}
    return out


def parse_routes(data: bytes) -> RouteTable:
    """The route table of a ``routes.json``; :class:`RoutesError` when it is unusable."""
    try:
        raw: Any = json.loads(data)
        doc = _Document.model_validate(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RoutesError("the route table is not JSON") from exc
    except ValidationError as exc:
        first = exc.errors()[0]
        where = "/".join(str(p) for p in first["loc"])
        raise RoutesError(f"the route table is malformed at {where}: {first['msg']}") from exc
    routes = tuple(_route(row) for row in doc.routes)
    patterns = [r.pattern for r in routes]
    if len(set(patterns)) != len(patterns):
        raise RoutesError("the route table names a pattern twice")
    if CATCH_ALL not in patterns:
        raise RoutesError(f"the route table has no catch-all page {CATCH_ALL!r}")
    keys = {r.title_key for r in routes} | {c.key for r in routes for c in r.crumbs}
    named = {r.named_title_key for r in routes if r.named_title_key}
    return RouteTable(routes, _messages(doc, keys | named, named))


def load_routes(path: str | Path) -> RouteTable:
    """Read the route table at ``path``; :class:`RoutesError` when unusable."""
    try:
        with Path(path).open("rb") as handle:
            data = handle.read(MAX_ROUTES_BYTES + 1)
    except OSError as exc:
        raise RoutesError(
            f"console route table {path} is not readable; the gateway image carries it "
            "from the console build of the same commit (PAPAIA_STUDIO_CONSOLE_ROUTES)"
        ) from exc
    if len(data) > MAX_ROUTES_BYTES:
        raise RoutesError(f"console route table {path} is larger than {MAX_ROUTES_BYTES} bytes")
    try:
        return parse_routes(data)
    except RoutesError as exc:
        raise RoutesError(f"console route table {path}: {exc}") from exc
