"""Every skipped or expected-to-fail test is registered and counted (PLT-38-A3).

Finds the skip sites of the Python tests (``pytest.skip``, ``importorskip``,
``xfail``, the ``skip``/``skipif``/``xfail`` marks and their ``unittest``
counterparts) and of the Playwright suites (``test.skip``, ``test.fixme``,
``test.fail``, ``describe.skip``) and compares their number per file with
``tests/skip-register.toml``. Each entry names a file, a kind, the number
of skips of that kind in the file and a reason; pending work needs an open
ticket. The count per kind is printed for the acceptance report.

A Python test that skips because an environment variable is missing hides a
missing stack: it is a pairing test (``@pytest.mark.pairing``, TS-11), which
the pull request run deselects and which fails on the pairing level when its
environment is not there. Such a skip fails this check whatever the register
says.

Usage: uv run --locked python scripts/ci/skip_register.py [--root PATH] [--register FILE]
"""

from __future__ import annotations

import argparse
import ast
import os
import re
import sys
import tomllib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

KINDS = {
    "tool": "a program the CI job provides (Docker, openssl, shellcheck) is missing locally",
    "engine": "the test does not apply to this browser engine or runs on one engine only",
    "opt-in": "an end-to-end suite of the pairing level, enabled by its overlay",
    "import": "a sibling workspace package is imported only when installed",
    "checkout": "an optional file is not part of this checkout",
    "pending": "work that is not done yet; needs an open ticket",
}
FIELDS = {"path", "count", "kind", "why", "ticket"}
TICKET = re.compile(r"^Fidonis/[a-z0-9-]+#[1-9]\d*$")
MIN_REASON = 15

SKIPPED_DIRS = {
    ".git",
    ".venv",
    "node_modules",
    "dist",
    "build",
    "vendor",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
    "playwright-report",
    "test-results",
}
TS_SUFFIXES = (".spec.ts", ".spec.tsx", ".test.ts", ".test.tsx")
TS_SITE = re.compile(r"\b(?:test|it|describe)(?:\.describe)?\.(?:skip|fixme|fail)\(")

PY_CALLS = {
    ("pytest", "skip"),
    ("pytest", "importorskip"),
    ("pytest", "xfail"),
    ("self", "skipTest"),
}
PY_MARKS = {"skip", "skipif", "xfail"}
UNITTEST = {"skip", "skipIf", "skipUnless", "expectedFailure"}


@dataclass(frozen=True)
class Site:
    path: str
    line: int
    environment: bool = False


@dataclass
class Report:
    problems: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)


def _dotted(node: ast.AST) -> tuple[str, ...]:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return tuple(reversed(parts))
    return ()


def _reads_environment(node: ast.AST) -> bool:
    for sub in ast.walk(node):
        name = _dotted(sub)
        if name[:2] == ("os", "environ") or name == ("os", "getenv"):
            return True
    return False


def _environment_names(function: ast.AST) -> set[str]:
    """Local names a function assigns from the environment."""
    names: set[str] = set()
    for sub in ast.walk(function):
        if isinstance(sub, ast.Assign) and _reads_environment(sub.value):
            names.update(t.id for t in sub.targets if isinstance(t, ast.Name))
        elif isinstance(sub, ast.NamedExpr) and _reads_environment(sub.value):
            names.add(sub.target.id)
    return names


def _python_sites(rel: str, source: str) -> list[Site]:
    tree = ast.parse(source)
    parents: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node

    def enclosing(node: ast.AST) -> tuple[ast.If | None, ast.AST | None]:
        """The innermost `if` and the function around the node, within that function."""
        condition: ast.If | None = None
        current = parents.get(node)
        while current is not None:
            if isinstance(current, ast.FunctionDef | ast.AsyncFunctionDef):
                return condition, current
            if condition is None and isinstance(current, ast.If):
                condition = current
            current = parents.get(current)
        return condition, None

    def env_condition(node: ast.AST) -> bool:
        """True when the `if` that triggers the skip tests a value read from the environment.

        Only the innermost `if` counts: a skip because Docker is missing, in
        the branch where no database URL was given, is a tool skip.
        """
        condition, function = enclosing(node)
        if condition is None:
            return False
        local = _environment_names(function) if function is not None else set()
        used = {n.id for n in ast.walk(condition.test) if isinstance(n, ast.Name)}
        return _reads_environment(condition.test) or bool(used & local)

    sites: list[Site] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _dotted(node.func) in PY_CALLS:
            sites.append(Site(rel, node.lineno, env_condition(node)))
            continue
        if not isinstance(node, ast.Attribute):
            continue
        name = _dotted(node)
        if (name[:2] == ("pytest", "mark") and name[2:] and name[2] in PY_MARKS) or (
            name[:1] == ("unittest",) and name[1:] and name[1] in UNITTEST
        ):
            call = parents.get(node)
            environment = (
                isinstance(call, ast.Call)
                and call.func is node
                and any(_reads_environment(a) for a in [*call.args, *call.keywords])
            )
            sites.append(Site(rel, node.lineno, environment))
    return sites


