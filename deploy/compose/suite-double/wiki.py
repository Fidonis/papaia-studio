"""Stand-in for the wiki of the template "Help at the terminal" (ADR-0115).

An MCP server (streamable HTTP, stateless) with one tool, ``answer_question``
(``wiki-tools.json``), for the suite demo overlay (docker-compose.suite-demo.yml).
It knows a few made-up answers, each with the made-up pages it is taken from.
A question that contains none of their words gets an empty answer: the wiki
says nothing about it, and the app offers to pass the question on.

It takes only tokens of the gateway's STS for its audience (``auth_mode:
gateway_sts``), on behalf of an app. It understands nothing. Test use only.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any

import httpx
import jwt
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Route

logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
log = logging.getLogger("wiki-stub")

HERE = Path(__file__).resolve().parent
TOOLS: list[dict[str, Any]] = json.loads((HERE / "wiki-tools.json").read_text(encoding="utf-8"))
ISSUER = os.environ["WIKI_GATEWAY_ISSUER"]
JWKS_URL = os.environ.get("WIKI_GATEWAY_JWKS_URL", "http://gateway:8080/.well-known/jwks.json")
AUDIENCE = os.environ.get("WIKI_AUDIENCE", "wiki-stub")
PORT = int(os.environ.get("WIKI_PORT", "8091"))
JWKS_REFRESH = 10.0
PAGES = "https://wiki.example.org/"

#: Made-up answers: the words that find one, the answer and its pages.
ANSWERS: list[tuple[tuple[str, ...], str, list[str]]] = [
    (
        ("wagung", "wiegen", "waage", "weighing", "weigh"),
        "Fahren Sie langsam auf die Waage und warten Sie, bis die Ampel grün zeigt. "
        "Halten Sie Ihre Karte an das Terminal und wählen Sie „Wägung buchen“. "
        "Der Wiegeschein wird gedruckt, sobald das Gewicht stillsteht.\n\n"
        "Bei einer Leerfahrt wählen Sie „Tara“ statt „Wägung buchen“.",
        ["Waage: Wägung buchen", "Waage: Tara und Leerfahrt"],
    ),
    (
        ("tor", "tur", "halle", "door", "gate"),
        "Ein Tor, das nicht schließt, melden Sie mit „Störung melden“ am Terminal neben dem Tor. "
        "Bis die Haustechnik kommt, sperren Sie den Bereich mit dem gelben Band ab.",
        ["Haustechnik: Störungen melden", "Halle 2: Tore und Notöffnung"],
    ),
    (
        ("gefahrgut", "un nummer", "dangerous"),
        "Gefahrgut nehmen nur Personen mit Gefahrgutschulung an. "
        "Prüfen Sie Lieferschein und Kennzeichnung und stellen Sie die Ware "
        "in den Gefahrgutbereich B.",
        ["Wareneingang: Gefahrgut annehmen"],
    ),
    (
        ("anlieferung", "anliefern", "zeitfenster", "delivery", "deliveries"),
        "Anlieferungen nehmen wir montags bis freitags von 6 bis 14 Uhr an Tor 3 an. "
        "Außerhalb dieser Zeit gilt nur ein vorher gebuchtes Zeitfenster.",
        ["Wareneingang: Zeiten und Tore"],
    ),
]


def _folded(text: str) -> str:
    """Lower case without accents and punctuation, so that „Wägung“ finds "wagung"."""
    plain = unicodedata.normalize("NFKD", text.casefold())
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    return " " + " ".join("".join(c if c.isalnum() else " " for c in plain).split()) + " "


def answer(question: str) -> dict[str, Any]:
    """The made-up answer whose words the question holds, else an empty one."""
    folded = _folded(question)
    for words, text, pages in ANSWERS:
        # A word of the answer begins a word of the question: "tor" finds "Tore".
        if any(f" {w}" in folded for w in words):
            sources = [{"title": p, "url": PAGES + p.replace(" ", "_")} for p in pages]
            return {"answer": text, "sources": sources}
    return {"answer": "", "sources": []}


_keys: dict[str, Any] = {}
_fetched = 0.0


async def _key(kid: str) -> Any | None:
    global _fetched  # noqa: PLW0603 - tiny stub
    if kid not in _keys and time.monotonic() - _fetched > JWKS_REFRESH:
        async with httpx.AsyncClient(timeout=5.0, trust_env=False) as client:
            document = (await client.get(JWKS_URL)).json()
        _keys.clear()
        _keys.update(
            {
                str(k["kid"]): jwt.PyJWK.from_dict(k).key
                for k in document.get("keys", [])
                if "kid" in k and k.get("use", "sig") == "sig"
            }
        )
        _fetched = time.monotonic()
    return _keys.get(kid)


async def _accepted(token: str) -> bool:
    """A bearer token of the gateway's STS for this audience, on behalf of an app."""
    try:
        header = jwt.get_unverified_header(token)
        key = await _key(str(header.get("kid")))
        if key is None or header.get("typ") != "JWT":
            return False
        claims: dict[str, Any] = jwt.decode(
            token,
            key=key,
            algorithms=["ES256"],
            issuer=ISSUER,
            audience=AUDIENCE,
            options={"require": ["iss", "exp", "iat", "aud"]},
            leeway=10,
        )
    except (jwt.PyJWTError, httpx.HTTPError, ValueError):
        return False
    actor = claims.get("act")
    return isinstance(actor, dict) and str(actor.get("sub", "")).startswith("app:")


def _error(request_id: Any, code: int, message: str) -> Response:
    return JSONResponse(
        {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}
    )


async def mcp(request: Request) -> Response:
    if request.method != "POST":
        return PlainTextResponse("stateless server: POST only\n", status_code=405)
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not await _accepted(token.strip()):
        return PlainTextResponse("invalid token\n", status_code=401)
    message = await request.json()
    request_id = message.get("id")
    if request_id is None:
        return Response(status_code=202)
    method, params = message.get("method"), message.get("params") or {}
    if method == "initialize":
        result: dict[str, Any] = {
            "protocolVersion": params.get("protocolVersion", "2025-06-18"),
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "wiki-stub", "version": "0.1.0"},
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        if params.get("name") != "answer_question":
            return _error(request_id, -32602, "unknown tool")
        question = str((params.get("arguments") or {}).get("question", ""))[:1000]
        structured = answer(question)
        # Whether it found something, never the question.
        log.info(json.dumps({"event": "tool_call", "found": bool(structured["answer"])}))
        result = {
            "content": [{"type": "text", "text": json.dumps(structured, ensure_ascii=False)}],
            "structuredContent": structured,
            "isError": False,
        }
    else:
        return _error(request_id, -32601, "method not found")
    return JSONResponse({"jsonrpc": "2.0", "id": request_id, "result": result})


async def healthz(_: Request) -> Response:
    return PlainTextResponse("ok")


app = Starlette(
    routes=[
        Route("/mcp", mcp, methods=["GET", "POST", "DELETE"]),
        Route("/healthz", healthz, methods=["GET"]),
    ]
)

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="warning")  # noqa: S104 - container port
