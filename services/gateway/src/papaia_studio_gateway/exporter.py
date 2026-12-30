"""Platform exporter: XLSX, CSV and PDF generated on the server (spec section 9).

Apps cannot create files themselves (no network, no downloads from the
sandbox); they ask the gateway, which applies the export policy of the data
class and renders the file. The shell then hands the session-bound download
link to the user (PROTOCOL.md section 4.3).

**Formula and CSV injection.** A text value that a spreadsheet would interpret
as a formula (``=``, ``+``, ``-``, ``@``, tab or carriage return at the start)
is prefixed with an apostrophe in every format, and XLSX cells are written as
explicit strings, so an exported value can never run as a formula on the
recipient's machine (OWASP "CSV injection"). A number is no text: a JSON
number, or a value of a column the app declares as a number, is written as
plain digits, so ``-12.5`` stays a negative number in a spreadsheet.

**Metadata.** XLSX files get a second sheet and PDFs a cover page with app,
release, data class, row count, time of export and the app's description
fields. CSV has no place for metadata without breaking parsers; its metadata
is the file name and the access log.

**Import files** (ADR-0114). A CSV export may carry :class:`CsvOptions`: the
layout another system expects (separator, decimal sign, date format,
encoding, header row and its names, and the texts that stand for stored
values). Values are formatted by the type the app declares for the column; a
number or date written this way is never taken for a formula, every text still
is escaped. The table block writes its CSV download the same way, in the
notation of the person's language. The options follow the vocabulary of
file data sources (``delimiter``, ``decimal``, ``encoding``), so an import file
and a file view describe a file the same way.
"""

from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from openpyxl import Workbook
from openpyxl.cell.cell import Cell, MergedCell
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Image,
    KeepTogether,
    LongTable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    TableStyle,
)

__all__ = [
    "CSV_DATE_FORMATS",
    "CSV_ENCODINGS",
    "MEDIA_TYPES",
    "CsvOptions",
    "ExportDocument",
    "ExportMeta",
    "FormField",
    "FormPhoto",
    "FormSection",
    "escape_formula",
    "render",
    "render_form",
    "safe_filename",
]

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
MEDIA_TYPES = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv; charset=utf-8",
    "pdf": "application/pdf",
}
_FILENAME_SAFE = re.compile(r"[^A-Za-z0-9._ -]+")
_MAX_CELL = 32_000

#: Date formats of an import file, by the name an app gives them.
CSV_DATE_FORMATS: Mapping[str, str] = {
    "yyyy-mm-dd": "%Y-%m-%d",
    "dd.mm.yyyy": "%d.%m.%Y",
    "dd/mm/yyyy": "%d/%m/%Y",
    "mm/dd/yyyy": "%m/%d/%Y",
    "yyyymmdd": "%Y%m%d",
}
#: Encodings of an import file and the charset its media type names.
CSV_ENCODINGS: Mapping[str, str] = {
    "utf-8": "utf-8",
    "utf-8-sig": "utf-8",
    "cp1252": "windows-1252",
}
_PLAIN_NUMBER = re.compile(r"^-?[0-9]+(\.[0-9]+)?$")


def escape_formula(value: str) -> str:
    """Neutralise values a spreadsheet would evaluate as a formula."""
    if value.startswith(FORMULA_PREFIXES):
        return "'" + value
    return value


def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, dict | list):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return str(value)


def safe_filename(requested: str | None, *, default: str, fmt: str) -> str:
    """Sanitised file name with the right extension."""
    base = requested or default
    base = base.replace("/", "_").replace("\\", "_")
    base = _FILENAME_SAFE.sub("_", base).strip(" .") or default
    base = base[:150]
    suffix = f".{fmt}"
    if not base.lower().endswith(suffix):
        base += suffix
    return base


@dataclass(frozen=True, slots=True)
class ExportMeta:
    """Metadata printed on the metadata sheet or cover page."""

    app_name: str
    release: str
    data_class: str
    exported_at: datetime
    title: str | None = None
    description: str | None = None
    fields: Mapping[str, str] = field(default_factory=dict)
    #: Traceable watermark (ADR-0020): pseudonymous user id, time and export
    #: id. Re-identification needs the pseudonym key and the decision log, so
    #: the file itself names nobody.
    watermark: str | None = None

    def items(self, row_count: int, truncated: bool) -> list[tuple[str, str]]:
        """Key/value lines (labels are fixed, values escaped by the renderers)."""
        lines = [
            ("Title", self.title or self.app_name),
            ("App", self.app_name),
            ("Release", self.release),
            ("Data class", self.data_class),
            ("Rows", str(row_count) + (" (truncated)" if truncated else "")),
            ("Exported at", self.exported_at.astimezone(UTC).isoformat(timespec="seconds")),
            ("Generated by", "papaia Studio platform exporter"),
        ]
        if self.watermark:
            lines.append(("Watermark", self.watermark))
        if self.description:
            lines.append(("Description", self.description))
        lines.extend((str(k), str(v)) for k, v in sorted(self.fields.items()))
        return lines


