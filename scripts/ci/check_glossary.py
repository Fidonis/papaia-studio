"""Glossary word check of Studio's texts without exceptions (PLT-27, STU-30-A4).

Runs the kit's word check (``papaia_kit.ui.words``, stages W1-W5) over

- the console texts: ``i18n/export/{de,en}.json``, written from the
  TypeScript catalogues by ``scripts/i18n/export.mjs`` (W1-W5, mandatory
  places from ``i18n/glossary-map.yaml``), and the text nodes of the console's
  TSX files and the app templates;
- the gateway's message texts (``GATEWAY_TEXTS``, W1) and the core catalogue
  of plain-language messages that the console shows (``CORE_TEXTS``, W1);
- the mail templates of the notices and the works-council digest
  (``MAIL_TEXTS``, W1);
- the user and operator documentation, every ``*.md`` under ``docs/guides``
  (W1; English unless the path names a language).

Every finding fails the check; there is no list of known findings. The
summary counts the findings per area (catalogues, English, TSX/docs/mails).

    uv run --locked python scripts/ci/check_glossary.py [--root PATH]
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

from papaia_kit.ui.glossary import LANGUAGES, Glossary, load_glossary
from papaia_kit.ui.words import (
    DEFAULT_EXCLUDES,
    EXPORT_DIR,
    MAX_FILE_BYTES,
    InputError,
    WordFinding,
    check_module,
    find_replaced,
    glob_match,
    hit_finding,
    markdown_segments,
    module_files,
    path_language,
)

CONSOLE_SOURCE = "apps/console/src"
# Kit stages: the catalog export and the text nodes of TSX/HTML files. The
# kit's own docs, mails and messages stages look for file layouts this
# repository does not use (docs/help, *.j2, messages/*.yaml); the stages below
# read Studio's layouts instead.
KIT_SOURCES = ("ui", "templates")
# User and operator documentation: docs/guides, in English unless its path
# names a language (``docs/guides/de/pruefen.md``). The rest of docs/ (decision
# records, architecture, contracts, requirements) is engineering documentation
# for contributors and no text the product shows or hands to its users.
DOCS_GLOB = ("docs/guides/**/*.md",)
DOCS_LANGUAGE = "en"
# Python modules whose literal text tables are shown to people. ``pair`` is a
# table of ``(english, german)`` tuples; ``by_language`` a table keyed by
# ``"de"``/``"en"``.
GATEWAY_TEXTS: tuple[tuple[str, str, str], ...] = (
    ("services/gateway/src/papaia_studio_gateway/messages.py", "_TEXTS", "pair"),
    ("services/gateway/src/papaia_studio_gateway/messages.py", "_REASON_TEXTS", "pair"),
)
# ``pairs``: a table whose values are two ``(english, german)`` tuples (title
# and explanation); ``constant``: one ``(english, german)`` tuple.
_CORE = "packages/core/src/papaia_studio_core/messages.py"
CORE_TEXTS: tuple[tuple[str, str, str], ...] = (
    (_CORE, "_POLICY", "pair"),
    (_CORE, "_CHECK", "pair"),
    (_CORE, "_CONFIG", "pair"),
    (_CORE, "_REVIEW", "pair"),
    (_CORE, "_BUILDER_CLIENTS", "pair"),
    (_CORE, "_PRESET_FLOORS", "pair"),
    (_CORE, "_PRESET_HELP", "pair"),
    (_CORE, "_PRESET_INVALID", "constant"),
    (_CORE, "_FIX", "pairs"),
    (_CORE, "_FALLBACK", "by_language"),
)
MAIL_TEXTS: tuple[tuple[str, str, str], ...] = (
    ("services/gateway/src/papaia_studio_gateway/share_notices.py", "_TEXTS", "by_language"),
    (
        "services/control-plane/src/papaia_studio_control_plane/services/works_council_digest.py",
        "_TEXTS",
        "by_language",
    ),
)
AREAS = ("top-level catalogues", "feature catalogues", "English", "TSX/docs/mails")
MAX_TERM = 200


@dataclass(frozen=True, order=True)
class Row:
    file: str
    rule: str
    term: str


# --- sources -----------------------------------------------------------------------------------


def _assigned(tree: ast.Module, name: str) -> ast.expr | None:
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == name for t in node.targets
        ):
            return node.value
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == name
        ):
            return node.value
    return None


def _strings(node: ast.expr, where: str) -> Iterator[tuple[int, str]]:
    """``(line, text)`` of every string literal of a nested dict/tuple/list."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        yield node.lineno, node.value
    elif isinstance(node, ast.Dict):
        for value in node.values:
            yield from _strings(value, where)
    elif isinstance(node, ast.Tuple | ast.List):
        for item in node.elts:
            yield from _strings(item, where)
    else:
        raise InputError(f"{where}:{node.lineno}: text table holds a non-literal value")


