"""Imports, the ``js.inner_html`` check, vetted libraries and fixes (M5, S3)."""

from __future__ import annotations

import hashlib
import io
import stat
import zipfile
from pathlib import Path

import pytest

from papaia_studio_core.checks import Bundle, run_checks
from papaia_studio_core.checks.findings import CheckCode, Severity
from papaia_studio_core.checks.fixes import FixError, apply_fixes, propose_fixes
from papaia_studio_core.checks.pipeline import CheckConfig
from papaia_studio_core.importing import (
    ImportLimits,
    ImportRefusedError,
    ManifestDefaults,
    prepare_import,
    read_archive,
    read_files,
)
from papaia_studio_core.manifest import load_manifest
from papaia_studio_core.messages import message_keys
from papaia_studio_core.vetted import (
    DirectoryVendorStore,
    VettedFile,
    VettedLibrary,
    check_vendor_files,
    find_library,
    load_vetted_libraries,
    parse_cdn_url,
)

REPO = Path(__file__).resolve().parents[3]
DEFAULTS = ManifestDefaults(slug="dash-board", name="Dashboard", team="sales")

# A small synthetic vetted library, so the tests do not depend on vendored files.
LIB_JS = b"export const chart = 1;\n"
LIB = VettedLibrary(
    name="chart.js",
    version="9.9.9",
    license="MIT",
    purpose="Charts",
    trusted_types_safe=True,
    files=(
        VettedFile(
            path="chart.umd.js",
            source="dist/chart.umd.js",
            sha384=hashlib.sha384(LIB_JS).hexdigest(),
        ),
    ),
)
LIBS = (LIB,)


class _Store:
    def read(self, library: VettedLibrary, file: VettedFile) -> bytes | None:
        return LIB_JS if library == LIB else None


def _zip(entries: dict[str, bytes], *, mode: int | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            info = zipfile.ZipInfo(name)
            info.compress_type = zipfile.ZIP_DEFLATED
            if mode is not None:
                info.external_attr = mode << 16
            archive.writestr(info, data)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# js.inner_html
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("code", "hit"),
    [
        ('el.innerHTML = "<b>x</b>";', True),
        ("el.innerHTML += row;", True),
        ("el.outerHTML = html;", True),
        ('el.insertAdjacentHTML("beforeend", html);', True),
        ("document.write(html);", True),
        ("document.writeln(html);", True),
        ("range.createContextualFragment(html);", True),
        ("frame.srcdoc = html;", True),
        ('if (el.innerHTML === "") {}', False),
        ("const html = el.innerHTML;", False),
        ('el.textContent = "x";', False),
    ],
)
def test_inner_html_check(code: str, hit: bool) -> None:
    report = run_checks(Bundle.from_mapping({"app.js": code}))
    found = [f for f in report.findings if f.code is CheckCode.JS_INNER_HTML]
    assert bool(found) is hit
    assert all(f.severity is Severity.WARN for f in found)


# ---------------------------------------------------------------------------
# Vetted libraries (S3)
# ---------------------------------------------------------------------------


def test_builtin_list_is_valid() -> None:
    libraries = load_vetted_libraries()
    names = {lib.name for lib in libraries}
    assert {"chart.js", "uplot", "preact", "htm", "@picocss/pico"} <= names
    assert all(lib.trusted_types_safe for lib in libraries)
    assert find_library("preact", None) is not None


def test_vendor_copies_in_repo_match_hashes() -> None:
    root = REPO / "templates" / "vendor-libs"
    if not root.is_dir():
        pytest.skip("templates/vendor-libs is not populated in this checkout")
    store = DirectoryVendorStore(root)
    for library in load_vetted_libraries():
        for item in library.files:
            assert store.read(library, item) is not None, f"{library.folder}/{item.path}"


def test_vetted_copy_is_exempt_and_modified_copy_blocks() -> None:
    path = "vendor/chart.js@9.9.9/chart.umd.js"
    config = CheckConfig(vetted_libraries=LIBS)
    clean = run_checks(Bundle.from_mapping({path: LIB_JS + b""}), config)
    codes = {f.code for f in clean.findings}
    assert CheckCode.DEPENDENCY_VETTED_LIBRARY in codes
    assert CheckCode.DEPENDENCY_NO_LOCKFILE not in codes
    tampered = run_checks(Bundle.from_mapping({path: b'fetch("https://x.example");'}), config)
    blocks = {f.code for f in tampered.findings if f.severity is Severity.BLOCK}
    assert CheckCode.DEPENDENCY_VETTED_HASH_MISMATCH in blocks
    assert CheckCode.JS_NETWORK_API in blocks  # tampered files are scanned too