@dataclass(frozen=True, slots=True)
class ExportDocument:
    """A rendered file."""

    filename: str
    media_type: str
    content: bytes
    #: Characters the encoding cannot hold, written as ``?`` (import files only).
    replaced: int = 0


@dataclass(frozen=True, slots=True)
class CsvOptions:
    """The layout of a CSV file another system imports (ADR-0114).

    ``types`` names the kind of each column (``text``, ``number``, ``date``,
    ``datetime``); a column without a type, or a value that does not fit its
    type, is written as text.
    """

    delimiter: str = ","
    decimal: str = "."
    date_format: str = "yyyy-mm-dd"
    encoding: str = "utf-8-sig"
    header: bool = True
    headers: Sequence[str] | None = None
    types: Mapping[str, str] = field(default_factory=dict)
    #: What a person reads instead of a stored value, by column: ``{"state": {"ok": "Fine"}}``.
    labels: Mapping[str, Mapping[str, str]] = field(default_factory=dict)


def _typed_number(value: Any, kind: str | None) -> str | None:
    """A number as plain digits when it is one: a JSON number or a value of a number column.

    A text of a column without the type ``number`` is never taken for a number,
    however it looks: ``-1`` typed into a text field is escaped like any text.
    """
    if isinstance(value, bool):
        return None
    if kind == "number" or isinstance(value, int | float | Decimal):
        return _number_text(value, ".")
    return None


def _plain_cell(value: Any, kind: str | None) -> str:
    """One cell of a CSV or PDF without a layout: numbers plain, every text escaped."""
    number = _typed_number(value, kind)
    if number is not None:
        return number
    return escape_formula(_cell_text(value))


def _write_xlsx_cell(cell: Cell | MergedCell, value: Any, kind: str | None = None) -> None:
    if not isinstance(cell, Cell):  # pragma: no cover - the exporter never merges cells
        raise TypeError("cannot write into a merged cell")
    number = _typed_number(value, kind) if not isinstance(value, int | float) else None
    if isinstance(value, bool) or value is None:
        cell.value = _cell_text(value) if value is not None else None
    elif isinstance(value, int | float):
        cell.value = value
    elif number is not None:
        cell.value = Decimal(number)
    else:
        text = escape_formula(_cell_text(value))[:_MAX_CELL]
        cell.value = text
        # openpyxl treats strings starting with "=" as formulas; force string.
        cell.data_type = "s"


def _render_xlsx(
    columns: Sequence[str],
    rows: Sequence[Mapping[str, Any]],
    meta: ExportMeta,
    truncated: bool,
    types: Mapping[str, str],
) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    if sheet is None:  # pragma: no cover - a new workbook always has a sheet
        raise RuntimeError("workbook without sheet")
    sheet.title = "Data"
    for index, name in enumerate(columns, start=1):
        _write_xlsx_cell(sheet.cell(row=1, column=index), name)
    for row_index, row in enumerate(rows, start=2):
        for col_index, name in enumerate(columns, start=1):
            _write_xlsx_cell(
                sheet.cell(row=row_index, column=col_index), row.get(name), types.get(name)
            )
    if meta.watermark:
        # Also in the document properties, which survive copying the data sheet.
        workbook.properties.identifier = meta.watermark[:255]
        workbook.properties.keywords = f"papaia-studio-watermark {meta.watermark}"[:255]
    info = workbook.create_sheet("About this export")
    for index, (label, value) in enumerate(meta.items(len(rows), truncated), start=1):
        _write_xlsx_cell(info.cell(row=index, column=1), label)
        _write_xlsx_cell(info.cell(row=index, column=2), value)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _render_csv(
    columns: Sequence[str], rows: Sequence[Mapping[str, Any]], types: Mapping[str, str]
) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
    writer.writerow([escape_formula(c) for c in columns])
    for row in rows:
        writer.writerow([_plain_cell(row.get(c), types.get(c)) for c in columns])
    # UTF-8 with BOM: spreadsheet applications otherwise guess a legacy encoding.
    return buffer.getvalue().encode("utf-8-sig")


