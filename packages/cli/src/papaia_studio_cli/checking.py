"""``papaia-studio check``: run the server's check pipeline locally and render the result.

The pipeline itself is :func:`papaia_studio_core.checks.run_checks`, the very code
the control plane runs before promotion (spec section 12), so a local "no
blocking findings" means the same on the server, given the same preset and
catalog. The local result is advisory: the server always re-runs it.

Exit codes: ``0`` no blocking findings (and no warnings with
``--fail-on warn``), ``1`` findings at or above the threshold, ``2`` the check
could not run.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.table import Table
from rich.text import Text

from papaia_studio_cli.bundling import collect_bundle
from papaia_studio_cli.configdocs import ConfigError, catalog_from_documents, load_path
from papaia_studio_cli.errors import EXIT_NEGATIVE, EXIT_OK, CliError
from papaia_studio_cli.templates import find_templates_dir
from papaia_studio_core.catalog import CatalogView
from papaia_studio_core.checks import Bundle, CheckConfig, CheckReport, Severity, run_checks
from papaia_studio_core.checks.fixes import FixHint, apply_fixes, propose_fixes
from papaia_studio_core.messages import message
from papaia_studio_core.presets import DEFAULT_PRESET, PresetError, load_preset
from papaia_studio_core.vetted import DirectoryVendorStore

__all__ = ["FailOn", "LocalCheck", "exit_code_for", "render_report", "run_local_check"]


class FailOn(StrEnum):
    """Lowest severity that makes ``papaia-studio check`` fail."""

    BLOCK = "block"
    WARN = "warn"


@dataclass(frozen=True, slots=True)
class LocalCheck:
    """A finished local check."""

    app_dir: Path
    report: CheckReport


def load_catalog(path: Path | None) -> CatalogView | None:
    """Catalog from config-as-code files, or ``None`` when no path is given."""
    if path is None:
        return None
    try:
        documents = load_path(path)
    except ConfigError as exc:
        raise CliError(f"The catalog files are not valid: {exc}") from exc
    return catalog_from_documents(doc.body for doc in documents)


def run_local_check(
    app_dir: Path, *, preset: str = DEFAULT_PRESET, catalog: Path | None = None
) -> LocalCheck:
    """Load the app directory like the server does and run the pipeline."""
    if not app_dir.is_dir():
        raise CliError(f"{app_dir} is not a directory. Run the check inside an app directory.")
    try:
        preset_model = load_preset(preset)
    except PresetError as exc:
        raise CliError("Unknown preset. Use one of the built-in presets.") from exc
    bundle = collect_bundle(app_dir)
    config = CheckConfig(preset=preset_model, catalog=load_catalog(catalog))
    return LocalCheck(app_dir, run_checks(bundle, config))


def exit_code_for(report: CheckReport, fail_on: FailOn) -> int:
    """``1`` when findings reach the threshold, else ``0``."""
    if report.blocked:
        return EXIT_NEGATIVE
    if fail_on is FailOn.WARN and report.by_severity(Severity.WARN):
        return EXIT_NEGATIVE
    return EXIT_OK


def report_json(report: CheckReport, locale: str | None) -> dict[str, Any]:
    """Machine-readable report: the core structure plus localized messages."""
    data = report.to_dict()
    for finding in data["findings"]:
        finding["message"] = message(finding["message_key"], locale)
    return data


_STYLE = {Severity.BLOCK: "bold red", Severity.WARN: "yellow", Severity.INFO: "cyan"}


def render_report(
    console: Console, result: LocalCheck, locale: str | None, *, show_info: bool
) -> None:
    """Human-readable report: one row per finding, block first."""
    report = result.report
    findings: Sequence[Any] = [
        f for f in report.findings if show_info or f.severity is not Severity.INFO
    ]
    if findings:
        table = Table(show_header=True, header_style="bold", expand=False)
        table.add_column("Severity")
        table.add_column("Location")
        table.add_column("Finding")
        table.add_column("Code", style="dim")
        for finding in findings:
            location = finding.file or "(bundle)"
            if finding.line is not None:
                location = f"{location}:{finding.line}"
            text = Text(message(finding.message_key, locale))
            if finding.detail:
                text.append(f"\n{finding.detail}", style="dim")
            table.add_row(
                Text(finding.severity.value, style=_STYLE[finding.severity]),
                location,
                text,
                finding.code.value,
            )
        console.print(table)
    counts = {s: len(report.by_severity(s)) for s in Severity}
    tier = report.risk.tier.value if report.risk is not None else "unknown"
    summary = (
        f"{counts[Severity.BLOCK]} blocking, {counts[Severity.WARN]} warnings, "
        f"{counts[Severity.INFO]} notes. Risk tier: {tier}."
    )
    if report.blocked:
        console.print(f"[bold red]Not ready:[/] {summary} Fix the blocking findings first.")
    else:
        console.print(f"[green]Ready for review:[/] {summary}")
    console.print(
        "[dim]Note: the accessibility check (axe) is not part of this CLI version yet.[/]"
    )


# ---------------------------------------------------------------------------
# check --fix (M5)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class FixRun:
    """What ``check --fix`` changed: written paths, applied and remaining hints."""

    written: tuple[str, ...]
    applied: tuple[FixHint, ...]
    guided: tuple[FixHint, ...]


def find_vendor_libs() -> DirectoryVendorStore | None:
    """Vetted library copies next to the templates (``<templates>/vendor-libs``).

    Without them the CDN fix stays guided; the store verifies every file
    against its hash, so a modified copy is never written into an app.
    """
    root = find_templates_dir()
    if root is None:
        return None
    candidate = root / "vendor-libs"
    return DirectoryVendorStore(candidate) if candidate.is_dir() else None


def _safe_target(app_dir: Path, relative: str) -> Path:
    target = (app_dir / relative).resolve()
    base = app_dir.resolve()
    if base not in target.parents:
        raise CliError(f"A fix would write outside the app directory: {relative}")
    for parent in [target, *target.parents]:
        if parent == base:
            break
        if parent.is_symlink():
            raise CliError(f"A fix would write through a symbolic link: {relative}")
    return target


def run_fixes(result: LocalCheck) -> FixRun:
    """Apply every automatic fix to the files of ``result.app_dir``.

    Only files whose content changes are written. The manifest is never
    generated here: the CLI works in an app directory, and ``papaia-studio
    new`` or ``import`` create manifests with the author's own values.
    """
    bundle = collect_bundle(result.app_dir)
    store = find_vendor_libs()
    hints = propose_fixes(bundle, result.report, vendor_store=store)
    applied = tuple(h for h in hints if h.kind == "auto")
    guided = tuple(h for h in hints if h.kind == "guided")
    if not applied:
        return FixRun((), (), guided)
    fixed: Bundle = apply_fixes(bundle, applied, vendor_store=store)
    written: list[str] = []
    for path, content in sorted(fixed.files.items()):
        if bundle.files.get(path) == content:
            continue
        target = _safe_target(result.app_dir, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        written.append(path)
    return FixRun(tuple(written), applied, guided)


def render_fixes(console: Console, run: FixRun, locale: str | None) -> None:
    """List applied fixes and the hints that need the author."""
    for hint in run.applied:
        console.print(
            f"[green]fixed[/] {hint.file or '(bundle)'}: {message(hint.title_key, locale)}"
        )
    for hint in run.guided:
        location = hint.file or "(bundle)"
        if hint.line is not None:
            location = f"{location}:{hint.line}"
        console.print(f"[yellow]to do[/] {location}: {message(hint.title_key, locale)}")
        console.print(f"  {message(hint.explain_key, locale)}", style="dim")
    if run.written:
        console.print(f"{len(run.written)} file(s) written: {', '.join(run.written)}")


def fixes_json(run: FixRun) -> dict[str, Any]:
    """JSON form of a fix run."""
    return {
        "written": list(run.written),
        "applied": [h.to_dict() for h in run.applied],
        "guided": [h.to_dict() for h in run.guided],
    }