def test_extra_files_and_licences_in_vetted_folder() -> None:
    files = {
        "vendor/chart.js@9.9.9/LICENSE.md": b"MIT",
        "vendor/chart.js@9.9.9/extra.js": b"1",
        "vendor/other@1.0.0/x.js": b"1",
    }
    findings, exempt = check_vendor_files(files, LIBS)
    assert [(f.code, f.file) for f in findings] == [
        (CheckCode.DEPENDENCY_VETTED_HASH_MISMATCH, "vendor/chart.js@9.9.9/extra.js")
    ]
    assert not exempt


def test_vetted_files_listed_in_sbom() -> None:
    report = run_checks(
        Bundle.from_mapping({"vendor/chart.js@9.9.9/chart.umd.js": LIB_JS}),
        CheckConfig(vetted_libraries=LIBS),
    )
    assert report.sbom is not None
    names = [c["name"] for c in report.sbom["components"]]
    assert "chart.js" in names


@pytest.mark.parametrize(
    ("url", "name", "version", "suffix"),
    [
        ("https://cdn.jsdelivr.net/npm/chart.js", "chart.js", None, ".js"),
        (
            "https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js",
            "chart.js",
            "4.4.1",
            ".js",
        ),
        ("https://unpkg.com/@picocss/pico@2/css/pico.min.css", "@picocss/pico", "2", ".css"),
        (
            "https://cdnjs.cloudflare.com/ajax/libs/Chart.js/3.9.1/chart.umd.js",
            "chart.js",
            "3.9.1",
            ".js",
        ),
        ("//unpkg.com/uplot", "uplot", None, ".js"),
    ],
)
def test_cdn_urls(url: str, name: str, version: str | None, suffix: str) -> None:
    reference = parse_cdn_url(url)
    assert reference is not None
    assert (reference.name, reference.version, reference.suffix) == (name, version, suffix)


@pytest.mark.parametrize(
    "url",
    ["https://example.com/chart.js", "https://cdn.jsdelivr.net/gh/x/y", "https://unpkg.com/lodash"],
)
def test_unknown_cdn_urls(url: str) -> None:
    assert parse_cdn_url(url) is None


def test_directory_store_verifies_hash(tmp_path: Path) -> None:
    folder = tmp_path / LIB.folder
    folder.mkdir()
    (folder / "chart.umd.js").write_bytes(LIB_JS)
    store = DirectoryVendorStore(tmp_path)
    assert store.read(LIB, LIB.files[0]) == LIB_JS
    (folder / "chart.umd.js").write_bytes(b"changed")
    assert store.read(LIB, LIB.files[0]) is None
    assert DirectoryVendorStore(tmp_path / "missing").read(LIB, LIB.files[0]) is None


# ---------------------------------------------------------------------------
# Fixes
# ---------------------------------------------------------------------------

GENERATED = """<!doctype html>
<html><head>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4/dist/chart.umd.min.js" integrity="x"></script>
</head><body>
<div id="out"></div>
<button onclick="go()">Go</button>
<script>
const el = document.getElementById("out");
el.innerHTML = "Loading";
fetch("/api/data");
</script>
<script type="application/json">{"a": 1}</script>
</body></html>
"""