def _number_text(value: Any, decimal: str) -> str | None:
    """A number as plain digits with the decimal sign, or ``None`` when it is none."""
    if isinstance(value, bool) or not isinstance(value, int | float | str | Decimal):
        return None
    if isinstance(value, int):
        return str(value)
    text = repr(value) if isinstance(value, float) else str(value).strip()
    try:
        number = value if isinstance(value, Decimal) else Decimal(text)
    except InvalidOperation:
        return None
    if not number.is_finite() or (isinstance(value, str) and not _PLAIN_NUMBER.match(text)):
        return None
    return format(number, "f").replace(".", decimal)


def _date_text(value: Any, kind: str, pattern: str) -> str | None:
    """A stored date or time in the file's date format, or ``None`` when it is none."""
    if not isinstance(value, str):
        return None
    try:
        if kind == "date":
            return date.fromisoformat(value[:10]).strftime(pattern)
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment.strftime(f"{pattern} %H:%M")


def _import_cell(
    value: Any, kind: str | None, options: CsvOptions, column: str | None = None
) -> str:
    """One cell of an import file: typed values formatted, texts escaped."""
    labels = options.labels.get(column) if column is not None else None
    if labels is not None and value is not None and _cell_text(value) in labels:
        return escape_formula(labels[_cell_text(value)])[:_MAX_CELL]
    if kind == "number" or (
        kind is None and isinstance(value, int | float | Decimal) and not isinstance(value, bool)
    ):
        # A JSON number is a number, also in a column without a type.
        number = _number_text(value, options.decimal)
        if number is not None:
            return number
    elif kind in {"date", "datetime"}:
        moment = _date_text(value, kind, CSV_DATE_FORMATS[options.date_format])
        if moment is not None:
            return moment
    return escape_formula(_cell_text(value))[:_MAX_CELL]


def _encode(text: str, encoding: str) -> tuple[bytes, int]:
    """The file in its encoding; a character it cannot hold becomes ``?`` and is counted."""
    if encoding != "cp1252":
        return text.encode(encoding), 0
    missing = 0
    for char in set(text):
        try:
            char.encode("cp1252")
        except UnicodeEncodeError:
            missing += text.count(char)
    return text.encode("cp1252", errors="replace"), missing


def _render_import_csv(
    columns: Sequence[str], rows: Sequence[Mapping[str, Any]], options: CsvOptions
) -> tuple[bytes, int]:
    buffer = io.StringIO()
    writer = csv.writer(
        buffer, delimiter=options.delimiter, quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n"
    )
    if options.header:
        names = options.headers if options.headers is not None else columns
        writer.writerow([escape_formula(str(name)) for name in names])
    for row in rows:
        writer.writerow(
            [_import_cell(row.get(c), options.types.get(c), options, c) for c in columns]
        )
    return _encode(buffer.getvalue(), options.encoding)


