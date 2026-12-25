"""A stand-in for a chat completions endpoint that reads images.

It cannot read. It recognises the pages of the test set by their picture and
answers with the text and values from ``cases.py``, in the form the gateway asks
for. It proves the way through shell, gateway and app. **Its results say nothing
about how well any model reads.**

    uv run --package papaia-studio-gateway python tests/document-check/stub.py --port 8099

``--pages <folder>`` adds the drawn pages of the PDFs (``render.mjs``). An
unknown picture gets the pages of ``--unknown`` (default ``01-de-paint``).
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


def _thumb(data: bytes) -> list[int]:
    with Image.open(io.BytesIO(data)) as image:
        return list(image.convert("L").resize(_SIZE, Image.Resampling.BOX).tobytes())


def _distance(a: list[int], b: list[int]) -> float:
    return sum((x - y) ** 2 for x, y in zip(a, b, strict=True)) / len(a)


class Stub:
    """Knows the pictures of the test set."""

    def __init__(self, pages: Path | None = None, unknown: str = "01-de-paint") -> None:
        self.cases = {c.id: c for c in CASES}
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

    def answer(self, request: dict[str, Any]) -> dict[str, Any]:
        """The chat completion for one ``document.read`` request."""
        rules, order = request["messages"]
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
            "usage": {"prompt_tokens": 1000 * len(images), "completion_tokens": 300},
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