def test_fixes_for_a_generated_app() -> None:
    bundle = Bundle.from_mapping({"index.html": GENERATED})
    report = run_checks(bundle)
    hints = propose_fixes(
        bundle, report, vendor_store=_Store(), manifest_defaults=DEFAULTS, libraries=LIBS
    )
    kinds: dict[CheckCode, str] = {}
    for hint in hints:  # a code may have several hints; keep "auto" if any is
        kinds[hint.code] = "auto" if "auto" in {kinds.get(hint.code), hint.kind} else hint.kind
    assert kinds[CheckCode.HTML_INLINE_SCRIPT] == "auto"
    assert kinds[CheckCode.URL_EXTERNAL] == "auto"
    assert kinds[CheckCode.MANIFEST_MISSING] == "auto"
    assert kinds[CheckCode.JS_INNER_HTML] == "auto"
    assert kinds[CheckCode.JS_NETWORK_API] == "guided"
    assert kinds[CheckCode.HTML_INLINE_HANDLER] == "guided"
    keys = message_keys()
    for hint in hints:
        assert hint.title_key in keys and hint.explain_key in keys
        data = hint.to_dict()
        assert data["id"] == hint.id
        if hint.kind == "auto":
            assert hint.patch is not None

    fixed = apply_fixes(
        bundle, hints, vendor_store=_Store(), manifest_defaults=DEFAULTS, libraries=LIBS
    )
    html = fixed.text("index.html") or ""
    assert '<script src="vendor/chart.js@9.9.9/chart.umd.js"></script>' in html
    assert '<script type="module" src="inline-1.js"></script>' in html
    assert '<script type="application/json">' in html  # data blocks stay
    assert fixed.text("inline-1.js") == (
        'const el = document.getElementById("out");\n'
        'el.textContent = "Loading";\n'
        'fetch("/api/data");\n'
    )
    load_manifest(fixed.text("papaia-studio.yaml") or "")
    after = {f.code for f in run_checks(fixed, CheckConfig(vetted_libraries=LIBS)).findings}
    assert CheckCode.URL_EXTERNAL not in after
    # Only the JSON data block remains; it is not code and is never moved.
    assert [
        f.line for f in run_checks(fixed).findings if f.code is CheckCode.HTML_INLINE_SCRIPT
    ] in ([], [8])
    assert CheckCode.JS_INNER_HTML not in after
    assert CheckCode.JS_NETWORK_API in after  # guided fixes are never applied


def test_fixes_are_deterministic_and_ids_are_checked() -> None:
    bundle = Bundle.from_mapping({"index.html": GENERATED})
    report = run_checks(bundle)
    first = propose_fixes(bundle, report)
    assert first == propose_fixes(bundle, report)
    ids = [h.id for h in first if h.kind == "auto"]
    assert apply_fixes(bundle, ids).digest == apply_fixes(bundle, ids).digest
    with pytest.raises(FixError):
        apply_fixes(bundle, ["url.external:index.html:999"])


def test_without_vendor_store_cdn_fix_is_guided() -> None:
    bundle = Bundle.from_mapping({"index.html": GENERATED})
    hints = propose_fixes(bundle, run_checks(bundle), libraries=LIBS)
    by_code = {h.code: h for h in hints}
    assert by_code[CheckCode.URL_EXTERNAL].kind == "guided"
    assert by_code[CheckCode.MANIFEST_MISSING].kind == "guided"


def test_inner_html_with_markup_stays_guided() -> None:
    bundle = Bundle.from_mapping({"app.js": 'el.innerHTML = "<b>" + name + "</b>";\n'})
    (hint,) = [
        h for h in propose_fixes(bundle, run_checks(bundle)) if h.code is CheckCode.JS_INNER_HTML
    ]
    assert hint.kind == "guided" and hint.snippet


def test_inline_script_name_avoids_existing_file() -> None:
    bundle = Bundle.from_mapping(
        {"index.html": "<script>let a = 1;</script>", "inline-1.js": "// mine\n"}
    )
    fixed = apply_fixes(bundle, propose_fixes(bundle, run_checks(bundle)))
    assert fixed.text("inline-1.js") == "// mine\n"
    assert fixed.text("inline-2.js") == "let a = 1;\n"


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------


def test_archive_with_single_folder_and_dropped_directories() -> None:
    data = _zip(
        {
            "my-app/index.html": b"<p>x</p>",
            "my-app/app.js": b"1",
            "my-app/node_modules/x/index.js": b"1",
            "__MACOSX/my-app/._index.html": b"",
        }
    )
    upload = read_archive(data)
    assert upload.dropped == ("__MACOSX", "node_modules")
    prepared = prepare_import(upload, DEFAULTS)
    assert set(prepared.files) == {"index.html", "app.js", "papaia-studio.yaml"}
    assert prepared.manifest_generated
    codes = [f.code for f in prepared.findings]
    assert codes.count(CheckCode.IMPORT_DROPPED) == 2
    assert CheckCode.IMPORT_MANIFEST_GENERATED in codes
    manifest = load_manifest(prepared.files["papaia-studio.yaml"].decode())
    assert manifest.spec.visibility.reach.value == "private"
    assert not manifest.spec.permissions


