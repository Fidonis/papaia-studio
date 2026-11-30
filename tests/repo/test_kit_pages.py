"""The console serves the locked kit: stamp, stylesheet, assets, specimen (PLT-83, PLT-24-A2, S-24).

Every page of the console carries ``<meta name="papaia-kit" content="<version>">``
and loads ``/_kit/<version>/css/papaia-kit.css`` before its own styles; the kit's
stylesheet, fonts, symbols and scripts are served under ``/_kit/<version>/`` from
the vendored wheel, and ``/_kit/specimen`` is the kit's reference document of the
vendored release. The console keeps its own variables until the page rebuild
(STUDIO-034), but never sets a ``--pk-*`` variable of the kit.
"""

from __future__ import annotations

import re
import tomllib
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import kit_specimen
import pytest
import yaml
from papaia_kit.ui.pages import load_part

REPO = Path(__file__).resolve().parents[2]
CONSOLE = REPO / "apps" / "console"
VERSION = tomllib.loads((REPO / "kit.lock").read_text(encoding="utf-8"))["version"]
STYLESHEET = f"/_kit/{VERSION}/css/papaia-kit.css"

# The documents of the console: the entry document of every client route and
# the static page the service worker shows without a connection.
DOCUMENTS = ("index.html", "public/offline.html")