def _render_pdf(
    columns: Sequence[str],
    rows: Sequence[Mapping[str, Any]],
    meta: ExportMeta,
    truncated: bool,
    types: Mapping[str, str],
) -> bytes:
    buffer = io.BytesIO()
    styles = getSampleStyleSheet()
    small = styles["BodyText"].clone("ty_small", fontSize=7, leading=8.5)
    document = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title=meta.title or meta.app_name,
        author="papaia Studio",
        invariant=1,
    )

    def para(value: Any, style: Any = small) -> Paragraph:
        # Paragraph parses a markup subset; everything is escaped as text.
        return Paragraph(xml_escape(escape_formula(_cell_text(value))[:_MAX_CELL]), style)

    story: list[Any] = [para(meta.title or meta.app_name, styles["Title"]), Spacer(1, 6 * mm)]
    for label, value in meta.items(len(rows), truncated):
        story.append(para(f"{label}: {value}", styles["BodyText"]))
    story.append(PageBreak())
    watermark = meta.watermark

    def footer(canvas: Any, doc: Any) -> None:
        if watermark:
            canvas.saveState()
            canvas.setFont("Helvetica", 6)
            canvas.setFillColor(colors.grey)
            canvas.drawString(doc.leftMargin, 6 * mm, watermark[:200])
            canvas.restoreState()

    def number_or_para(value: Any, kind: str | None) -> Paragraph:
        number = _typed_number(value, kind)
        return para(value) if number is None else Paragraph(number, small)

    data = [[para(c) for c in columns]] + [
        [number_or_para(row.get(c), types.get(c)) for c in columns] for row in rows
    ]
    if columns:
        width = document.width / len(columns)
        table = LongTable(data, colWidths=[width] * len(columns), repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        story.append(table)
    document.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()


@dataclass(frozen=True, slots=True)
class FormField:
    """One labelled value of a form section."""

    label: str
    value: str


@dataclass(frozen=True, slots=True)
class FormSection:
    """A heading with its fields."""

    heading: str
    fields: Sequence[FormField]


@dataclass(frozen=True, slots=True)
class FormPhoto:
    """A photo attachment printed after the sections (JPEG, metadata already removed)."""

    data: bytes
    width: int
    height: int


def render_form(
    *,
    sections: Sequence[FormSection],
    photos: Sequence[FormPhoto],
    meta: ExportMeta,
    filename: str,
) -> ExportDocument:
    """A4 portrait form report (S6): cover block, sections, photos, watermark.

    Used for inspection checklists, damage reports and acceptance records.
    The cover names app, version, generation time and the data class, so a
    printed copy still says how it must be handled. Every text is escaped;
    photos are scaled to the text width and at most half a page high.
    """
    buffer = io.BytesIO()
    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    label_style = body.clone("ty_form_label", fontName="Helvetica-Bold", fontSize=9, leading=11)
    value_style = body.clone("ty_form_value", fontSize=9, leading=11)
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=meta.title or meta.app_name,
        author="papaia Studio",
        invariant=1,
    )

    def para(value: Any, style: Any) -> Paragraph:
        return Paragraph(xml_escape(_cell_text(value)[:_MAX_CELL]), style)

    story: list[Any] = [para(meta.title or meta.app_name, styles["Title"])]
    cover = [
        ("App", meta.app_name),
        ("Version", meta.release),
        ("Generated at", meta.exported_at.astimezone(UTC).isoformat(timespec="seconds")),
        ("Data class", meta.data_class),
    ]
    if meta.description:
        cover.append(("Description", meta.description))
    cover.extend((str(k), str(v)) for k, v in sorted(meta.fields.items()))
    cover_rows = [(para(k, label_style), para(v, value_style)) for k, v in cover]
    story.append(_form_table(cover_rows, document.width))
    for section in sections:
        rows = [(para(f.label, label_style), para(f.value, value_style)) for f in section.fields]
        block: list[Any] = [Spacer(1, 5 * mm), para(section.heading, styles["Heading2"])]
        if rows:
            block.append(_form_table(rows, document.width))
        story.append(KeepTogether(block))
    for index, photo in enumerate(photos, start=1):
        scale = min(document.width / photo.width, (document.height / 2) / photo.height, 1.0)
        image = Image(
            io.BytesIO(photo.data), width=photo.width * scale, height=photo.height * scale
        )
        story.append(
            KeepTogether(
                [Spacer(1, 5 * mm), para(f"Photo {index}", label_style), Spacer(1, 2 * mm), image]
            )
        )
    watermark = meta.watermark

    def footer(canvas: Any, doc: Any) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 6)
        canvas.setFillColor(colors.grey)
        text = f"{meta.app_name} {meta.release} - {meta.data_class}"
        if watermark:
            text = f"{text} - {watermark}"
        canvas.drawString(doc.leftMargin, 8 * mm, text[:220])
        canvas.drawRightString(doc.leftMargin + doc.width, 8 * mm, str(doc.page))
        canvas.restoreState()

    document.build(story, onFirstPage=footer, onLaterPages=footer)
    return ExportDocument(filename, MEDIA_TYPES["pdf"], buffer.getvalue())


def _form_table(rows: Sequence[tuple[Paragraph, Paragraph]], width: float) -> LongTable:
    table = LongTable([list(r) for r in rows], colWidths=[width * 0.32, width * 0.68])
    table.setStyle(
        TableStyle(
            [
                ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.lightgrey),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    return table


def render(
    fmt: str,
    *,
    columns: Sequence[str],
    rows: Sequence[Mapping[str, Any]],
    meta: ExportMeta,
    filename: str,
    truncated: bool = False,
    csv_options: CsvOptions | None = None,
    types: Mapping[str, str] | None = None,
) -> ExportDocument:
    """Render ``rows`` (restricted to ``columns``) in ``fmt``.

    ``types`` names the declared kind of a column (``number`` …) for an export
    without ``csv_options``: its numbers are written as numbers, also when the
    store hands them over as text.
    """
    declared = types or {}
    if csv_options is not None:
        if fmt != "csv":
            raise ValueError("csv options belong to a csv export")
        content, replaced = _render_import_csv(columns, rows, csv_options)
        media_type = f"text/csv; charset={CSV_ENCODINGS[csv_options.encoding]}"
        return ExportDocument(filename, media_type, content, replaced)
    if fmt == "xlsx":
        content = _render_xlsx(columns, rows, meta, truncated, declared)
    elif fmt == "csv":
        content = _render_csv(columns, rows, declared)
    elif fmt == "pdf":
        content = _render_pdf(columns, rows, meta, truncated, declared)
    else:
        raise ValueError("unsupported export format")
    return ExportDocument(filename, MEDIA_TYPES[fmt], content)
