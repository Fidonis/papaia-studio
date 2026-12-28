"""Draws the test set of the document check from ``cases.py``.

Writes ``files/`` (photos and PDFs) and ``cases.json`` (the same cases for the
browser tests and the scoring script). The results are committed, so nobody
needs the fonts to run the tests. To draw them again:

    uv run --no-project --with pillow==13.0.0 --with reportlab==5.1.2 \
        python tests/document-check/make.py --font Arial.ttf --hand "Bradley Hand Bold.ttf"

``--check`` only compares ``cases.json`` with ``cases.py`` and needs no package.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

sys.path.insert(0, str(Path(__file__).parent))

from cases import CASES, LIMITS, Case

if TYPE_CHECKING:
    from PIL.Image import Image

HERE = Path(__file__).parent
FILES = HERE / "files"
WIDTH, HEIGHT = 1240, 1754
MARGIN = 90
SIZE = 27


def limits_json() -> str:
    """The made-up limits of the laboratory reports, as the scoring reads them."""
    return json.dumps(LIMITS, indent=2, ensure_ascii=False) + "\n"


def cases_json() -> str:
    """The cases as the browser tests read them."""
    entries = [{**asdict(c), "file": file_name(c)} for c in CASES]
    return json.dumps(entries, indent=2, ensure_ascii=False) + "\n"


def file_name(case: Case) -> str:
    """Name of the drawn document."""
    return f"{case.id}.{'jpg' if case.format == 'jpg' else 'pdf'}"


def _shown(case: Case) -> tuple[str, ...]:
    """What is drawn: the picture nobody can read shows the first case."""
    return CASES[0].pages if case.expected == "unreadable" else case.pages


def _columns(cells: list[str]) -> list[float]:
    """Left edge of every cell, the description being the widest."""
    if len(cells) == 4:  # noqa: PLR2004
        # Laboratory tables begin with a name and hold no item number.
        numbered = cells[0][:1].isdigit() or cells[0] in {"Pos", "Item", "[?]"}
        return [0, 0.09, 0.32, 0.8] if numbered else [0, 0.4, 0.58, 0.76]
    return [i / len(cells) for i in range(len(cells))]


def _draw(
    page: str, font_path: str, *, hand: bool, rnd: random.Random, star: str = "plain"
) -> Image:
    from PIL import Image, ImageDraw, ImageFont  # noqa: PLC0415 - only for drawing

    image = Image.new("L", (WIDTH, HEIGHT), 255)
    draw = ImageDraw.Draw(image)
    size = SIZE + 3 if hand else SIZE
    font = ImageFont.truetype(font_path, size)
    big = ImageFont.truetype(font_path, int(size * 1.5))
    tiny = ImageFont.truetype(font_path, int(size * 0.45))
    y = float(MARGIN)
    width = WIDTH - 2 * MARGIN

    def write(x: float, text: str, used: Any) -> None:
        if "*" in text and star != "plain":
            before, after = text.split("*", 1)
            end = x + draw.textlength(before, font=used)
            draw.text((x, y), before, font=used, fill=15)
            draw.text((end + 1, y + 2), "*", font=tiny, fill=60 if star == "small" else 110)
            if star == "smudged":
                draw.ellipse((end - 3, y - 4, end + 24, y + 17), outline=185, fill=205, width=3)
                draw.text((end + 1, y + 2), "*", font=tiny, fill=60)
            draw.text((end + 26, y), after, font=used, fill=15)
            return
        if not hand:
            draw.text((x, y), text, font=used, fill=15)
            return
        # Every word a little higher, lower, darker or further right than the last.
        for word in text.split(" "):
            draw.text((x, y + rnd.uniform(-4, 4)), word, font=used, fill=rnd.randint(30, 80))
            x += draw.textlength(word + " ", font=used) + rnd.uniform(-2, 5)

    for number, line in enumerate(page.split("\n")):
        cells = line.split(" | ")
        used = big if number < 2 and len(page.split("\n")) > 8 else font  # noqa: PLR2004
        if len(cells) > 1:
            for left, cell in zip(_columns(cells), cells, strict=True):
                write(MARGIN + left * width, cell.strip(), used)
            if not hand:
                draw.line((MARGIN, y + size + 9, WIDTH - MARGIN, y + size + 9), fill=150)
        else:
            write(MARGIN, line, used)
        y += size * (2.1 if used is big else 1.75)
    return image


def _look(image: Image, look: str, rnd: random.Random) -> Image:
    from PIL import Image, ImageDraw, ImageEnhance, ImageFilter  # noqa: PLC0415 - only for drawing

    if look == "skewed":
        turned = image.rotate(rnd.choice([-1, 1]) * rnd.uniform(4, 7), expand=True, fillcolor=120)
        w, h = turned.size
        lean = rnd.uniform(0.03, 0.06)
        corners = (0, 0, w * lean, h, w * (1 - lean), h, w, 0)
        return turned.transform((w, h), Image.Transform.QUAD, corners, Image.Resampling.BICUBIC)
    if look == "dark":
        shade = Image.linear_gradient("L").resize(image.size).point(lambda v: 60 + v // 3)
        return Image.composite(
            ImageEnhance.Brightness(image).enhance(0.38),
            ImageEnhance.Brightness(image).enhance(0.25),
            shade,
        )
    if look == "worn":
        out = image.point(lambda v: 95 + v * 135 // 255)
        draw = ImageDraw.Draw(out)
        for _ in range(7):
            x = rnd.randint(0, WIDTH)
            draw.line((x, 0, x + rnd.randint(-160, 160), HEIGHT), fill=205, width=rnd.randint(1, 4))
        draw.line((0, HEIGHT // 3, WIDTH, HEIGHT // 3 + 8), fill=170, width=5)
        x, y = rnd.randint(500, 800), rnd.randint(900, 1200)
        draw.ellipse((x, y, x + 260, y + 250), outline=180, width=12)
        return out
    if look == "blurred":
        return ImageEnhance.Contrast(image.filter(ImageFilter.GaussianBlur(26))).enhance(0.6)
    return image


def _vector_pdf(pages: tuple[str, ...], target: Path, *, small_star: bool) -> None:
    from reportlab.lib.pagesizes import A4  # noqa: PLC0415 - only for drawing
    from reportlab.pdfgen.canvas import Canvas  # noqa: PLC0415 - only for drawing

    width, height = A4
    # Helvetica without embedding it: business programs do the same.
    canvas = Canvas(str(target), pagesize=A4, invariant=1, pageCompression=1)
    for page in pages:
        y = height - 50
        for number, line in enumerate(page.split("\n")):
            large = number < 2 and len(page.split("\n")) > 8  # noqa: PLR2004
            canvas.setFont("Helvetica-Bold" if large else "Helvetica", 15 if large else 10)
            cells = line.split(" | ")
            for left, cell in zip(_columns(cells) if len(cells) > 1 else [0], cells, strict=True):
                x, text = 45 + left * (width - 90), cell.strip()
                if small_star and "*" in text:
                    text = text.removesuffix("*")
                    canvas.drawString(x, y, text)
                    x, text = x + canvas.stringWidth(text) + 0.5, "*"
                    canvas.setFont("Helvetica", 5)
                    canvas.drawString(x, y + 4, text)
                    canvas.setFont("Helvetica", 10)
                    continue
                canvas.drawString(x, y, text)
            y -= 24 if large else 18
        canvas.showPage()
    canvas.save()


def make(font: str, hand: str, only: list[str]) -> None:
    """Draw every case, or those named in ``only``."""
    FILES.mkdir(exist_ok=True)
    for case in CASES:
        if only and case.id not in only:
            continue
        target = FILES / file_name(case)
        if case.format == "pdf":
            _vector_pdf(_shown(case), target, small_star=case.star == "small")
            continue
        rnd = random.Random(case.id)  # noqa: S311 - drawing, not security
        by_hand = case.look == "hand"
        images = [
            _look(
                _draw(p, hand if by_hand else font, hand=by_hand, rnd=rnd, star=case.star),
                case.look,
                rnd,
            )
            for p in _shown(case)
        ]
        if case.format == "jpg":
            images[0].save(target, "JPEG", quality=55, optimize=True)
        else:
            images[0].save(
                target, "PDF", save_all=True, append_images=images[1:], resolution=150, quality=55
            )


def main() -> int:
    """Command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--font", default="Arial.ttf")
    parser.add_argument("--hand", default="Bradley Hand Bold.ttf")
    parser.add_argument("--only", nargs="*", default=[], help="ids of the cases to draw")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    target, limits = HERE / "cases.json", HERE / "limits.json"
    if args.check:
        missing = [c.id for c in CASES if not (FILES / file_name(c)).exists()]
        written = target.read_text("utf-8"), limits.read_text("utf-8")
        if missing or written != (cases_json(), limits_json()):
            print(f"cases.json or files/ is outdated (missing: {missing}); run make.py")
            return 1
        return 0
    make(args.font, args.hand, args.only)
    target.write_text(cases_json(), encoding="utf-8")
    limits.write_text(limits_json(), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