class _Head(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.meta: dict[str, str] = {}
        self.stylesheets: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {k: v or "" for k, v in attrs}
        if tag == "meta" and "name" in values:
            self.meta[values["name"]] = values.get("content", "")
        if tag == "link" and values.get("rel") == "stylesheet":
            self.stylesheets.append(values.get("href", ""))


def _head(path: Path) -> _Head:
    parser = _Head()
    parser.feed(path.read_text(encoding="utf-8"))
    return parser


@pytest.mark.parametrize("document", DOCUMENTS)
def test_every_document_carries_the_kit_stamp_and_stylesheet(document: str) -> None:
    head = _head(CONSOLE / document)
    assert head.meta.get("papaia-kit") == VERSION
    assert head.stylesheets, "no stylesheet"
    assert head.stylesheets[0] == STYLESHEET, "the kit stylesheet comes before the own styles"


def test_the_specimen_page_is_the_reference_document_of_the_vendored_kit() -> None:
    committed = (CONSOLE / "public" / "_kit" / "specimen.html").read_text(encoding="utf-8")
    assert committed == kit_specimen.render()
    head = _head(CONSOLE / "public" / "_kit" / "specimen.html")
    assert head.meta.get("papaia-kit") == VERSION
    assert STYLESHEET in head.stylesheets


def test_the_specimen_check_reports_a_stale_page(tmp_path: Path) -> None:
    stale = tmp_path / "specimen.html"
    stale.write_text("<!doctype html>\n", encoding="utf-8")
    assert kit_specimen.main(["--check", "--out", str(stale)]) == 1
    assert kit_specimen.main(["--write", "--out", str(stale)]) == 0
    assert kit_specimen.main(["--check", "--out", str(stale)]) == 0


def test_the_gateway_serves_the_kit_assets_and_the_specimen() -> None:
    """ADR-0084: `/_kit/` is the gateway's (vendored wheel); nginx passes it on."""
    conf = (CONSOLE / "nginx" / "console.conf.template").read_text(encoding="utf-8")
    assert not re.search(r"location (= )?/_kit/", conf)
    assert re.search(r"location / \{[^}]*proxy_pass \$papaia_studio_gateway;", conf)
    dockerfile = (CONSOLE / "Dockerfile").read_text(encoding="utf-8")
    copies = [line for line in dockerfile.splitlines() if line.startswith("COPY ")]
    assert not [line for line in copies if "/_kit" in line]
    routes = (
        REPO / "services" / "gateway" / "src" / "papaia_studio_gateway" / "routes_console.py"
    ).read_text(encoding="utf-8")
    assert '@app.get("/_kit/{version}/{folder}/{name}"' in routes
    assert '@app.get("/_kit/specimen"' in routes


def test_the_console_image_copies_the_kit_package_before_npm_ci() -> None:
    # The console depends on the kit's npm package as a vendored tarball
    # (file: dependency in package-lock.json); `npm ci` in a clean build
    # stage fails with ENOENT unless the tarball is in the context already.
    lock = (REPO / "package-lock.json").read_text(encoding="utf-8")
    tarball = re.search(r'"resolved": "file:(vendor/papaia-kit/js/[^"]+\.tgz)"', lock)
    assert tarball, "package-lock.json resolves the kit from the vendored tarball"
    assert (REPO / tarball.group(1)).is_file()
    lines = (CONSOLE / "Dockerfile").read_text(encoding="utf-8").splitlines()
    # The install may sit in a retry loop (`RUN for attempt ...; npm ci ...`).
    npm_ci = next(
        i
        for i, line in enumerate(lines)
        if not line.lstrip().startswith("#") and re.search(r"\bnpm ci\b", line)
    )
    copies = [
        i
        for i, line in enumerate(lines)
        if line.startswith("COPY ")
        and not line.startswith("COPY --from=")
        and any(
            tarball.group(1) == src or tarball.group(1).startswith(src.rstrip("/") + "/")
            for src in line.split()[1:-1]
        )
    ]
    assert copies, "the Dockerfile copies the vendored kit tarball"
    assert min(copies) < npm_ci, "the kit tarball is copied before `npm ci`"


def test_the_console_smoke_server_serves_the_specimen() -> None:
    server = (REPO / "tests" / "e2e" / "console" / "server.ts").read_text(encoding="utf-8")
    assert '"/_kit/specimen": "/_kit/specimen.html"' in server


def test_the_kit_assets_are_built_from_the_vendored_wheel() -> None:
    package = (CONSOLE / "package.json").read_text(encoding="utf-8")
    assert "node scripts/kit-assets.mjs" in package
    ignore = (REPO / ".gitignore").read_text(encoding="utf-8")
    assert "apps/console/public/_kit/*/" in ignore.splitlines()


def test_the_console_never_sets_a_kit_variable() -> None:
    # PLT-24-A2: the kit's variables keep their values; the console's own
    # variables stay until the page rebuild (STUDIO-034).
    sheets = sorted((CONSOLE / "src").rglob("*.css"))
    assert sheets
    for sheet in sheets:
        text = sheet.read_text(encoding="utf-8")
        assert not re.search(r"--pk-[a-z0-9-]+\s*:", text), sheet.relative_to(REPO).as_posix()


def test_the_page_list_has_the_form_of_the_kit() -> None:
    # Every part rule of the kit holds: schema, sign-off, /help, /_kit/specimen,
    # the state "Kein Zugang" and guided paths over pages of the part.
    data = (REPO / "ui" / "pages.yaml").read_bytes()
    part = load_part(data)
    assert part["module"] == "studio"


#: S-25 (Anteil Studio): path -> named target, title key, primary action and
#: kinds. The primary action is the key of the action the page shows today;
#: ``/apps/{app_id}/data`` is missing until the page of an app's data exists.
S25: dict[str, tuple[str | None, str, str | None, tuple[str, ...]]] = {
    "/": (None, "home.title", "nav.new_app", ("liste",)),
    "/search": (None, "search.title", None, ("liste",)),
    "/catalog": (None, "catalog.title", None, ("liste",)),
    "/apps": (None, "my_apps.title", "nav.new_app", ("tabelle", "zustand")),
    "/apps/{app_id}": ("app", "manage.loading_title", "browse.open", ("liste", "zerstörend")),
    "/apps/{app_id}/versions": (None, "versions.title", "versions.compare_short", ("tabelle",)),
    "/run/{app_id}": ("app_run", "runner.loading_title", None, ("zustand",)),
    "/build/new": (None, "simple.start.title", "new_app.no_template", ("liste",)),
    "/build/{draft_id}": (
        "draft",
        "studio.loading_title",
        "sharing.share",
        ("bau-editor", "formular"),
    ),
    "/handover/{handover_id}": ("handover", "handover.title", None, ("zustand",)),
    "/tasks": ("tasks", "inbox.title", None, ("tabelle",)),
    "/tasks/{task_id}": ("task", "runner.task.unavailable", None, ("formular",)),
    "/reviews": (None, "reviews.title", None, ("tabelle",)),
    "/reviews/{review_id}": (None, "desk.risk_title", "review.approve", ("formular",)),
    "/admin/emergency-stop": ("admin", "admin_area.kill.title", None, ("zerstörend",)),
    "/admin/integrations": (None, "admin_area.sources.title", None, ("tabelle",)),
    "/admin/tool-changes": (
        None,
        "admin_area.tool_changes.title",
        "admin_area.tool_changes.approve",
        ("tabelle",),
    ),
    "/admin/data-paths": (None, "admin_area.flows.title", None, ("tabelle",)),
    "/admin/policies": (None, "admin_area.policies.title", "common.save", ("formular",)),
    "/admin/setup": (None, "admin_area.setup.title", None, ("formular",)),
    "/help": (None, "help.title", None, ("liste",)),
    "/_kit/specimen": (None, "specimen.title", None, ("zustand",)),
}


def _rows() -> dict[str, dict[str, Any]]:
    part = yaml.safe_load((REPO / "ui" / "pages.yaml").read_text(encoding="utf-8"))
    return {row["path"]: row for row in part["pages"] if "path" in row}


@pytest.mark.parametrize("path", sorted(S25))
def test_every_row_of_s25_is_in_the_page_list(path: str) -> None:
    target, title, action, kinds = S25[path]
    row = _rows().get(path)
    assert row is not None, path
    assert row.get("target") == target
    assert row["title_key"] == title
    assert row.get("primary_action_key") == action
    assert tuple(row["kinds"]) == kinds


def test_the_old_paths_are_gone_from_the_page_list() -> None:
    old: tuple[str, ...] = ("/my-apps", "/builder", "/inbox", "/admin/catalog")
    old += ("/admin/kill-switches", "/admin/halt", "/admin/connections", "/admin/connect")
    old += ("/admin/data-flows",)
    for path in _rows():
        assert not any(path == o or path.startswith(o + "/") for o in old), path


def test_the_state_no_access_is_listed() -> None:
    part = (REPO / "ui" / "pages.yaml").read_text(encoding="utf-8")
    assert "state: no_access" in part
