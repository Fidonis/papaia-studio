"""Documents of the test set through the gateway over real HTTP (ADR-0103).

The model is the stand-in of ``tests/document-check/stub.py``: it recognises the
pictures and cannot read. This shows that pages, request, answer and values fit
together, and says nothing about how well a model reads.
"""

from __future__ import annotations

import sys
import threading
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
from gateway_testkit import (
    PUBLIC_URL,
    RELEASE_ID,
    SLUG,
    FakeControlPlane,
    Harness,
    build_harness,
    manifest_dict,
    release_doc,
)

from papaia_studio_gateway.web import CSRF_HEADER

FOLDER = Path(__file__).resolve().parents[3] / "tests" / "document-check"
sys.path.insert(0, str(FOLDER))

from cases import CASES, Case  # type: ignore[import-not-found]  # noqa: E402
from stub import Stub, serve  # type: ignore[import-not-found]  # noqa: E402

PHOTOS = [c for c in CASES if c.format == "jpg" and c.expected != "unreadable"]
NOTE_FIELDS = [
    {"name": "delivery_note_no", "label": "Number", "type": "text"},
    {"name": "delivery_date", "label": "Date", "type": "date"},
    {"name": "sender", "label": "Supplier", "type": "text"},
    {"name": "weight_kg", "label": "Weight", "type": "decimal"},
]
WASTE_FIELDS = [
    {"name": "paper_no", "label": "Number", "type": "text"},
    {"name": "paper_date", "label": "Date", "type": "date"},
    {"name": "producer", "label": "Producer", "type": "text"},
    {"name": "waste_code", "label": "Waste code", "type": "text"},
]
LAB_FIELDS = [
    {"name": "report_no", "label": "Report", "type": "text"},
    *(
        {"name": f"{name}{end}", "label": f"{name}{end}", "type": kind}
        for name in ("lead", "pah", "hydrocarbons")
        for end, kind in (("", "decimal"), ("_unit", "text"))
    ),
    {"name": "ph", "label": "pH", "type": "decimal"},
]
ACCEPTANCE = next(c for c in CASES if c.kind == "acceptance")
#: Every field of the acceptance template, as the template asks for it.
ACCEPTANCE_FIELDS = [
    {
        "name": name,
        "label": name,
        "type": "date"
        if name == "sampled_on"
        else "text"
        if name.endswith("_unit") or name in {"report_no", "sample", "material", "laboratory"}
        else "decimal",
    }
    for name in ACCEPTANCE.fields
]
FIELDS = {
    "note": NOTE_FIELDS,
    "waste": WASTE_FIELDS,
    "lab": LAB_FIELDS,
    "acceptance": ACCEPTANCE_FIELDS,
}
CHECK = {
    "note": "dangerous_goods",
    "waste": "hazardous_waste",
    "lab": "hazardous_waste",
    "acceptance": "hazardous_waste",
}
NOTES_FIELDS = [
    {"name": "customer", "label": "Customer", "type": "text"},
    {"name": "site", "label": "Site", "type": "text"},
    {"name": "process_no", "label": "Order", "type": "text"},
    {
        "name": "category",
        "label": "Category",
        "type": "choice",
        "options": ["Mangel", "Absprache", "Material", "Sonstiges"],
    },
    {"name": "note", "label": "Note", "type": "longtext"},
]


@pytest.fixture(scope="module")
def model_url() -> Iterator[str]:
    server = serve(Stub())
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}/v1"
    server.shutdown()
    server.server_close()


@pytest.fixture
async def desk(model_url: str) -> AsyncIterator[Harness]:
    manifest = manifest_dict()
    manifest["spec"]["permissions"] += [
        {"kind": "media", "capture": ["photo"], "class": "internal"},
        {"kind": "llm", "models": ["vision"], "with_data": True},
    ]
    cp = FakeControlPlane()
    cp.add_release(release_doc(manifest=manifest))
    backend = {
        "id": "eyes",
        "base_url": model_url,
        "model": "sees",
        "location": "local",
        "max_class": "internal",
        "images": True,
    }
    cp.bundle["llm_models"].append({"alias": "vision", "backends": [backend]})
    h = build_harness(cp)
    await h.gateway.state.poll_once()
    await h.login()
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


async def _read(h: Harness, case: Case) -> dict[str, Any]:
    stored = await h.client.post(
        "/gw/v1/attachments",
        content=(FOLDER / "files" / f"{case.id}.jpg").read_bytes(),
        headers={
            CSRF_HEADER: h.csrf,
            "Origin": PUBLIC_URL,
            "Content-Type": "image/jpeg",
            "X-Papaia-Studio-App": SLUG,
            "X-Papaia-Studio-Version": RELEASE_ID,
        },
    )
    answer = await h.rpc(
        "document.read",
        {
            "model": "vision",
            "attachments": [stored.json()["id"]],
            "fields": FIELDS[case.kind],
            "checks": [CHECK[case.kind]],
        },
    )
    assert answer.json()["ok"], answer.text
    return dict(answer.json()["result"])


@pytest.mark.parametrize("case", PHOTOS, ids=lambda c: c.id)
async def test_a_note_comes_back_with_its_text_and_values(desk: Harness, case: Case) -> None:
    result = await _read(desk, case)
    assert result["pages"] == list(case.pages)
    values = {name: field["value"] for name, field in result["fields"].items()}
    assert values == case.fields
    # Every value of these papers stands in their text, in whatever notation. Only the
    # date 12/02/2026 can be read in two ways, and nothing else on that paper tells.
    unsure = {n for n, f in result["fields"].items() if f["status"] == "read" and not f["in_text"]}
    assert unsure == ({"delivery_date"} if case.id == "06-en-acid-words" else set())
    assert result["opinions"] == {CHECK[case.kind]: "yes" if case.dangerous else "no"}


def test_every_acceptance_report_holds_every_parameter_with_its_unit() -> None:
    reports = [c for c in CASES if c.kind == "acceptance"]
    assert {c.light for c in reports} == {"good", "warn", "bad", "undecided"}
    for case in reports:
        assert set(case.fields) == set(ACCEPTANCE.fields), case.id
        units = {k: v for k, v in case.fields.items() if k.endswith("_unit") and v is not None}
        assert all(unit in case.pages[0] for unit in units.values()), case.id


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        (
            "Kunde Musterbau, Baustelle Lindenweg, Auftrag 4711: Das Gerüst bleibt bis Freitag "
            "stehen, Abbau erst nach der Abnahme.",
            {
                "customer": "Musterbau",
                "site": "Lindenweg",
                "process_no": "4711",
                "category": "Absprache",
                "note": "Das Gerüst bleibt bis Freitag stehen, Abbau erst nach der Abnahme.",
            },
        ),
        (
            "Bitte morgen anrufen.",
            {
                "customer": None,
                "site": None,
                "process_no": None,
                "category": None,
                "note": "Bitte morgen anrufen.",
            },
        ),
    ],
)
async def test_a_dictated_text_fills_the_fields_it_names(
    desk: Harness, said: str, expected: dict[str, Any]
) -> None:
    answer = await desk.rpc(
        "document.read", {"model": "vision", "text": said, "fields": NOTES_FIELDS}
    )
    assert answer.json()["ok"], answer.text
    result = answer.json()["result"]
    assert {name: field["value"] for name, field in result["fields"].items()} == expected
    assert result["pages"] == [said]
