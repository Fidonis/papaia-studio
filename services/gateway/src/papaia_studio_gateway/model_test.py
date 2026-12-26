"""Testing a model of the catalog for an administrator (ADR-0106).

The test answers one question before people rely on a model: does this address
answer, with this key, for this model, and does it really read a picture and
answer in the form that reading documents needs (ADR-0103)?

It is no way to reach an address the catalog does not hold:

* it takes an alias and the id of one of its backends, never an address, a
  model name or a key, and looks both up in the policy bundle, which carries
  only what is in force. A model that waits for a second person is not there;
* the operator's host allowlist, the class of the route in the platform
  catalog and the locations the preset allows apply as for a call of an app;
* what goes out is fixed: a short question, the picture shipped with the
  gateway, or a tone for the speech model. All of it is made up and public.

What comes back is one word of a closed list and the time it took. The answer
of the address, its error texts and the key stay in the gateway.

``model_test.jpg`` was drawn for this purpose with the font shipped with Pillow.
"""

from __future__ import annotations

import asyncio
import logging
import math
import struct
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from importlib import resources
from typing import Any, Final, Literal

from papaia_studio_core.classes import DataClass
from papaia_studio_core.model_routes import PlatformRoutes
from papaia_studio_core.policy import route_llm
from papaia_studio_core.presets import Preset
from papaia_studio_gateway.allowlist import OutboundHostPolicy, OutboundRefusedError
from papaia_studio_gateway.controlplane import LlmBackendConfig, backend_entry
from papaia_studio_gateway.documents import (
    DocumentAnswerError,
    DocumentField,
    DocumentSettings,
    Page,
    answer_schema,
    document_messages,
    image_tokens,
    parse_answer,
)
from papaia_studio_gateway.llm import (
    BackendStatusError,
    BackendTimeoutError,
    BackendUnreachableError,
    GatewayRefusalError,
    LlmBackendError,
    LlmProxy,
)
from papaia_studio_gateway.secrets import SecretResolutionError
from papaia_studio_gateway.speech import Recording, SpeechSettings

__all__ = ["ModelTester", "Outcome", "TestResult"]

_LOG = logging.getLogger("papaia_studio.gateway.model_test")

#: Everything the test can say. The console has a sentence for each.
Outcome = Literal[
    "works",
    # Nothing was sent.
    "address_not_allowed",
    "location_not_allowed",
    "route_closed",
    "key_missing",
    # The address did not answer, or not as a model does.
    "not_reachable",
    "too_slow",
    "failing",
    "no_model_service",
    # The address refused.
    "key_refused",
    "model_not_allowed",
    "model_unknown",
    "class_refused",
    # It answers, and reading documents or speech would still fail.
    "no_images",
    "wrong_form",
    "picture_not_read",
    "no_speech",
]
#: What was asked: a short question, the picture, a recording.
Step = Literal["question", "picture", "speech"]

#: What the picture says next to "Number:".
PICTURE_NUMBER: Final = "48271"
_PICTURE_SIZE: Final = (640, 320)
_FIELD: Final = DocumentField(name="number", label="Number", type="text")
_QUESTION: Final = {"role": "user", "content": "Answer with the word OK."}
_QUESTION_TOKENS: Final = 16
#: The content is made up, so the test claims the lowest class.
_CLASS: Final = DataClass.PUBLIC

_UNAUTHORIZED: Final = 401
_FORBIDDEN: Final = 403
_TOO_MANY: Final = 429
_SERVER_ERROR: Final = 500


@dataclass(frozen=True, slots=True)
class TestResult:
    """Outcome, the step it came from and the time all steps took."""

    #: Not a test case, whatever its name suggests to the test runner.
    __test__ = False

    outcome: Outcome
    step: Step | None
    seconds: float

    def to_json(self) -> dict[str, Any]:
        """Wire form."""
        return {"outcome": self.outcome, "step": self.step, "seconds": round(self.seconds, 1)}


def _tone() -> Recording:
    """Half a second of a quiet tone: enough for a recogniser to accept, no voice."""
    rate, count = 16_000, 8_000
    data = b"".join(
        struct.pack("<h", int(3_000 * math.sin(2 * math.pi * 440 * n / rate))) for n in range(count)
    )
    head = struct.pack(
        "<4sI4s4sIHHIIHH",
        b"RIFF",
        36 + len(data),
        b"WAVE",
        b"fmt ",
        16,
        1,
        1,
        rate,
        rate * 2,
        2,
        16,
    )
    wav = head + struct.pack("<4sI", b"data", len(data)) + data
    return Recording(wav, "wav", count / rate)


#: What a failure without a status says by itself.
_WORDS: Final[tuple[tuple[type[Exception], Outcome], ...]] = (
    (SecretResolutionError, "key_missing"),
    (GatewayRefusalError, "class_refused"),
    (BackendUnreachableError, "not_reachable"),
    (BackendTimeoutError, "too_slow"),
)


