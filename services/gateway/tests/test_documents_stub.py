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
FIELDS = {"note": NOTE_FIELDS, "waste": WASTE_FIELDS, "lab": LAB_FIELDS}
CHECK = {"note": "dangerous_goods", "waste": "hazardous_waste", "lab": "hazardous_waste"}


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
