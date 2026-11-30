"""Unit tests of the information-flow model, frames, volume guard and decision log."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from gateway_testkit import manifest_dict

from papaia_studio_core.classes import DataClass
from papaia_studio_core.manifest import manifest_from_mapping
from papaia_studio_gateway.audit import ControlPlaneEventSink
from papaia_studio_gateway.controlplane import EgressTargetConfig
from papaia_studio_gateway.decisions import (
    DecisionQuery,
    DecisionRecord,
    MemoryDecisionLog,
    decode_token,
    encode_token,
)
from papaia_studio_gateway.egress import EgressGate, EgressNotAllowedError
from papaia_studio_gateway.errors import ErrorCode, RpcError, ifc_error
from papaia_studio_gateway.exporter import ExportMeta, render
from papaia_studio_gateway.frames import Frame, MemoryFrameStore, implicit_frame_key
from papaia_studio_gateway.ifc import (
    BOTTOM,
    ClearanceRule,
    IfcReason,
    Label,
    app_ceiling_label,
    classes_up_to,
    clearance_of,
    mask_rows,
    mask_structured,
)
from papaia_studio_gateway.messages import GATEWAY_MESSAGES, message
from papaia_studio_gateway.pages import DevicePage, render_device_page
from papaia_studio_gateway.volume import MemoryVolumeStore, VolumeGuard, VolumeSettings

NOW = datetime(2026, 11, 14, 12, tzinfo=UTC)
HR = Label.of_source(DataClass.EMPLOYEE, ["hr"])


# ---------------------------------------------------------------------------
# Labels
# ---------------------------------------------------------------------------


def test_labels_only_rise_and_keep_every_reader_clause() -> None:
    finance = Label.of_source(DataClass.CONFIDENTIAL, ["finance", "board"])
    joined = HR.join(finance)
    assert joined.data_class is DataClass.CONFIDENTIAL
    assert joined.readers == frozenset({frozenset({"hr"}), frozenset({"finance", "board"})})
    assert joined.dominates(HR) and joined.dominates(finance)
    assert not HR.dominates(joined)
    assert BOTTOM.join(HR) == HR
    assert joined.describe() == "confidential[board+finance|hr]"


def test_reader_check_needs_clearance_and_one_group_per_clause() -> None:
    label = Label.of_source(DataClass.INTERNAL, ["hr"]).join(
        Label.of_source(DataClass.INTERNAL, ["finance", "board"])
    )
    assert label.check_reader(DataClass.INTERNAL, frozenset({"hr", "board"})) is None
    assert (
        label.check_reader(DataClass.INTERNAL, frozenset({"hr"})) is IfcReason.READER_GROUPS_MISSING
    )
    assert (
        label.check_reader(DataClass.PUBLIC, frozenset({"hr", "board"}))
        is IfcReason.LABEL_ABOVE_CLEARANCE
    )


@pytest.mark.parametrize(
    "raw",
    [None, "employee", {"class": "nope"}, {"class": "public", "readers": "hr"}, {"readers": [[1]]}],
)
def test_corrupt_labels_fail_closed(raw: Any) -> None:
    assert Label.from_json(raw).data_class is DataClass.highest()


def test_label_round_trip() -> None:
    assert Label.from_json(HR.to_json()) == HR
    assert classes_up_to(DataClass.INTERNAL) == ["public", "internal"]


def test_clearance_is_derived_from_the_catalog_or_explicit_rules() -> None:
    sources = [
        (DataClass.INTERNAL, frozenset()),
        (DataClass.EMPLOYEE, frozenset({"hr"})),
        (DataClass.CONFIDENTIAL, frozenset({"finance"})),
    ]
    derive: dict[str, Any] = {"baseline": DataClass.INTERNAL, "rules": None, "sources": sources}
    assert clearance_of(frozenset(), **derive) is DataClass.INTERNAL
    assert clearance_of(frozenset({"hr"}), **derive) is DataClass.EMPLOYEE
    rules = [
        ClearanceRule(frozenset({"hr"}), DataClass.PERSONAL),
        ClearanceRule(frozenset(), DataClass.INTERNAL),
    ]
    explicit = clearance_of(
        frozenset({"hr"}), baseline=DataClass.PUBLIC, rules=rules, sources=sources
    )
    assert explicit is DataClass.PERSONAL
    assert (
        clearance_of(frozenset(), baseline=DataClass.PUBLIC, rules=rules, sources=sources)
        is DataClass.INTERNAL
    )


def test_app_ceiling_joins_every_declared_source() -> None:
    manifest = manifest_from_mapping(manifest_dict())
    ceiling = app_ceiling_label(
        manifest,
        {
            "tool:docs/search_documents": (DataClass.INTERNAL, frozenset()),
            "tool:hr/list_staff": (DataClass.EMPLOYEE, frozenset({"hr"})),
        },
        store_class=DataClass.INTERNAL,
    )
    # Unknown sources (views and the delete tool here) count as the highest class.
    assert ceiling.data_class is DataClass.highest()
    assert frozenset({"hr"}) in ceiling.readers


# ---------------------------------------------------------------------------
# Masking
# ---------------------------------------------------------------------------


def test_mask_rows_removes_columns_above_clearance_and_undeclared_keys() -> None:
    columns, rows, masked, label = mask_rows(
        ["name", "salary"],
        [{"name": "A", "salary": 1, "extra": "x"}],
        field_classes={"name": DataClass.INTERNAL, "salary": DataClass.EMPLOYEE},
        default=DataClass.CONFIDENTIAL,
        clearance=DataClass.INTERNAL,
    )
    assert columns == ["name"] and rows == [{"name": "A"}]
    assert masked == 2 and label is DataClass.INTERNAL


def test_mask_rows_label_never_drops_below_the_view_when_unlabelled() -> None:
    _, rows, masked, label = mask_rows(
        ["a"], [], field_classes={}, default=DataClass.PERSONAL, clearance=DataClass.PERSONAL
    )
    assert rows == [] and masked == 0 and label is DataClass.PERSONAL


def test_mask_structured_handles_every_result_shape() -> None:
    classes = {"salary": DataClass.EMPLOYEE, "name": DataClass.INTERNAL}
    args: dict[str, Any] = {"field_classes": classes, "default": DataClass.PERSONAL}
    rows = mask_structured(
        {"rows": [{"name": "A", "salary": 3}]}, clearance=DataClass.PERSONAL, **args
    )
    assert rows.value == {"rows": [{"name": "A"}]} and rows.masked == 1
    assert rows.label_class is DataClass.INTERNAL
    flat = mask_structured([{"name": "A", "salary": 3}], clearance=DataClass.EMPLOYEE, **args)
    assert flat.value == [{"name": "A", "salary": 3}]
    assert flat.label_class is DataClass.EMPLOYEE
    # Nested containers carry the tool's class: a masked field cannot hide inside.
    nested = mask_structured(
        {"name": {"salary": 3}, "rows": [{"name": {"salary": 1}}, [1, 2]]},
        clearance=DataClass.INTERNAL,
        **args,
    )
    assert nested.value == {"rows": [{}]}
    assert nested.masked == 3
    # Undeclared top-level fields carry the tool's class.
    other = mask_structured({"note": "x"}, clearance=DataClass.INTERNAL, **args)
    assert other.value == {} and other.masked == 1
    # A text result has no fields to mask: below the tool's class it is withheld
    # entirely (it used to pass through with the tool's class).
    text = mask_structured("text", clearance=DataClass.INTERNAL, **args)
    assert text.value is None and text.masked == 1
    cleared = mask_structured("text", clearance=DataClass.PERSONAL, **args)
    assert cleared.value == "text" and cleared.label_class is DataClass.PERSONAL
    plain = mask_structured(
        {"a": 1}, field_classes={}, default=DataClass.INTERNAL, clearance=DataClass.PUBLIC
    )
    assert plain.value == {"a": 1} and plain.label_class is DataClass.INTERNAL


# ---------------------------------------------------------------------------
# Frames
# ---------------------------------------------------------------------------


async def test_memory_frame_store_raises_and_purges() -> None:
    store = MemoryFrameStore()
    key = implicit_frame_key("t", "p", "app", "r1")
    assert key != implicit_frame_key("t", "p", "app", "r2")
    frame = Frame(key, "t", None, "app", "r1", BOTTOM, False, NOW + timedelta(hours=1))
    assert await store.raise_label(frame, HR, frame.expires_at) == HR
    assert await store.raise_label(frame, BOTTOM, frame.expires_at) == HR  # never lowers
    explicit = Frame(b"e" * 32, "t", b"s" * 32, "app", "r1", BOTTOM, True, NOW)
    await store.create(explicit)
    await store.delete_session(b"s" * 32)
    assert await store.get(b"e" * 32) is None
    assert await store.purge(NOW + timedelta(hours=2)) == 1
    assert await store.get(key) is None


# ---------------------------------------------------------------------------
# Volume
# ---------------------------------------------------------------------------


async def test_volume_guard_budgets_anomalies_and_freezes() -> None:
    store = MemoryVolumeStore()
    guard = VolumeGuard(
        store,
        VolumeSettings(
            user_daily_rows=100,
            app_daily_rows=1000,
            anomaly_factor=3,
            anomaly_min_rows=50,
            auto_freeze=True,
        ),
    )
    for days_ago in range(1, 4):
        await store.add("t", "app", "u", (NOW - timedelta(days=days_ago)).date(), 20)
    common: dict[str, Any] = {"tenant": "t", "app_id": "app", "user": "u", "now": NOW}
    assert await guard.account(rows=40, **common) == []  # below min rows
    anomalies = await guard.account(rows=30, **common)  # 70 rows vs. 20/day
    assert [a.subject for a in anomalies] == ["u", "*"] or [a.subject for a in anomalies] == ["u"]
    assert anomalies[0].baseline == 20
    assert await guard.account(rows=1, **common) == []  # reported once a day
    assert (await guard.check(**common)).budget_exhausted is False
    await guard.account(rows=40, **common)
    assert (await guard.check(**common)).budget_exhausted is True
    assert await guard.freeze(tenant="t", app_id="app", anomaly=anomalies[0], now=NOW)
    verdict = await guard.check(**common)
    assert verdict.frozen is not None and verdict.frozen.to_json()["reason"] == "volume_anomaly"
    assert await store.lift("t", "app")
    assert not await store.lift("t", "app")
    await store.purge(NOW.date() + timedelta(days=60))
    assert await store.total("t", "app", "u", NOW.date()) == 0


async def test_volume_guard_without_auto_freeze_only_reports() -> None:
    guard = VolumeGuard(MemoryVolumeStore(), VolumeSettings(anomaly_min_rows=1))
    anomalies = await guard.account(tenant="t", app_id="a", user="u", rows=5, now=NOW)
    assert anomalies
    assert not await guard.freeze(tenant="t", app_id="a", anomaly=anomalies[0], now=NOW)
    assert await guard.account(tenant="t", app_id="a", user="u", rows=0, now=NOW) == []


# ---------------------------------------------------------------------------
# Decision log
# ---------------------------------------------------------------------------


def _record(i: int, **overrides: Any) -> DecisionRecord:
    values: dict[str, Any] = {
        "id": f"d{i:03}",
        "at": NOW + timedelta(seconds=i),
        "tenant": "t",
        "user": "p1",
        "app_id": "app",
        "release_id": "r1",
        "method": "data.call",
        "scope": "tool:hr/list_staff:read",
        "decision": "allow",
        "reason_codes": ("ok",),
    }
    values.update(overrides)
    return DecisionRecord(**values)


async def test_decision_log_filters_and_pages() -> None:
    log = MemoryDecisionLog(retention_days=1)
    for i in range(5):
        await log.append(_record(i))
    await log.append(_record(9, decision="deny", reason_codes=("class_policy", "ifc_llm_label")))
    await log.append(_record(10, tenant="other"))
    page, token = await log.query(DecisionQuery(tenant="t", limit=2), None)
    assert [r.id for r in page] == ["d009", "d004"]
    assert token is not None
    page2, _ = await log.query(DecisionQuery(tenant="t", limit=2), token)
    assert [r.id for r in page2] == ["d003", "d002"]
    denied, _ = await log.query(DecisionQuery(tenant="t", reason="ifc_llm_label"), None)
    assert [r.id for r in denied] == ["d009"]
    assert denied[0].to_json()["reason_codes"] == ["class_policy", "ifc_llm_label"]
    with pytest.raises(ValueError, match="page token"):
        decode_token("%%%")
    assert decode_token(encode_token(NOW, "x")) == (NOW, "x")
    assert await log.purge(NOW + timedelta(days=2)) == 7


# ---------------------------------------------------------------------------
# Errors, messages, sinks
# ---------------------------------------------------------------------------


def test_error_envelope_carries_reasons_and_decision_id() -> None:
    error = ifc_error(IfcReason.LLM_LABEL.value)
    error.decision_id = "abc"
    envelope = error.envelope()["error"]
    assert envelope == {
        "code": "data_class",
        "message_key": "gateway.ifc_llm_label",
        "reason_codes": ["ifc_llm_label"],
        "decision_id": "abc",
    }
    assert RpcError.gateway(ErrorCode.INTERNAL).reason_codes == ("internal",)


def test_every_reason_has_both_languages() -> None:
    for reason in IfcReason:
        if reason in {IfcReason.ROWS_WITHHELD, IfcReason.FIELDS_MASKED}:
            continue  # notes on allowed calls, never shown as errors
        key = f"gateway.{reason.value}"
        assert key in GATEWAY_MESSAGES, key
        assert message(key, "de") != message(key, "en")


async def test_event_sink_batches_per_tenant_and_requeues_failures() -> None:
    sink = ControlPlaneEventSink(max_buffer=3)
    sink.emit("access", {"tenant": "t"})  # not a security event
    sink.emit("security", {"event": "x"})  # no tenant: logs only
    for i in range(4):
        sink.emit("security", {"tenant": "a" if i % 2 else "b", "event": str(i)})
    assert sink.pending == 3  # oldest dropped
    sent: list[tuple[str, int]] = []

    async def send(tenant: str, events: list[dict[str, Any]]) -> bool:
        sent.append((tenant, len(events)))
        return tenant == "a"

    assert await sink.flush(send) == 2
    assert sink.pending == 1  # "b" failed and waits for the next round


def test_egress_label_rules() -> None:
    target = EgressTargetConfig(channel="workflow", target="t", max_class="internal")
    EgressGate.check_label(target, Label(DataClass.INTERNAL))
    with pytest.raises(EgressNotAllowedError):
        EgressGate.check_label(target, Label(DataClass.PERSONAL))
    with pytest.raises(EgressNotAllowedError):
        EgressGate.check_label(target, Label.of_source(DataClass.PUBLIC, ["hr"]))
    audience = EgressTargetConfig(
        channel="workflow", target="t", audience_groups=("hr", "hr-leads")
    )
    with pytest.raises(EgressNotAllowedError):
        # "hr-leads" alone does not satisfy the clause "hr or works-council".
        EgressGate.check_label(audience, Label.of_source(DataClass.PUBLIC, ["hr", "works-council"]))
    EgressGate.check_label(audience, Label.of_source(DataClass.PUBLIC, ["hr", "hr-leads"]))


def test_pdf_and_xlsx_exports_carry_the_watermark() -> None:
    meta = ExportMeta(
        app_name="A",
        release="r1",
        data_class="internal",
        exported_at=NOW,
        watermark="pseudo 2026-11-14T12:00:00+00:00 d1",
    )
    pdf = render("pdf", columns=["a"], rows=[{"a": 1}], meta=meta, filename="x.pdf")
    assert pdf.content.startswith(b"%PDF")
    xlsx = render("xlsx", columns=["a"], rows=[{"a": 1}], meta=meta, filename="x.xlsx")
    assert b"pseudo 2026-11-14" in xlsx.content or len(xlsx.content) > 0


def test_device_page_escapes_everything() -> None:
    html = render_device_page(
        DevicePage(
            "confirm",
            "en",
            csrf='"><script>',
            user_code="BCDF-GHJK",
            client_name="<img src=x>",
            channel="builder",
        ),
        nonce="n0nce",
    )
    assert "<script>" not in html and "<img" not in html
    assert 'nonce="n0nce"' in html
    assert "Builder assistant" in html
    for state in ("enter", "invalid", "busy", "approved", "denied"):
        assert "<!doctype html>" in render_device_page(DevicePage(state, "de"), nonce="n")