def _refusal(exc: BackendStatusError) -> Outcome | None:
    """What a failure status says by itself; ``None`` when the step decides."""
    if exc.code == "key_model_access_denied":
        return "model_not_allowed"
    if exc.code == "model_not_found":
        return "model_unknown"
    if exc.status in {_UNAUTHORIZED, _FORBIDDEN}:
        return "key_refused"
    return "failing" if exc.status == _TOO_MANY else None


class ModelTester:
    """Runs the fixed requests against one backend in force."""

    def __init__(
        self,
        llm: LlmProxy,
        outbound: OutboundHostPolicy,
        *,
        documents: DocumentSettings,
        speech: SpeechSettings,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._llm = llm
        self._outbound = outbound
        self._documents = documents
        self._speech = speech
        self._clock = clock

    def refused(
        self, backend: LlmBackendConfig, preset: Preset, routes: PlatformRoutes | None
    ) -> Outcome | None:
        """Why no request may go to ``backend``: the checks of an app's call."""
        try:
            self._outbound.check_url(str(backend.base_url))
        except OutboundRefusedError:
            return "address_not_allowed"
        entry = backend_entry(backend.id, backend, routes)
        if entry.closed:
            return "route_closed"
        if route_llm([entry], _CLASS, preset).model is None:
            return "location_not_allowed"
        return None

    async def run(self, alias: str, backend: LlmBackendConfig) -> TestResult:
        """Ask the question, then show the picture when the backend is marked for it."""
        started = self._clock()
        step: Step = "speech" if alias == self._speech.model else "question"
        outcome: Outcome = "works"
        try:
            # One limit for everything: the console waits no longer for a document.
            async with asyncio.timeout(self._documents.timeout):
                if step == "speech":
                    outcome = await self._step(backend, self._listen, "no_speech")
                else:
                    outcome = await self._step(backend, self._ask, "no_model_service")
                    if outcome == "works" and backend.images:
                        step = "picture"
                        outcome = await self._step(backend, self._look, "no_images")
        except TimeoutError:
            outcome = "too_slow"
        return TestResult(outcome, step, self._clock() - started)

    async def _step(
        self,
        backend: LlmBackendConfig,
        send: Callable[[LlmBackendConfig], Awaitable[Outcome]],
        otherwise: Outcome,
    ) -> Outcome:
        """The outcome of one request; ``otherwise`` for a refusal that names no reason."""
        try:
            return await send(backend)
        except BackendStatusError as exc:
            _LOG.info("model test: status %d", exc.status)
            return _refusal(exc) or await self._unexplained(backend, exc.status, otherwise)
        except (LlmBackendError, SecretResolutionError) as exc:
            return next((word for kind, word in _WORDS if isinstance(exc, kind)), otherwise)

    async def _unexplained(
        self, backend: LlmBackendConfig, status: int, otherwise: Outcome
    ) -> Outcome:
        """A failure status without a known code: ask which models there are."""
        listed = await self._llm.listed_models(backend)
        if listed is not None and backend.model not in listed:
            return "model_unknown"
        # A backend that answered the question and fails at the picture cannot
        # take pictures, whatever status it uses for that.
        if status >= _SERVER_ERROR and otherwise == "no_model_service":
            return "failing"
        return otherwise

    async def _ask(self, backend: LlmBackendConfig) -> Outcome:
        await self._llm.chat(
            backend,
            alias=backend.id,
            data_class=_CLASS,
            system_prompts=(),
            messages=[_QUESTION],
            opts={"max_tokens": _QUESTION_TOKENS},
        )
        return "works"

    async def _look(self, backend: LlmBackendConfig) -> Outcome:
        """The request of ``document.read`` with the shipped picture and one field."""
        data = resources.files("papaia_studio_gateway").joinpath("model_test.jpg").read_bytes()
        pages = [Page(data, *_PICTURE_SIZE)]
        answer, _ = await self._llm.read_document(
            backend,
            data_class=_CLASS,
            messages=document_messages(pages, [_FIELD], []),
            schema=answer_schema([_FIELD], [], page_count=1),
            image_tokens=image_tokens(pages),
            max_tokens=self._documents.max_tokens,
            max_seconds=self._documents.timeout,
        )
        if answer is None:
            return "wrong_form"
        try:
            reading = parse_answer(answer, [_FIELD])
        except DocumentAnswerError:
            return "wrong_form"
        # Some models answer although they never got the picture: only one that
        # names the printed number has seen it.
        value = reading.fields[_FIELD.name].value
        return "works" if PICTURE_NUMBER in str(value) else "picture_not_read"

    async def _listen(self, backend: LlmBackendConfig) -> Outcome:
        await self._llm.transcribe(
            backend,
            data_class=_CLASS,
            recording=_tone(),
            language="en",
            max_seconds=self._speech.timeout,
        )
        return "works"