def _pair(node: ast.expr, rel: str, name: str) -> Iterator[tuple[str, int, str]]:
    if not isinstance(node, ast.Tuple) or len(node.elts) != len(LANGUAGES):
        raise InputError(f"{rel}:{node.lineno}: {name} entry is not (english, german)")
    for lang, item in zip(("en", "de"), node.elts, strict=True):
        for line, text in _strings(item, rel):
            yield lang, line, text


def table_texts(root: Path, rel: str, name: str, layout: str) -> Iterator[tuple[str, int, str]]:
    """``(lang, line, text)`` of the literal text table ``name`` in the module ``rel``."""
    path = root / rel
    if not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
        raise InputError(f"{rel}: missing or larger than {MAX_FILE_BYTES} bytes")
    table = _assigned(ast.parse(path.read_text(encoding="utf-8"), rel), name)
    if layout == "constant":
        if table is None:
            raise InputError(f"{rel}: no literal tuple {name}")
        yield from _pair(table, rel, name)
        return
    if not isinstance(table, ast.Dict):
        raise InputError(f"{rel}: no literal dict {name}")
    for key, value in zip(table.keys, table.values, strict=True):
        yield from _entry_texts(key, value, rel, name, layout)


def _entry_texts(
    key: ast.expr | None, value: ast.expr, rel: str, name: str, layout: str
) -> Iterator[tuple[str, int, str]]:
    if layout == "pair":
        yield from _pair(value, rel, name)
    elif layout == "pairs":
        if not isinstance(value, ast.Tuple):
            raise InputError(f"{rel}:{value.lineno}: {name} entry is not a tuple of pairs")
        for item in value.elts:
            yield from _pair(item, rel, name)
    elif layout == "by_language":
        if not isinstance(key, ast.Constant) or key.value not in LANGUAGES:
            raise InputError(f"{rel}: {name} key is not one of {list(LANGUAGES)}")
        for line, text in _strings(value, rel):
            yield str(key.value), line, text
    else:
        raise InputError(f"unknown table layout {layout!r}")


def _table_findings(
    root: Path, tables: Iterable[tuple[str, str, str]], source: str, kind: str, glossary: Glossary
) -> Iterator[WordFinding]:
    for rel, name, layout in tables:
        for lang, line, text in table_texts(root, rel, name, layout):
            for hit in find_replaced(text, kind, (lang,), address=lang == "de", glossary=glossary):
                yield hit_finding(hit, source, f"{rel}:{line}")


# A fence inside a list item is indented; the kit's Markdown reader only knows
# fences at the start of a line, so the guides' indented code examples are
# blanked here first (line numbers stay).
_INDENTED_FENCE = re.compile(r"^([ \t]+)(`{3,}|~{3,}).*?^\1\2[^\n]*$", re.DOTALL | re.MULTILINE)


def _blank_indented_fences(text: str) -> str:
    return _INDENTED_FENCE.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)


