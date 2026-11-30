"""Run the golden cases against a real model and report (optionally re-record) the answers.

Usage (from the repository root)::

    PAPAIA_STUDIO_BUILDER_EVAL_URL=http://localhost:4000/v1/chat/completions \\
    PAPAIA_STUDIO_BUILDER_EVAL_MODEL=builder \\
    uv run --package papaia-studio-gateway \\
        python services/gateway/tests/builder_eval/record.py [--write] [case-id ...]

``PAPAIA_STUDIO_BUILDER_EVAL_API_KEY`` is sent as a bearer token when set.
Without ``--write`` the cases are only scored: generic checks (schema-valid,
allowed sources, derived manifest, governance), repair rounds, notes and
latency. With ``--write`` the raw answers of passing runs replace the
recorded ``responses`` of each case; review the diff before committing,
because the recordings then gate every change.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).parents[1]))

from builder_eval.harness import CASES, generic_problems, load_case, run_case  # noqa: E402

from papaia_studio_gateway.builder import Backend, BuilderSettings  # noqa: E402


class _Recorder(httpx.AsyncBaseTransport):
    """Passes requests on and keeps the assistant texts."""

    def __init__(self) -> None:
        self._inner = httpx.AsyncHTTPTransport()
        self.answers: list[str] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await self._inner.handle_async_request(request)
        await response.aread()
        if response.status_code == 200:  # noqa: PLR2004
            with contextlib.suppress(ValueError, KeyError, IndexError, TypeError):
                self.answers.append(str(response.json()["choices"][0]["message"]["content"]))
        return response


async def _main(write: bool, only: set[str]) -> int:
    url = os.environ.get("PAPAIA_STUDIO_BUILDER_EVAL_URL")
    if not url:
        print("Set PAPAIA_STUDIO_BUILDER_EVAL_URL to a chat completions endpoint.")
        return 2
    backend = Backend(
        url,
        os.environ.get("PAPAIA_STUDIO_BUILDER_EVAL_MODEL", "builder"),
        os.environ.get("PAPAIA_STUDIO_BUILDER_EVAL_API_KEY") or None,
        "eval",
    )
    settings = BuilderSettings(url=url, timeout=300.0)
    failures = 0
    for path in CASES:
        case: dict[str, Any] = load_case(path)
        if only and case["id"] not in only:
            continue
        recorder = _Recorder()
        started = time.monotonic()
        async with httpx.AsyncClient(transport=recorder) as http:
            run = await run_case(case, http=http, backend=backend, settings=settings)
        elapsed = time.monotonic() - started
        problems = generic_problems(run)
        rounds = run.outcome.repair_rounds if run.outcome else "-"
        notes = len(run.outcome.notes) if run.outcome else "-"
        status = "ok" if not problems else "FAIL " + "; ".join(problems)
        print(f"{case['id']:<40} {elapsed:6.1f}s repairs={rounds} notes={notes} {status}")
        failures += bool(problems)
        if write and not problems:
            case["responses"] = recorder.answers
            path.write_text(json.dumps(case, indent=2, ensure_ascii=False) + "\n", "utf-8")
    print(f"{failures} failing case(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--write", action="store_true", help="re-record passing answers")
    parser.add_argument("cases", nargs="*", help="case ids (default: all)")
    args = parser.parse_args()
    sys.exit(asyncio.run(_main(args.write, set(args.cases))))
