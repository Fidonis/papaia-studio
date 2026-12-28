"""Templates, bundling rules and configuration-as-code documents."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

import pytest

from papaia_studio_cli import templates
from papaia_studio_cli.bundling import collect_bundle, load_ignore_patterns
from papaia_studio_cli.configdocs import (
    ConfigError,
    ConfigKind,
    catalog_from_documents,
    document_name,
    dump_documents,
    load_documents,
    load_path,
)
from papaia_studio_core.catalog import AuthMode, LlmLocation
from papaia_studio_core.checks import CheckCode, SizeLimits
from papaia_studio_core.classes import DataClass
from papaia_studio_core.manifest import Access, load_manifest


@pytest.fixture
def template_root(tmp_path: Path, make_app: Callable[..., Path]) -> Path:
    root = tmp_path / "templates"
    make_app(root / "purchase", {"fixtures/gateway.json": "{}", ".DS_Store": "x"})
    make_app(root / "broken", {"papaia-studio.yaml": "kind: nope\n"})
    (root / "Not-A-Name").mkdir()
    (root / "README.md").write_text("docs", encoding="utf-8")
    return root


def test_list_and_load_templates(template_root: Path) -> None:
    found = templates.list_templates(template_root)
    assert [t.name for t in found] == ["purchase"]
    assert found[0].description == "Collect purchase requests"
    files = templates.load_template("purchase", template_root)
    assert "fixtures/gateway.json" in files
    assert ".DS_Store" not in files


def test_unknown_and_invalid_template_names(template_root: Path) -> None:
    with pytest.raises(templates.TemplateError, match="Available templates: purchase"):
        templates.load_template("nope", template_root)
    with pytest.raises(templates.TemplateError, match="lowercase"):
        templates.load_template("../etc", template_root)


def test_template_with_symlink_is_refused(template_root: Path, tmp_path: Path) -> None:
    secret = tmp_path / "secret.txt"
    secret.write_text("s", encoding="utf-8")
    os.symlink(secret, template_root / "purchase" / "link.txt")
    with pytest.raises(templates.TemplateError, match="not allowed"):
        templates.load_template("purchase", template_root)


def test_symlinked_template_directory_is_ignored(template_root: Path) -> None:
    os.symlink(template_root / "purchase", template_root / "alias")
    assert [t.name for t in templates.list_templates(template_root)] == ["purchase"]


def test_find_templates_dir(monkeypatch: pytest.MonkeyPatch, template_root: Path) -> None:
    monkeypatch.setenv("PAPAIA_STUDIO_TEMPLATES_DIR", str(template_root))
    assert templates.find_templates_dir() == template_root
    assert [t.name for t in templates.list_templates()] == ["purchase"]
    monkeypatch.setenv("PAPAIA_STUDIO_TEMPLATES_DIR", str(template_root / "missing"))
    assert templates.find_templates_dir() is None
    assert templates.list_templates() == []
    monkeypatch.delenv("PAPAIA_STUDIO_TEMPLATES_DIR")
    found = templates.find_templates_dir()
    assert found is None or found.is_dir()


def test_personalize_manifest_keeps_comments(manifest_text: str) -> None:
    files = {"papaia-studio.yaml": manifest_text.encode()}
    result = templates.personalize_manifest(files, "my-app", 'My "quoted" app')
    text = result["papaia-studio.yaml"].decode()
    assert "slug: my-app  # the app address" in text
    manifest = load_manifest(text)
    assert manifest.metadata.slug == "my-app"
    assert manifest.metadata.name == 'My "quoted" app'


@pytest.mark.parametrize(
    ("slug", "name", "files", "text"),
    [
        ("A", None, None, "3 to 40"),
        ("good-slug", "two\nlines", None, "single"),
        ("good-slug", None, {}, "no manifest"),
        (
            "good-slug",
            None,
            {"papaia-studio.yaml": b"apiVersion: papaia-studio/v1\n"},
            "no metadata.slug",
        ),
    ],
)
def test_personalize_errors(
    manifest_text: str, slug: str, name: str | None, files: dict[str, bytes] | None, text: str
) -> None:
    source = files if files is not None else {"papaia-studio.yaml": manifest_text.encode()}
    with pytest.raises(templates.TemplateError, match=text):
        templates.personalize_manifest(source, slug, name)


def test_personalize_rejects_invalid_result(manifest_text: str) -> None:
    broken = manifest_text.replace("runtime: static", "runtime: native")
    with pytest.raises(templates.TemplateError, match="not valid"):
        templates.personalize_manifest({"papaia-studio.yaml": broken.encode()}, "good-slug", None)


def test_repository_templates_are_valid_when_present() -> None:
    root = templates.find_templates_dir()
    if root is None:
        pytest.skip("no template directory in this checkout")
    for template in templates.list_templates(root):
        files = templates.load_template(template.name, root)
        result = templates.personalize_manifest(files, "my-copy", "My copy")
        assert load_manifest(result["papaia-studio.yaml"].decode()).metadata.slug == "my-copy"


# -- bundling --------------------------------------------------
def test_collect_bundle_excludes_working_files(app_dir: Path, tmp_path: Path) -> None:
    for rel in (".git/config", ".env", "node_modules/x/index.js", "notes/draft.md", "a.log"):
        path = app_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x", encoding="utf-8")
    (app_dir / ".papaia-studioignore").write_text("# comment\nnotes/\n*.log\n", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    os.symlink(outside, app_dir / "link.txt")
    os.symlink(tmp_path, app_dir / "linkdir")
    bundle = collect_bundle(app_dir)
    assert sorted(bundle.files) == ["app.js", "index.html", "papaia-studio.yaml"]
    codes = {(f.code, f.file) for f in bundle.load_findings}
    assert (CheckCode.BUNDLE_SYMLINK, "link.txt") in codes
    assert (CheckCode.BUNDLE_SYMLINK, "linkdir") in codes


def test_collect_bundle_limits(app_dir: Path) -> None:
    (app_dir / "big.bin").write_bytes(b"x" * 200)
    bundle = collect_bundle(app_dir, SizeLimits(max_file_bytes=150, max_total_bytes=10**6))
    assert (CheckCode.SIZE_FILE_TOO_LARGE, "big.bin") in {
        (f.code, f.file) for f in bundle.load_findings
    }
    tiny = collect_bundle(app_dir, SizeLimits(max_files=1))
    assert CheckCode.SIZE_BUNDLE_TOO_LARGE in {f.code for f in tiny.load_findings}
    with pytest.raises(NotADirectoryError):
        collect_bundle(app_dir / "app.js")


def test_ignore_file_edge_cases(tmp_path: Path) -> None:
    assert load_ignore_patterns(tmp_path) == ()
    (tmp_path / ".papaia-studioignore").write_bytes(b"\xff\xfe")
    assert load_ignore_patterns(tmp_path) == ()


# -- configuration documents --------------------------------------------------
CONNECTOR = """\
apiVersion: papaia-studio/v1
kind: Connector
metadata: { name: paperless }
spec:
  url: https://paperless-mcp.internal/mcp
  auth_mode: gateway_sts
  tools:
    - { name: search_documents, access: read, class: internal, groups: [staff] }
    - { name: get_document, class: confidential }