def test_single_html_becomes_index() -> None:
    prepared = prepare_import(read_files([("dashboard.html", b"<p>x</p>")]), DEFAULTS)
    assert set(prepared.files) == {"index.html", "papaia-studio.yaml"}
    assert CheckCode.IMPORT_SINGLE_HTML in {f.code for f in prepared.findings}


def test_existing_manifest_is_kept() -> None:
    upload = read_files([("index.html", b"x"), ("papaia-studio.yaml", b"mine")])
    prepared = prepare_import(upload, DEFAULTS)
    assert prepared.files["papaia-studio.yaml"] == b"mine"
    assert not prepared.manifest_generated


@pytest.mark.parametrize(
    "name",
    [
        "/etc/passwd",
        "../x.html",
        "a/../../x",
        "C:/x.html",
        "a\\b.html",
        # RT-14: names that other file systems or tools read differently.
        "index.html.",
        "index.html ",
        "docs./a.html",
        "con.html",
        "AUX",
        "lib/Lpt1.js",
        "a\x01b.html",
        "a\u202egnp.html",
        "x\ty.html",
    ],
)
def test_unsafe_names_are_refused(name: str) -> None:
    with pytest.raises(ImportRefusedError) as info:
        read_archive(_zip({name: b"x"}))
    assert info.value.code == "import_path_invalid"


def test_symlinks_are_refused() -> None:
    with pytest.raises(ImportRefusedError) as info:
        read_archive(_zip({"link": b"/etc/passwd"}, mode=stat.S_IFLNK | 0o777))
    assert info.value.code == "import_path_invalid"


def test_case_duplicates_are_refused() -> None:
    with pytest.raises(ImportRefusedError) as info:
        read_files([("Index.html", b"1"), ("index.html", b"2")])
    assert info.value.code == "import_duplicate_path"


def test_nfc_normalisation_detects_duplicates() -> None:
    with pytest.raises(ImportRefusedError):
        read_files([("caf\u00e9.js", b"1"), ("cafe\u0301.js", b"2")])


def test_limits() -> None:
    limits = ImportLimits(max_compressed_bytes=10_000, max_uncompressed_bytes=1_000, max_entries=2)
    with pytest.raises(ImportRefusedError) as info:
        read_files([("a", b"1"), ("b", b"1"), ("c", b"1")], limits)
    assert info.value.code == "import_too_many_files"
    with pytest.raises(ImportRefusedError) as info:
        read_files([("a", b"x" * 2_000)], limits)
    assert info.value.code == "import_too_large"
    with pytest.raises(ImportRefusedError) as info:
        read_archive(b"x" * 20_000, limits)
    assert info.value.code == "import_too_large"


def test_zip_bomb_is_refused() -> None:
    bomb = _zip({"bomb.txt": b"\0" * (5 * 1024 * 1024)})
    with pytest.raises(ImportRefusedError) as info:
        read_archive(bomb)
    assert info.value.code == "import_compression_ratio"


def test_not_a_zip() -> None:
    with pytest.raises(ImportRefusedError):
        read_archive(b"not a zip")


def test_manifest_defaults_validation() -> None:
    with pytest.raises(ValueError):
        ManifestDefaults(slug="Bad Slug", name="x", team="t")
    with pytest.raises(ValueError):
        ManifestDefaults(slug="ok-slug", name="", team="t")


@pytest.mark.parametrize("name", [".GIT/config", "Node_Modules/x/index.js", "__macosx/._a"])
def test_dropped_directories_ignore_case(name: str) -> None:
    """RT-14: dropped directories are matched case-insensitively."""
    upload = read_files([("index.html", b"x"), (name, b"secret")])
    assert name not in upload.files
    assert set(upload.files) == {"index.html"}


def test_ordinary_dotted_names_are_kept() -> None:
    upload = read_files([("index.html", b"x"), (".well-known/a.txt", b"y"), ("console.js", b"z")])
    assert set(upload.files) == {"index.html", ".well-known/a.txt", "console.js"}
