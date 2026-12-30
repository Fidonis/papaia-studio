"""Import files for another system: a CSV export in the layout it expects (ADR-0114)."""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from gateway_testkit import Harness
from openpyxl import load_workbook

from papaia_studio_gateway.exporter import CsvOptions, ExportMeta, render

META = ExportMeta(
    app_name="A", release="r1", data_class="internal", exported_at=datetime(2026, 1, 1, tzinfo=UTC)
)
ROWS: list[dict[str, Any]] = [
    {"no": "LS-1001", "amount": -12.5, "weight": "1200.40", "on": "2026-12-03", "flag": "X"},
    {"no": "=HYPERLINK()", "amount": 3, "weight": "about 5", "on": "not a date", "flag": ""},
]
TYPES = {"amount": "number", "weight": "number", "on": "date"}


def _read(content: bytes, encoding: str, delimiter: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(content.decode(encoding)), delimiter=delimiter))


def test_an_import_file_takes_the_layout_of_the_other_system() -> None:
    options = CsvOptions(
        delimiter=";",
        decimal=",",
        date_format="dd.mm.yyyy",
        encoding="cp1252",
        headers=["Lieferschein", "Betrag", "Gewicht", "Datum", "Gefahrgut"],
        types=TYPES,
    )
    document = render(
        "csv",
        columns=["no", "amount", "weight", "on", "flag"],
        rows=ROWS,
        meta=META,
        filename="f.csv",
        csv_options=options,
    )
    assert document.media_type == "text/csv; charset=windows-1252"
    assert not document.content.startswith(b"\xef\xbb\xbf")
    assert b"\r\n" in document.content
    assert _read(document.content, "cp1252", ";") == [
        ["Lieferschein", "Betrag", "Gewicht", "Datum", "Gefahrgut"],
        # A negative amount is a number, not a formula.
        ["LS-1001", "-12,5", "1200,40", "03.12.2026", "X"],
        # Values that do not fit their type stay text, and texts are escaped.
        ["'=HYPERLINK()", "3", "about 5", "not a date", ""],
    ]
    assert document.replaced == 0


@pytest.mark.parametrize(
    ("date_format", "expected"),
    [
        ("yyyy-mm-dd", "2026-12-03"),
        ("dd/mm/yyyy", "03/12/2026"),
        ("mm/dd/yyyy", "12/03/2026"),
        ("yyyymmdd", "20261203"),
    ],
)
def test_dates_in_every_format(date_format: str, expected: str) -> None:
    options = CsvOptions(header=False, date_format=date_format, types={"on": "date"})
    document = render(
        "csv",
        columns=["on"],
        rows=[{"on": "2026-12-03"}],
        meta=META,
        filename="f.csv",
        csv_options=options,
    )
    assert _read(document.content, "utf-8-sig", ",") == [[expected]]


def test_without_header_and_with_tabs() -> None:
    options = CsvOptions(delimiter="\t", header=False, encoding="utf-8", types={"t": "datetime"})
    document = render(
        "csv",
        columns=["a", "t"],
        rows=[{"a": "Grüße", "t": "2026-12-03T08:15:00+00:00"}],
        meta=META,
        filename="f.csv",
        csv_options=options,
    )
    assert document.content == "Grüße\t2026-12-03 08:15\r\n".encode()
    assert document.media_type == "text/csv; charset=utf-8"


def test_characters_windows_1252_cannot_hold_are_counted() -> None:
    options = CsvOptions(encoding="cp1252", header=False)
    document = render(
        "csv",
        columns=["a"],
        rows=[{"a": "Ä € ≤ ≤"}],
        meta=META,
        filename="f.csv",
        csv_options=options,
    )
    assert document.content == "Ä € ? ?\r\n".encode("cp1252")
    assert document.replaced == 2


def test_csv_options_belong_to_csv() -> None:
    with pytest.raises(ValueError, match="csv"):
        render("xlsx", columns=[], rows=[], meta=META, filename="f", csv_options=CsvOptions())


def test_a_plain_csv_export_writes_numbers_plain_and_escapes_texts() -> None:
    document = render(
        "csv",
        columns=["n", "d", "s", "t", "u"],
        rows=[
            {"n": -1, "d": Decimal("-12345.60"), "s": "-12345.6", "t": "=1+1", "u": "@x"},
            {"n": 2.5, "d": "-7", "s": "+49 851", "t": "-", "u": None},
        ],
        meta=META,
        filename="f.csv",
        types={"d": "number"},
    )
    assert _read(document.content, "utf-8-sig", ",") == [
        ["n", "d", "s", "t", "u"],
        # JSON numbers and values of a number column are numbers ...
        ["-1", "-12345.60", "'-12345.6", "'=1+1", "'@x"],
        # ... a text column keeps the guard, however its value looks.
        ["2.5", "-7", "'+49 851", "'-", ""],
    ]