"""

VIEW = """\
---
apiVersion: papaia-studio/v1
kind: View
metadata: { name: open-orders }
spec: { connector: erp, class: internal, min_group_size: 5, required_groups: { groups: [buy] } }
---
apiVersion: papaia-studio/v1
kind: LlmBackend
metadata: { name: local-default }
spec: { location: local, max_class: professional_secret, models: { default: m1, fast: m2 } }
"""


def _docs(text: str) -> list[dict[str, object]]:
    return [dict(d.body) for d in load_documents(text, "test.yaml")]


def test_catalog_from_documents() -> None:
    docs = _docs(CONNECTOR) + _docs(VIEW)
    legacy_spec = {
        "auth_mode": "weird",
        "tools": [{"name": "t", "access": "bogus", "class": "nope"}, 1, {"access": "read"}],
    }
    docs.append({"kind": "Connector", "metadata": {"name": "legacy"}, "spec": legacy_spec})
    docs.append({"kind": "LlmBackend", "metadata": {"name": "x"}, "spec": {"location": "mars"}})
    docs.append({"kind": "View", "metadata": "broken", "spec": {}})
    catalog = catalog_from_documents(docs)
    paperless = catalog.connectors["paperless"]
    assert paperless.tools["search_documents"].data_class is DataClass.INTERNAL
    assert paperless.tools["search_documents"].required_groups == frozenset({"staff"})
    assert paperless.tools["get_document"].max_access is Access.READ
    legacy = catalog.connectors["legacy"]
    assert legacy.auth_mode is AuthMode.LEGACY_PASSTHROUGH
    assert legacy.tools["t"].data_class is DataClass.PROFESSIONAL_SECRET
    assert legacy.tools["t"].max_access is Access.DELETE
    view = catalog.views["open-orders"]
    assert view.aggregating
    assert view.k_min == 5
    assert view.required_groups == frozenset({"buy"})
    assert set(catalog.llm_models) == {"default", "fast"}
    assert catalog.llm_models["fast"].location is LlmLocation.LOCAL


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("[1, 2]", "must be a mapping"),
        ("apiVersion: v0\nkind: View\n", "apiVersion"),
        ("apiVersion: papaia-studio/v1\nkind: Secret\n", "kind must be one of"),
        ("apiVersion: papaia-studio/v1\nkind: View\nmetadata: {name: '../x'}\n", "metadata.name"),
        ("apiVersion: papaia-studio/v1\nkind: View\nmetadata: {name: v}\nspec: []\n", "spec must"),
        ("a: &x 1\nb: *x\n", "aliases"),
        ("a: 1\na: 2\n", "duplicate key"),
        ("a: [\n", "YAML error"),
    ],
)
def test_invalid_documents(text: str, problem: str) -> None:
    with pytest.raises(ConfigError, match=problem):
        load_documents(text, "f.yaml")


def _doc(kind: str, spec: str, *, name: str = "x") -> str:
    return f"apiVersion: papaia-studio/v1\nkind: {kind}\nmetadata: {{name: {name}}}\nspec: {spec}\n"


@pytest.mark.parametrize(
    ("kind", "spec", "problem"),
    [
        ("Connector", "{auth_mode: magic}", "auth mode"),
        ("Connector", "{tools: {}}", "must be a list"),
        ("Connector", "{tools: [{access: read}]}", "needs a name"),
        ("Connector", "{tools: [{name: t, access: admin, class: internal}]}", "access"),
        ("Connector", "{tools: [{name: t, class: secretish}]}", "data classes"),
        (
            "Connector",
            "{auth_mode: legacy_passthrough, tools: [{name: t, class: personal}]}",
            "legacy_passthrough",
        ),
        (
            "Connector",
            "{url: 'https://flow.example/mcp/admin', auth_mode: legacy_passthrough, tools: []}",
            "workflow module",
        ),
        ("View", "{class: internal, min_group_size: 0}", "k_min"),
        ("View", "{class: internal, min_group_size: true}", "k_min"),
        ("LlmBackend", "{location: moon, max_class: internal, models: {a: b}}", "location"),
        ("LlmBackend", "{location: eu, max_class: internal, models: {}}", "models"),
        ("BuilderClient", "{name: Desk, class_ceiling: personal}", "at most internal"),
        ("BuilderClient", "{class_ceiling: internal}", "spec.name must name the program"),
        ("BuilderClient", "{name: Desk, max_class: internal}", "unknown fields in spec: max_class"),
        ("BuilderClient", "{name: Desk, enabled: 'no'}", "spec.enabled must be true or false"),
        (
            "LlmBackend",
            "{location: eu, max_class: internal, models: {a: b}, images: 'yes'}",
            "spec.images must be true or false",
        ),
        (
            "LlmModel",
            "{backends: [{location: eu, max_class: internal, images: 1}]}",
            ".images must be true or false",
        ),
        ("LlmModel", "{backends: []}", "at least one backend"),
        ("LlmModel", "{backends: [1]}", "must be a mapping"),
        ("LlmModel", "{backends: [{location: moon, max_class: internal}]}", "location"),
        ("LlmModel", "{backends: [{location: eu, max_class: nope}]}", "data classes"),
        ("DataSource", "{kind: mysql}", "postgres, mssql, rest, file or powerbi"),
        ("DataSource", "{kind: rest, identity: root}", "spec.identity must be"),
        ("DataSource", "{kind: rest, identity: user_context}", "only available for postgres"),
        ("DataSource", "{kind: mssql, identity: user_token}", "token_exchange block"),
        ("DataSource", "{kind: postgres, dialect: odata}", "dialect"),
        ("Connector", "{collections: [a]}", "collections"),
        ("Connector", "{knowledge_source: 'Bad Id'}", "knowledge_source"),
        ("Connector", "{context_assertion: maybe}", "context_assertion"),
        ("Preset", "{description: x}", "invalid preset"),
    ],
)
def test_kind_specific_validation(kind: str, spec: str, problem: str) -> None:
    with pytest.raises(ConfigError, match=problem):
        load_documents(_doc(kind, spec), "f.yaml")


def test_valid_preset_and_builder_client() -> None:
    import yaml  # noqa: PLC0415

    from papaia_studio_core.presets import load_preset  # noqa: PLC0415 - test-local import

    preset = load_preset("strict").model_dump(mode="json", exclude={"name"})
    text = yaml.safe_dump(
        {
            "apiVersion": "papaia-studio/v1",
            "kind": "Preset",
            "metadata": {"name": "ours"},
            "spec": preset,
        }
    )
    docs = load_documents(text + "---\n" + _doc("BuilderClient", "{name: Desk}"), "f.yaml")
    assert [d.kind for d in docs] == [ConfigKind.PRESET, ConfigKind.BUILDER_CLIENT]


@pytest.mark.parametrize(
    ("name", "problem"), [("papaia-work", "belongs to a program"), ("Desk", "in lower case")]
)
def test_a_builder_client_is_named_by_its_client_id(name: str, problem: str) -> None:
    text = (
        "apiVersion: papaia-studio/v1\nkind: BuilderClient\n"
        f"metadata: {{name: {name}}}\nspec: {{name: Desk}}\n"
    )
    with pytest.raises(ConfigError, match=problem):
        load_documents(text, "f.yaml")


def test_load_path_orders_and_rejects_duplicates(tmp_path: Path) -> None:
    (tmp_path / "b.yaml").write_text(VIEW, encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "a.yml").write_text(CONNECTOR, encoding="utf-8")
    (tmp_path / "ignored.txt").write_text("x", encoding="utf-8")
    docs = load_path(tmp_path)
    assert [d.kind for d in docs] == [
        ConfigKind.CONNECTOR,
        ConfigKind.VIEW,
        ConfigKind.LLM_BACKEND,
    ]
    assert load_path(tmp_path / "b.yaml")[0].name == "open-orders"
    (tmp_path / "c.yaml").write_text(VIEW, encoding="utf-8")
    with pytest.raises(ConfigError, match="duplicate View"):
        load_path(tmp_path)
    with pytest.raises(ConfigError, match="no such file"):
        load_path(tmp_path / "missing")


def test_load_path_refuses_symlinks_and_large_files(tmp_path: Path) -> None:
    target = tmp_path / "real.yaml"
    target.write_text(VIEW, encoding="utf-8")
    folder = tmp_path / "cfg"
    folder.mkdir()
    os.symlink(target, folder / "link.yaml")
    with pytest.raises(ConfigError, match="symbolic links"):
        load_path(folder)
    big = tmp_path / "big"
    big.mkdir()
    (big / "x.yaml").write_text("#" * (1024 * 1024 + 1), encoding="utf-8")
    with pytest.raises(ConfigError, match="1 MiB"):
        load_path(big)
    with pytest.raises(ConfigError, match="1 MiB"):
        load_documents("#" * (1024 * 1024 + 1), "x")


def test_dump_and_names() -> None:
    text = dump_documents([{"kind": "View", "metadata": {"name": "ä"}}])
    assert text.startswith("---")
    assert "ä" in text
    assert document_name({"metadata": {"name": "ok-1"}}) == "ok-1"
    assert document_name({"metadata": {"name": "../x"}}) is None
    assert document_name({}) is None
    assert ConfigKind.LLM_BACKEND.collection == "llm-models"
    assert ConfigKind.ROLE_MAPPING.collection is None


def test_llm_model_catalog_uses_weakest_backend() -> None:
    docs: list[dict[str, object]] = [
        {
            "kind": "LlmModel",
            "metadata": {"name": "default"},
            "spec": {
                "backends": [
                    {"location": "local", "max_class": "special"},
                    {"location": "eu", "max_class": "internal"},
                ],
                "required_groups": ["staff"],
            },
        },
        {"kind": "LlmModel", "metadata": {"name": "broken"}, "spec": {"backends": [1]}},
        {
            "kind": "LlmModel",
            "metadata": {"name": "moon"},
            "spec": {"backends": [{"location": "x"}]},
        },
        {"kind": "LlmModel", "metadata": {"name": "empty"}, "spec": {"backends": []}},
        {
            "kind": "View",
            "metadata": {"name": "v"},
            "spec": {"data_class": "employee", "k_min": 5, "aggregating": True},
        },
        {
            "kind": "Connector",
            "metadata": {"name": "c"},
            "spec": {"tools": [{"name": "t", "data_class": "personal", "required_groups": ["g"]}]},
        },
    ]
    catalog = catalog_from_documents(docs)
    model = catalog.llm_models["default"]
    assert model.location is LlmLocation.EU
    assert model.max_class is DataClass.INTERNAL
    assert model.required_groups == frozenset({"staff"})
    assert set(catalog.llm_models) == {"default"}
    assert catalog.views["v"].data_class is DataClass.EMPLOYEE
    assert catalog.connectors["c"].tools["t"].required_groups == frozenset({"g"})


def test_new_kinds_load() -> None:
    text = (
        "apiVersion: papaia-studio/v1\nkind: LlmModel\nmetadata: {name: default}\n"
        "spec: {backends: [{id: a, base_url: 'http://x', model: m, location: local, "
        "max_class: internal}]}\n---\n"
        "apiVersion: papaia-studio/v1\nkind: DataSource\nmetadata: {name: erp}\n"
        "spec: {kind: postgres}\n"
    )
    kinds = [d.kind for d in load_documents(text, "f.yaml")]
    assert kinds == [ConfigKind.LLM_MODEL, ConfigKind.DATA_SOURCE]


def test_collections_refused_with_core_code() -> None:
    with pytest.raises(ConfigError) as info:
        load_documents(_doc("Connector", "{collections: [docs]}"), "f.yaml")
    assert info.value.code == "connector.collections_removed"


def test_catalog_carries_release_02_fields() -> None:
    text = (
        _doc("DataSource", "{kind: postgres, identity: user_context}", name="erp")
        + "---\n"
        + _doc("View", "{class: confidential, source: erp}", name="minutes")
        + "---\n"
        + _doc("View", "{class: internal, source: missing}", name="orders")
        + "---\n"
        + _doc(
            "Connector",
            "{auth_mode: token_exchange, context_assertion: 'off', knowledge_source: dms-main,"
            " tools: [{name: search, class: internal}],"
            " document_classification: {tools: [search], attribute: tag_names,"
            " rules: [{match: HR, class: employee}]}}",
            name="docs",
        )
    )
    catalog = catalog_from_documents(_docs(text))
    assert catalog.views["minutes"].identity_mode.value == "user_context"
    assert catalog.views["orders"].identity_mode.value == "service"
    docs = catalog.connectors["docs"]
    assert docs.context_assertion == "off"
    assert docs.knowledge_source == "dms-main"
    assert docs.document_classification is not None


_ISSUER_CONNECTOR = _doc(
    "Connector",
    "{url: 'https://dms.example.test/mcp', auth_mode: token_exchange, audience: dms, "
    "token_exchange: {kind: rfc8693, "
    "token_endpoint: '${OIDC_ISSUER}/protocol/openid-connect/token',"
    " client_id: c, client_secret_ref: 'env:PAPAIA_STUDIO_SECRET_X', audience: dms}}",
    name="dms",
)


def test_apply_expands_the_issuer_in_the_token_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OIDC_ISSUER", "https://auth.example.test/realms/papaia/")
    (doc,) = _docs(_ISSUER_CONNECTOR)
    spec = doc["spec"]
    assert isinstance(spec, dict)
    assert spec["token_exchange"]["token_endpoint"] == (
        "https://auth.example.test/realms/papaia/protocol/openid-connect/token"
    )


def test_apply_refuses_the_issuer_placeholder_without_an_issuer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OIDC_ISSUER", raising=False)
    with pytest.raises(ConfigError, match="set OIDC_ISSUER"):
        load_documents(_ISSUER_CONNECTOR, "f.yaml")
    monkeypatch.setenv("OIDC_ISSUER", "https://auth.example.test")
    with pytest.raises(ConfigError, match="must start"):
        shifted = _ISSUER_CONNECTOR.replace("'${OIDC_ISSUER}", "'https://x${OIDC_ISSUER}")
        load_documents(shifted, "f")
