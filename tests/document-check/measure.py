"""Runs the test set against a model that reads images and scores the result.

The request, the checks of the answer and the scoring rules are the ones of the
product: ``papaia_studio_gateway.documents`` and the rules of the block runtime.
Only the way there is shorter: the script talks to the endpoint itself.

    export DOCUMENT_CHECK_KEY=...           # when the endpoint needs a key
    uv run --package papaia-studio-gateway python tests/document-check/measure.py \
        --base-url http://127.0.0.1:4000/v1 --model <alias> --out answers.json

``--model`` is the name in the field ``model`` of the backend in the model
catalog; in the papaia stack the alias of the platform. The key is read from the
environment variable named by ``--key-env`` and never printed. ``--repeat``
reads every document several times, because models do not always answer alike.
The report counts asterisks the model lost and digits it misread on their own.
The answers are kept in ``--out`` (synthetic documents only), so that they can
be scored again after a change of the rules:

    node tests/document-check/score.mjs answers.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).parent))

from cases import CASES, Case

from papaia_studio_core.catalog import LlmLocation
from papaia_studio_core.classes import DataClass
from papaia_studio_gateway.attachments import inspect_jpeg
from papaia_studio_gateway.controlplane import LlmBackendConfig
from papaia_studio_gateway.documents import (
    DocumentAnswerError,
    DocumentCheck,
    DocumentField,
    Page,
    answer_schema,
    document_messages,
    image_tokens,
    parse_answer,
)
from papaia_studio_gateway.llm import LlmBackendError, LlmProxy, MemoryBudgetLedger
from papaia_studio_gateway.secrets import SecretResolver

HERE = Path(__file__).parent
#: Name under which the key is resolved like a key of the model catalog.
_KEY = "PAPAIA_STUDIO_SECRET_MEASURED"
FIELDS: dict[tuple[str, str], list[tuple[str, str, str]]] = {
    ("note", "de"): [
        ("delivery_note_no", "Lieferschein-Nr.", "text"),
        ("delivery_date", "Lieferdatum", "date"),
        ("sender", "Lieferant", "text"),
        ("weight_kg", "Gesamtgewicht (kg)", "decimal"),
    ],
    ("note", "en"): [
        ("delivery_note_no", "Delivery note no.", "text"),
        ("delivery_date", "Delivery date", "date"),
        ("sender", "Supplier", "text"),
        ("weight_kg", "Total weight (kg)", "decimal"),
    ],
    ("waste", "de"): [
        ("paper_no", "Nr. des Papiers", "text"),
        ("paper_date", "Datum", "date"),
        ("producer", "Erzeuger", "text"),
        ("waste_code", "Erster Abfallschlüssel", "text"),
    ],
    ("waste", "en"): [
        ("paper_no", "Number of the paper", "text"),
        ("paper_date", "Date", "date"),
        ("producer", "Producer", "text"),
        ("waste_code", "First waste code", "text"),
    ],
    ("lab", "de"): [
        ("report_no", "Bericht-Nr.", "text"),
        ("lead", "Blei", "decimal"),
        ("lead_unit", "Einheit Blei", "text"),
        ("pah", "PAK", "decimal"),
        ("pah_unit", "Einheit PAK", "text"),
        ("hydrocarbons", "Kohlenwasserstoffe", "decimal"),
        ("hydrocarbons_unit", "Einheit Kohlenwasserstoffe", "text"),
        ("ph", "pH-Wert", "decimal"),
    ],
}
#: The hints of the template "Check laboratory values".
HINTS = {
    "decimal": "Die Zahl aus der Spalte Ergebnis. "
    "Steht dort „<“ oder „n. n.“, bleibt das Feld leer.",
    "text": "Genau wie gedruckt, zum Beispiel mg/kg",
}
CHECKS: dict[str, list[DocumentCheck]] = {
    "note": ["dangerous_goods"],
    "waste": ["hazardous_waste"],
    "lab": [],
}


def fields_of(case: Case) -> list[DocumentField]:
    """The fields of the template, in the language of the paper."""
    return [
        DocumentField.model_validate(
            {
                "name": name,
                "label": label,
                "type": kind,
                "hint": HINTS[kind] if case.kind == "lab" and name != "report_no" else None,
            }
        )
        for name, label, kind in FIELDS[case.kind, case.language]
    ]


def pages_of(case: Case, folder: Path) -> list[Page]:
    """The pages as the gateway stores them."""
    return [
        Page(*inspect_jpeg((folder / f"{case.id}-{n}.jpg").read_bytes()))
        for n in range(1, len(case.pages) + 1)
    ]


async def read(
    llm: LlmProxy, backend: LlmBackendConfig, case: Case, folder: Path, args: argparse.Namespace
) -> dict[str, Any]:
    """One reading, or why there is none."""
    fields, pages = fields_of(case), pages_of(case, folder)
    started = time.monotonic()
    try:
        answer, tokens = await llm.read_document(
            backend,
            data_class=DataClass(args.data_class),
            messages=document_messages(pages, fields, CHECKS[case.kind]),
            schema=answer_schema(fields, CHECKS[case.kind], page_count=len(pages)),
            image_tokens=image_tokens(pages),
            max_tokens=args.max_tokens,
            max_seconds=args.timeout,
        )
        if answer is None:
            return {"error": "the answer reached the token limit"}
        found = parse_answer(answer, fields, page_count=len(pages), checks=CHECKS[case.kind])
    except (LlmBackendError, DocumentAnswerError) as exc:
        return {"error": str(exc)}
    return {
        "pages": list(found.pages),
        "complete": found.complete,
        "fields": {name: value.to_json() for name, value in found.fields.items()},
        "opinions": dict(found.opinions),
        "seconds": round(time.monotonic() - started, 1),
        "tokens": tokens,
    }


async def measure(
    args: argparse.Namespace, folder: Path, key: str | None
) -> dict[str, list[dict[str, Any]]]:
    """Every chosen document, one after the other: this is no load test."""
    backend = LlmBackendConfig(
        id="measured",
        base_url=args.base_url,
        model=args.model,
        api_key_ref=None if key is None else f"env:{_KEY}",
        location=LlmLocation.LOCAL,
        max_class=args.data_class,
        images=True,
    )
    readings: dict[str, list[dict[str, Any]]] = {}
    async with httpx.AsyncClient() as http:
        llm = LlmProxy(
            http,
            SecretResolver({} if key is None else {_KEY: key}),
            MemoryBudgetLedger(),
            max_tokens=args.max_tokens,
            timeout=args.timeout,
        )
        for case in CASES:
            # The acceptance reports are for the suite test overlay, not for the scoring.
            if (args.only and case.id not in args.only) or case.kind == "acceptance":
                continue
            for _ in range(args.repeat):
                reading = await read(llm, backend, case, folder, args)
                readings.setdefault(case.id, []).append(reading)
                print(f"{case.id}: {reading.get('error', 'read')}", file=sys.stderr)
    return readings


def main() -> int:
    """Command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--key-env", default="DOCUMENT_CHECK_KEY")
    parser.add_argument("--data-class", default="internal", choices=[c.value for c in DataClass])
    parser.add_argument("--max-tokens", type=int, default=8192)
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--only", nargs="*", default=[])
    parser.add_argument("--out", type=Path, default=Path("document-check-answers.json"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        subprocess.run(["node", str(HERE / "render.mjs"), name], check=True)  # noqa: S603, S607 - own scripts
        readings = asyncio.run(measure(args, folder, os.environ.get(args.key_env)))
    args.out.write_text(
        json.dumps({"model": args.model, "readings": readings}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return subprocess.run(["node", str(HERE / "score.mjs"), str(args.out)], check=False).returncode  # noqa: S603, S607 - own scripts


if __name__ == "__main__":
    sys.exit(main())