def test_xlsx_and_pdf_write_typed_numbers_as_numbers() -> None:
    xlsx = render(
        "xlsx",
        columns=["d", "s"],
        rows=[{"d": "-12.5", "s": "-12.5"}],
        meta=META,
        filename="f.xlsx",
        types={"d": "number"},
    )
    sheet = load_workbook(io.BytesIO(xlsx.content))["Data"]
    assert sheet["A2"].value == Decimal("-12.5") or sheet["A2"].value == -12.5
    assert sheet["B2"].value == "'-12.5"
    pdf = render(
        "pdf", columns=["d"], rows=[{"d": "-1"}], meta=META, filename="f.pdf", types={"d": "number"}
    )
    assert pdf.content.startswith(b"%PDF")


def test_a_json_number_is_a_number_in_a_column_without_a_type() -> None:
    document = render(
        "csv",
        columns=["n", "s"],
        rows=[{"n": -12.5, "s": "-12.5"}],
        meta=META,
        filename="f.csv",
        csv_options=CsvOptions(delimiter=";", decimal=","),
    )
    assert _read(document.content, "utf-8-sig", ";") == [["n", "s"], ["-12,5", "'-12.5"]]


def test_labels_stand_for_stored_values() -> None:
    options = CsvOptions(
        delimiter=";",
        labels={"state": {"unreadable": "nicht lesbar", "true": "ja"}, "ok": {"true": "ja"}},
    )
    document = render(
        "csv",
        columns=["state", "ok"],
        rows=[{"state": "unreadable", "ok": True}, {"state": "other", "ok": False}],
        meta=META,
        filename="f.csv",
        csv_options=options,
    )
    assert _read(document.content, "utf-8-sig", ";") == [
        ["state", "ok"],
        ["nicht lesbar", "ja"],
        ["other", "false"],
    ]
    escaped = render(
        "csv",
        columns=["state"],
        rows=[{"state": "x"}],
        meta=META,
        filename="f.csv",
        csv_options=CsvOptions(labels={"state": {"x": "=evil()"}}),
    )
    assert _read(escaped.content, "utf-8-sig", ",") == [["state"], ["'=evil()"]]


LAYOUT = {
    "delimiter": ";",
    "decimal": ",",
    "date_format": "dd.mm.yyyy",
    "encoding": "cp1252",
    "headers": ["Beleg", "Betrag"],
    "types": {"amount": "number"},
}


async def test_the_gateway_writes_the_import_file(harness: Harness) -> None:
    await harness.login()
    body = (
        await harness.rpc(
            "export.create",
            {
                "format": "csv",
                "rows": [{"no": "LS-1", "amount": 1.5}, {"no": "LS-2 ≤", "amount": -2}],
                "columns": ["no", "amount"],
                "filename": "booking",
                "csv": LAYOUT,
            },
        )
    ).json()
    assert body["ok"] is True, body
    result = body["result"]
    assert result["format"] == "csv"
    assert result["replaced"] == 1
    download = await harness.client.get(f"/gw/v1/exports/{result['export_id']}")
    assert download.status_code == 200
    assert download.headers["content-type"].startswith("text/csv; charset=windows-1252")
    assert _read(download.content, "cp1252", ";") == [
        ["Beleg", "Betrag"],
        ["LS-1", "1,5"],
        ["LS-2 ?", "-2"],
    ]


@pytest.mark.parametrize(
    "params",
    [
        {"format": "xlsx", "rows": [{"no": "x"}], "csv": {}},
        {"format": "csv", "rows": [{"no": "x"}], "csv": {"headers": ["a", "b"]}},
        {"format": "csv", "rows": [{"no": "x"}], "csv": {"types": {"other": "number"}}},
        {"format": "csv", "rows": [{"no": "x"}], "csv": {"delimiter": "x"}},
        {"format": "csv", "rows": [{"no": "x"}], "csv": {"encoding": "latin-1"}},
        {"format": "csv", "rows": [{"no": "x"}], "csv": {"date_format": "%Y"}},
        {"format": "csv", "rows": [{"no": "x"}], "csv": {"labels": {"other": {"a": "b"}}}},
    ],
)
async def test_a_layout_that_does_not_fit_is_refused(
    harness: Harness, params: dict[str, Any]
) -> None:
    await harness.login()
    body = (await harness.rpc("export.create", params)).json()
    assert body["ok"] is False, body
    assert body["error"]["code"] == "invalid_params"
