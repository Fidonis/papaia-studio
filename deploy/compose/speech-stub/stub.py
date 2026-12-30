"""Speech backend stand-in of the speech test overlay (docker-compose.speech-test.yml).

It answers ``POST /v1/audio/transcriptions`` the way a real backend does
(docs/guides/voice.md), but it recognises **nothing**: the text does not come
from what was spoken. It is chosen by fixed rules, so that a test or a person
trying a voice app gets the same answer every time:

1. A recording that contains ``speech-stub:<text>`` followed by a NUL byte is
   answered with that text. Tests put the marker into a WAV file.
2. With ``SPEECH_STUB_TEXTS_FILE`` (the suite demo overlay), every other
   recording gets the next text of that language from the file, in turn: a
   JSON list of ``{"language", "text"}``, such as the dictations of the
   document check that its model stand-in knows.
3. Otherwise every recording is answered with one sentence per language
   (``SPEECH_STUB_TEXT_DE``, ``SPEECH_STUB_TEXT_EN``; default: the built-in
   command that lists what an app understands).

Requests without the class header of the gateway, with an unknown model or
without a recording are refused, as a misconfigured gateway should be noticed.
Recordings are neither stored nor logged. Test use only.
"""

from __future__ import annotations

import itertools
import json
import os
import re
from collections.abc import Iterator
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.datastructures import UploadFile
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Route

MODEL = "speech-stub"
CLASS_HEADER = "x-papaia-data-class"
PORT = int(os.environ.get("SPEECH_STUB_PORT", "8090"))
TEXTS = {
    "de": os.environ.get("SPEECH_STUB_TEXT_DE") or "Hilfe",
    "en": os.environ.get("SPEECH_STUB_TEXT_EN") or "Help",
}
MARKER = re.compile(rb"speech-stub:([^\x00]{1,500})\x00")


def _turns(path: str) -> dict[str, Iterator[str]]:
    """The texts of the file, per language, each taken in turn and again from the start."""
    if not path:
        return {}
    entries = json.loads(Path(path).read_text(encoding="utf-8"))
    by_language: dict[str, list[str]] = {}
    for entry in entries:
        by_language.setdefault(str(entry["language"]), []).append(str(entry["text"])[:500])
    return {language: itertools.cycle(texts) for language, texts in by_language.items()}


TURNS = _turns(os.environ.get("SPEECH_STUB_TEXTS_FILE", ""))
#: The gateway accepts at most 10 MiB (PAPAIA_STUDIO_SPEECH_MAX_BYTES).
MAX_BYTES = 10 * 1024 * 1024


def answer(recording: bytes, language: str) -> str:
    """The text for ``recording``: its marker, the next text of the file, or the sentence."""
    marked = MARKER.search(recording)
    if marked is not None:
        return marked.group(1).decode("utf-8", errors="replace")
    turn = TURNS.get(language)
    if turn is not None:
        return next(turn)
    return TEXTS.get(language, TEXTS["en"])


def _refused(status: int, message: str) -> Response:
    return JSONResponse({"error": {"message": message}}, status_code=status)


async def transcriptions(request: Request) -> Response:
    if not request.headers.get(CLASS_HEADER):
        return _refused(400, f"{CLASS_HEADER} is missing")
    async with request.form(max_files=1, max_fields=8) as form:
        upload = form.get("file")
        if not isinstance(upload, UploadFile):
            return _refused(400, "file is missing")
        if form.get("model") != MODEL:
            return _refused(404, "unknown model")
        recording = await upload.read(MAX_BYTES + 1)
        language = str(form.get("language") or "en")
    if not recording or len(recording) > MAX_BYTES:
        return _refused(400, "recording is empty or too large")
    return JSONResponse({"text": answer(recording, language)})


async def healthz(_: Request) -> Response:
    return PlainTextResponse("ok")


app = Starlette(
    routes=[
        Route("/v1/audio/transcriptions", transcriptions, methods=["POST"]),
        Route("/healthz", healthz, methods=["GET"]),
    ]
)

if __name__ == "__main__":
    uvicorn.run(
        app,
        host="0.0.0.0",  # noqa: S104 - container port
        port=PORT,
        log_level="warning",
    )
