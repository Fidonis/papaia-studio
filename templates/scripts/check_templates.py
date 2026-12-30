# SPDX-License-Identifier: MIT
# Copyright Fidonis GmbH and contributors
"""Run the platform check pipeline (``papaia_studio_core.checks``) on every template.

This is the same pipeline ``papaia-studio check`` and the control plane run before
promotion, so a template that passes here is publishable as is. Templates
must produce zero ``block`` findings; ``warn`` and ``info`` findings are
printed for the author.

Usage::

    uv run --package papaia-studio-core \
        python templates/scripts/check_templates.py [--json] [name ...]

Exit status: 0 when no template has a blocking finding, 1 otherwise, 2 for
usage errors.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import app_catalog
from block_runtime import is_current

from papaia_studio_core.catalog import (
    CatalogView,
    ConnectorEntry,
    LlmLocation,
    LlmModelEntry,
    ToolEntry,
    ViewEntry,
)
from papaia_studio_core.checks import Bundle, CheckConfig, CheckReport, run_checks
from papaia_studio_core.classes import DataClass
from papaia_studio_core.manifest import MANIFEST_FILENAME

TEMPLATES_ROOT = Path(__file__).resolve().parent.parent

#: The catalog the templates are written against (see templates/README.md).
#: Without a catalog every connector tool and view counts as the highest data
#: class, so both modes are checked: "unknown catalog" is the worst case, the
#: reference catalog is what a typical deployment registers.
REFERENCE_CATALOG = CatalogView.of(
    connectors=[
        # services/demo-connector: company data only, no contacts.
        ConnectorEntry.of(
            "demo",
            [
                ToolEntry(
                    "list_invoices",
                    DataClass.INTERNAL,
                    input_properties=frozenset(
                        {"customer_id", "status", "issued_from", "issued_to", "page_token", "limit"}
                    ),
                ),
                ToolEntry(
                    "search_customers",
                    DataClass.INTERNAL,
                    input_properties=frozenset(
                        {"query", "industry", "city", "page_token", "limit"}
                    ),
                ),
            ],
        ),
        # The wiki answer of the catalog app terminal-help (ADR-0115, ADR-0116).
        ConnectorEntry.of(
            "wiki",
            [
                ToolEntry(
                    "answer_question",
                    DataClass.INTERNAL,
                    input_properties=frozenset({"question"}),
                ),
            ],
        ),
        ConnectorEntry.of(
            "paperless",
            [
                ToolEntry(
                    "search_documents",
                    DataClass.INTERNAL,
                    input_properties=frozenset({"query", "page_size"}),
                ),
                ToolEntry("get_document", DataClass.INTERNAL, input_properties=frozenset({"id"})),
            ],
        ),
    ],
    views=[
        ViewEntry("invoice-kpis", DataClass.INTERNAL, aggregating=True, k_min=5),
        # File-backed view over a DATEV export (contract section 6 C3), at
        # the highest class a platform-identity view may carry in the default
        # preset; see docs/guides/datev-csv-pattern.md, section 4.
        ViewEntry("datev-deadlines", DataClass.CONFIDENTIAL),
    ],
    llm_models=[LlmModelEntry("default", LlmLocation.LOCAL, DataClass.CONFIDENTIAL)],
)


#: Prompt-pack examples (contract section 5 S3). They are not templates, but
#: they are what chat assistants are shown as "correct", so they must pass the
#: same pipeline; a failing example would teach assistants the wrong thing.
EXAMPLE_BUNDLES = ("prompt-pack/examples/dashboard", "prompt-pack/examples/form")


def template_names() -> list[str]:
    """Directories under ``templates/`` that contain a manifest, plus the prompt-pack examples."""
    names = sorted(
        entry.name
        for entry in TEMPLATES_ROOT.iterdir()
        if entry.is_dir() and (entry / MANIFEST_FILENAME).is_file()
    )
    return names + [
        path for path in EXAMPLE_BUNDLES if (TEMPLATES_ROOT / path / MANIFEST_FILENAME).is_file()
    ]


def check_template(name: str, *, catalog: CatalogView | None = None) -> CheckReport:
    """Check one template directory with the default preset."""
    return run_checks(Bundle.from_directory(TEMPLATES_ROOT / name), CheckConfig(catalog=catalog))


def check_catalog_app(app_id: str, *, catalog: CatalogView | None = None) -> CheckReport:
    """Check the bundle of one app of the built-in app catalog (ADR-0116), as built."""
    return run_checks(
        Bundle.from_mapping(app_catalog.bundle_files(app_id)), CheckConfig(catalog=catalog)
    )


def _print_report(label: str, report: CheckReport) -> None:
    print(f"{label}: {'BLOCKED' if report.blocked else 'ok'}")
    for finding in report.findings:
        location = finding.file or "-"
        if finding.line is not None:
            location += f":{finding.line}"
        detail = f" ({finding.detail})" if finding.detail else ""
        print(f"  {finding.severity.value:5} {finding.code.value} {location}{detail}")


def main(argv: list[str] | None = None) -> int:  # noqa: PLR0912 - one exit per check
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("names", nargs="*", help="templates to check (default: all)")
    parser.add_argument("--json", action="store_true", help="print the reports as JSON")
    args = parser.parse_args(argv)

    available = template_names()
    names: list[str] = args.names or available
    unknown = sorted(set(names) - set(available))
    if unknown:
        print(f"unknown template(s): {', '.join(unknown)}", file=sys.stderr)
        return 2

    blocked: list[str] = []
    reports: dict[str, object] = {}
    modes: dict[str, CatalogView | None] = {
        "no-catalog": None,
        "reference-catalog": REFERENCE_CATALOG,
    }
    for name in names:
        for mode, catalog in modes.items():
            report = check_template(name, catalog=catalog)
            label = f"{name} [{mode}]"
            if report.blocked:
                blocked.append(label)
            if args.json:
                reports[label] = report.to_dict()
                continue
            _print_report(label, report)
    if not args.names:
        for app_id in app_catalog.app_ids():
            for mode, catalog in modes.items():
                report = check_catalog_app(app_id, catalog=catalog)
                label = f"app-catalog/{app_id} [{mode}]"
                if report.blocked:
                    blocked.append(label)
                if args.json:
                    reports[label] = report.to_dict()
                    continue
                _print_report(label, report)
    if args.json:
        print(json.dumps(reports, indent=2, sort_keys=True))
    if not is_current():
        print(
            "block-runtime.json is outdated: see templates/scripts/block_runtime.py",
            file=sys.stderr,
        )
        return 1
    if not app_catalog.is_current():
        print(
            "app catalog is outdated: see templates/scripts/app_catalog.py",
            file=sys.stderr,
        )
        return 1
    if blocked:
        print(f"blocking findings in: {', '.join(blocked)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