def _docs_findings(root: Path, files: Iterable[str], glossary: Glossary) -> Iterator[WordFinding]:
    for rel in files:
        if not glob_match(rel, DOCS_GLOB) or glob_match(rel, DEFAULT_EXCLUDES):
            continue
        path = root / rel
        if path.stat().st_size > MAX_FILE_BYTES:
            raise InputError(f"{rel}: larger than {MAX_FILE_BYTES} bytes")
        lang = path_language(rel) or DOCS_LANGUAGE
        text = _blank_indented_fences(path.read_text(encoding="utf-8"))
        for segment in markdown_segments(text):
            for hit in find_replaced(
                segment.text,
                segment.kind,
                (lang,),
                scope="doc",
                address=lang == "de",
                glossary=glossary,
            ):
                yield hit_finding(hit, "docs", f"{rel}:{segment.line}")


def collect(root: Path, glossary: Glossary | None = None) -> list[WordFinding]:
    """Every error finding of the word check over Studio's texts."""
    glossary = glossary or load_glossary()
    findings = check_module(root, sources=KIT_SOURCES, glossary=glossary)
    findings.extend(_table_findings(root, GATEWAY_TEXTS, "messages", "message", glossary))
    findings.extend(_table_findings(root, CORE_TEXTS, "messages", "message", glossary))
    findings.extend(_table_findings(root, MAIL_TEXTS, "mails", "text", glossary))
    findings.extend(_docs_findings(root, module_files(root), glossary))
    return [f for f in findings if f.severity == "error"]


# --- counting ----------------------------------------------------------------------------------


def source_file(finding: WordFinding) -> str:
    """The file a finding belongs to; export keys name their catalogue file.

    ``i18n/export/de.json#features/admin/i18n/suite:x`` belongs to
    ``apps/console/src/features/admin/i18n/suite.de.ts``,
    ``i18n/export/en.json#i18n:x`` to ``apps/console/src/i18n/en.ts``.
    """
    location, _, key = finding.location.partition("#")
    if not key:
        return location.rsplit(":", 1)[0]  # "<file>:<line>"
    stem, colon, _ = key.partition(":")
    if not colon or not location.startswith(EXPORT_DIR.as_posix() + "/"):
        return location  # the glossary map, or a key of another form
    lang = Path(location).stem
    if stem == "i18n" or stem.endswith("/i18n"):
        return f"{CONSOLE_SOURCE}/{stem}/{lang}.ts"
    return f"{CONSOLE_SOURCE}/{stem}.{lang}.ts"


def term_of(finding: WordFinding) -> str:
    """The word or text a finding is about; the glossary id when it has no match."""
    term = finding.match or finding.entry or finding.message
    return " ".join(term.split())[:MAX_TERM]


def count(findings: Iterable[WordFinding]) -> Counter[Row]:
    return Counter(Row(source_file(f), f.check, term_of(f)) for f in findings)


def area(file: str) -> str:
    """Area of a baseline row: the parts the corrections are split into."""
    if file.startswith(f"{CONSOLE_SOURCE}/") and file.endswith(".ts"):
        if file.endswith(("/en.ts", ".en.ts")):
            return "English"
        if file.startswith(f"{CONSOLE_SOURCE}/features/"):
            return "feature catalogues"
        return "top-level catalogues"
    return "TSX/docs/mails"


def totals(rows: Mapping[Row, int]) -> dict[str, int]:
    out = dict.fromkeys(AREAS, 0)
    for row, n in rows.items():
        out[area(row.file)] += n
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    root = args.root.resolve()
    try:
        findings = collect(root)
    except InputError as exc:
        print(f"check-glossary: error: {exc}", file=sys.stderr)
        return 2
    for finding in sorted(findings, key=lambda f: (f.location, f.check, term_of(f))):
        print(
            f"check-glossary: {source_file(finding)}: {finding.check} {finding.message}"
            f" ({finding.location})",
            file=sys.stderr,
        )
    summary = ", ".join(f"{name} {n}" for name, n in totals(count(findings)).items())
    print(f"check-glossary: {len(findings)} finding(s) ({summary})")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
