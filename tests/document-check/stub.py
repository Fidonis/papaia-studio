"""A stand-in for a chat completions endpoint that reads images.

It cannot read. It recognises the pages of the test set by their picture and
answers with the text and values from ``cases.py``, in the form the gateway asks
for. It proves the way through shell, gateway and app. **Its results say nothing
about how well any model reads.**

    uv run --package papaia-studio-gateway python tests/document-check/stub.py --port 8099

``--pages <folder>`` adds the drawn pages of the PDFs (``render.mjs``). An
unknown picture gets the pages of ``--unknown`` (default ``01-de-paint``).

A dictated text (a request without pictures, ``documents.read`` with ``text``)
is looked up in ``dictations.json``: a known text gets its fields, any other
text only the field ``note``, with the whole text, and nothing else.
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

from cases import CASES, Case
from PIL import Image, ImageStat

HERE = Path(__file__).parent
_SIZE = (48, 68)
#: Columns of the template "Check a delivery note" and what they are called in the test set.
_TEMPLATE = {
    "note_no": "delivery_note_no",
    "supplier": "sender",
    "delivered_on": "delivery_date",
    "weight": "weight_kg",
}
_FIELD = re.compile(r'^- "([a-z][a-z0-9_]*)": ', re.MULTILINE)
#: The quoted text of a request for a dictated text: the last line after "Text:".
_TEXT = re.compile(r"^Text:\n(.+)\Z", re.MULTILINE | re.DOTALL)


def _folded(text: str) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", text.casefold()).split())


def _dictations() -> dict[str, dict[str, Any]]:
    """The fields of every known dictation, by its folded text."""
    entries = json.loads((HERE / "dictations.json").read_text("utf-8"))
    return {_folded(e["text"]): e["fields"] for e in entries if e["fields"] is not None}


def _thumb(data: bytes) -> list[int]:
    with Image.open(io.BytesIO(data)) as image:
        return list(image.convert("L").resize(_SIZE, Image.Resampling.BOX).tobytes())


def _distance(a: list[int], b: list[int]) -> float:
    return sum((x - y) ** 2 for x, y in zip(a, b, strict=True)) / len(a)


class Stub:
    """Knows the pictures of the test set."""

    def __init__(self, pages: Path | None = None, unknown: str = "01-de-paint") -> None:
        self.cases = {c.id: c for c in CASES}
        self.dictations = _dictations()
        self.unknown = unknown
        self.known: list[tuple[str, int, list[int]]] = []
        for case in CASES:
            for number in range(1, len(case.pages) + 1):
                drawn = pages / f"{case.id}-{number}.jpg" if pages is not None else None
                photo = HERE / "files" / f"{case.id}.jpg"
                source = drawn if drawn is not None and drawn.exists() else photo
                if source.exists():
                    self.known.append((case.id, number, _thumb(source.read_bytes())))

    def recognise(self, data: bytes) -> tuple[Case, int]:
        """The case and page a picture shows."""
        thumb = _thumb(data)
        best = min(self.known, key=lambda k: _distance(k[2], thumb))
        with Image.open(io.BytesIO(data)) as image:
            contrast = ImageStat.Stat(image.convert("L")).stddev[0]
        # A picture that is far from every page of the set is not guessed.
        if _distance(best[2], thumb) > max(40.0, contrast * 2):
            return self.cases[self.unknown], 1
        return self.cases[best[0]], best[1]

    def fill(self, order: str, rules: str) -> dict[str, Any]:
        """The answer to a dictated text: the fields of a known one, else only the note."""
        quoted = _TEXT.search(order)
        said = str(json.loads(quoted.group(1))) if quoted is not None else ""
        names = _FIELD.findall(order)
        known = self.dictations.get(_folded(said))
        if known is None:
            known = {"note": said} if said else {}
        content: dict[str, Any] = {"fields": {name: known.get(name) for name in names}}
        for check in ("dangerous_goods", "hazardous_waste"):
            if f'- "{check}":' in rules:
                content[check] = "unclear"
        return content

    def answer(self, request: dict[str, Any]) -> dict[str, Any]:
        """The chat completion for one ``document.read`` request."""
        rules, order = request["messages"]
        if isinstance(order["content"], str):
            return self._completion(request, self.fill(order["content"], rules["content"]), 0)
        text, *images = order["content"]
        shown = [
            self.recognise(base64.b64decode(i["image_url"]["url"].split(",", 1)[1])) for i in images
        ]
        pages = [case.pages[page - 1] for case, page in shown]
        truth = shown[0][0].fields
        content: dict[str, Any] = {
            "pages": pages,
            "complete": "[?]" not in "".join(pages),
            "fields": {
                name: truth.get(name, truth.get(_TEMPLATE.get(name, "")))
                for name in _FIELD.findall(text["text"])
            },
        }
        for check in ("dangerous_goods", "hazardous_waste"):
            if f'- "{check}":' in rules["content"]:
                content[check] = "yes" if shown[0][0].dangerous else "no"
        return self._completion(request, content, len(images))

    @staticmethod
    def _completion(
        request: dict[str, Any], content: dict[str, Any], images: int
    ) -> dict[str, Any]:
        return {
            "object": "chat.completion",
            "model": request["model"],
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {
                        "role": "assistant",
                        "content": json.dumps(content, ensure_ascii=False),
                    },
                }
            ],
            "usage": {"prompt_tokens": 1000 * max(images, 1), "completion_tokens": 300},
        }


def serve(stub: Stub, host: str = "127.0.0.1", port: int = 0) -> ThreadingHTTPServer:
    """A server for ``stub``; the caller runs ``serve_forever``."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            if not self.path.endswith("/chat/completions"):
                self.send_error(404)
                return
            answer = json.dumps(stub.answer(json.loads(body))).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, format: str, *args: Any) -> None:
            """Quiet: requests hold documents."""

    return ThreadingHTTPServer((host, port), Handler)


def main() -> None:
    """Command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument("--pages", type=Path)
    parser.add_argument("--unknown", default="01-de-paint", choices=[c.id for c in CASES])
    args = parser.parse_args()
    server = serve(Stub(args.pages, args.unknown), args.host, args.port)
    print(f"stand-in on http://{args.host}:{server.server_port}/v1 (reads nothing, see --help)")
    server.serve_forever()


if __name__ == "__main__":
    main()