def _ts_sites(rel: str, source: str) -> list[Site]:
    return [
        Site(rel, number)
        for number, line in enumerate(source.splitlines(), 1)
        for _ in TS_SITE.finditer(line)
    ]


def _test_files(root: Path) -> list[tuple[str, Path]]:
    found: list[tuple[str, Path]] = []
    for directory, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIPPED_DIRS)
        base = Path(directory)
        rel_dir = base.relative_to(root)
        in_tests = "tests" in rel_dir.parts
        for name in sorted(files):
            if (in_tests and name.endswith(".py")) or name.endswith(TS_SUFFIXES):
                found.append(((rel_dir / name).as_posix(), base / name))
    return found


def find_sites(root: Path) -> list[Site]:
    """Skip sites of every Python and Playwright test file under the root."""
    sites: list[Site] = []
    for rel, path in _test_files(root):
        source = path.read_text(encoding="utf-8")
        sites.extend(_python_sites(rel, source) if rel.endswith(".py") else _ts_sites(rel, source))
    return sites


def _entry_problems(index: int, entry: Any) -> list[str]:
    where = f"entry {index}"
    if not isinstance(entry, dict):
        return [f"{where}: not a table"]
    where = f"entry {index} ({entry.get('path', '?')})"
    problems = [f"{where}: unknown field {name!r}" for name in sorted(set(entry) - FIELDS)]
    if not isinstance(entry.get("path"), str):
        problems.append(f"{where}: path missing")
    count = entry.get("count")
    if not isinstance(count, int) or isinstance(count, bool) or count < 1:
        problems.append(f"{where}: count must be a positive integer")
    kind = entry.get("kind")
    if kind not in KINDS:
        problems.append(f"{where}: unknown kind {kind!r} (one of {', '.join(KINDS)})")
    why = entry.get("why")
    if not isinstance(why, str) or len(why.strip()) < MIN_REASON:
        problems.append(f"{where}: reason (why) of at least {MIN_REASON} characters missing")
    ticket = entry.get("ticket")
    if kind == "pending" and not (isinstance(ticket, str) and TICKET.fullmatch(ticket)):
        problems.append(f"{where}: kind pending needs a ticket (Fidonis/<repo>#<number>)")
    return problems


def check(root: Path, register: Path) -> Report:
    """Compare the skip sites under the root with the register."""
    report = Report()
    try:
        data = tomllib.loads(register.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        report.problems.append(f"{register}: {exc}")
        return report
    entries = data.get("skip", [])
    if set(data) - {"skip"} or not isinstance(entries, list):
        report.problems.append(f"{register}: only [[skip]] tables are allowed")
        return report

    sites = find_sites(root)
    found = Counter(site.path for site in sites)
    # A file may hold skips of several kinds: one entry per path and kind.
    registered: Counter[str] = Counter()
    seen: set[tuple[str, str]] = set()
    counts: Counter[str] = Counter()
    for index, entry in enumerate(entries, 1):
        problems = _entry_problems(index, entry)
        report.problems.extend(problems)
        if problems:
            continue
        path, kind = entry["path"], entry["kind"]
        if (path, kind) in seen:
            report.problems.append(f"{path}: kind {kind} registered twice")
            continue
        seen.add((path, kind))
        registered[path] += entry["count"]
        counts[kind] += entry["count"]

    for path in sorted(set(found) | set(registered)):
        have, want = found.get(path, 0), registered.get(path)
        if not want:
            report.problems.append(f"{path}: {have} skip site(s) not registered")
        elif have != want:
            report.problems.append(f"{path}: {have} found, {want} registered")
    for site in sites:
        if site.environment:
            report.problems.append(
                f"{site.path}:{site.line}: skips when an environment variable is missing; "
                "mark the test `pairing` and fail when its environment is missing (TS-11)"
            )
    report.counts = dict(counts)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--register", type=Path)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    report = check(root, args.register or root / "tests" / "skip-register.toml")
    for problem in report.problems:
        print(f"  {problem}", file=sys.stderr)
    if report.problems:
        print(f"skip register: {len(report.problems)} problem(s)", file=sys.stderr)
        return 1
    total = sum(report.counts.values())
    per_kind = ", ".join(f"{kind} {report.counts[kind]}" for kind in KINDS if kind in report.counts)
    print(f"skip register: {total} registered skip site(s): {per_kind}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
