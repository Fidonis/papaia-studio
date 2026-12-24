"""Speech recognition behind the shell's recording dialog (ADR-0090, ``POST /gw/v1/speech``).

The recogniser is a fake HTTP backend. The tests prove three things: every
refusal reaches the person with its own reason and sends nothing to the
backend; the class of the call and the label of the frame follow the media
permission; neither the recording nor the text appears in a log line, an
error, an audit or decision record, or a database table.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import struct
import traceback
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from gateway_testkit import (
    APP_ID,
    ISSUER,
    PSEUDONYM_KEY,
    PUBLIC_URL,
    RELEASE_ID,
    SESSION_KEY,
    SLUG,
    TENANT,
    FakeControlPlane,
    Harness,
    build_harness,
    default_identity,
    manifest_dict,
    release_doc,
    without_llm,
)
from papaia_kit.catalog import ServicesReader
from psycopg import sql
from psycopg_pool import AsyncConnectionPool
from test_platform_halt import write_halt
from test_postgres import database, pool  # noqa: F401 - shared fixtures

from papaia_studio_core.classes import DataClass
from papaia_studio_core.observability import JsonFormatter, TextFormatter
from papaia_studio_gateway.config import ConfigError, load_settings
from papaia_studio_gateway.decisions import PostgresDecisionLog
from papaia_studio_gateway.frames import PostgresFrameStore
from papaia_studio_gateway.llm import (
    DATA_CLASS_HEADER,
    MAX_TRANSCRIPT_CHARS,
    SPEECH_TOKENS_PER_SECOND,
    PostgresBudgetLedger,
)
from papaia_studio_gateway.messages import GATEWAY_MESSAGES
from papaia_studio_gateway.model_routes import ModelRoutes
from papaia_studio_gateway.platform_audit import MemoryAuditRecorder, PostgresAuditRecorder
from papaia_studio_gateway.ratelimit import BucketSpec
from papaia_studio_gateway.rpc import IfcSettings
from papaia_studio_gateway.sessions import KioskInfo
from papaia_studio_gateway.speech import (
    MAX_SECONDS,
    RecordingError,
    RecordingTooLongError,
    SpeechBusyError,
    SpeechSettings,
    SpeechSlots,
    Transcript,
    inspect_recording,
    speech_language,
)
from papaia_studio_gateway.volume import Anomaly, VolumeSettings
from papaia_studio_gateway.web import CSRF_HEADER

ASR = "https://asr-local.example.com/v1/audio/transcriptions"
SPOKEN = "CANARY-said offene Bestellungen zeigen"
AUDIO_MARK = b"CANARY-audio-bytes"
SETTINGS = SpeechSettings(model="speech", timeout=5)
REFUSALS = Path(__file__).parent / "fixtures" / "model-gateway-refusals"

# ------------------------------------------------------------- recordings


def _element(ident: str, body: bytes, *, unknown: bool = False) -> bytes:
    size = b"\x01" + b"\xff" * 7 if unknown else (len(body) | 1 << 56).to_bytes(8, "big")
    return bytes.fromhex(ident) + size + body


def webm(seconds: float = 3.0, *, mark: bytes = AUDIO_MARK) -> bytes:
    """As a browser records it: segment and clusters of unknown size, no duration."""
    head = _element("1A45DFA3", _element("4282", b"webm"))
    info = _element("1549A966", _element("2AD7B1", (1_000_000).to_bytes(3, "big")))
    clusters = b""
    for start in range(0, max(1, int(seconds * 1000)), 1000):
        block = b"\x81" + struct.pack(">h", 0) + b"\x80" + mark
        last = b"\x81" + struct.pack(">h", 999) + b"\x80" + mark
        clusters += _element(
            "1F43B675",
            _element("E7", start.to_bytes(4, "big"))
            + _element("A3", block)
            + _element("A0", _element("A1", last)),
            unknown=True,
        )
    return head + _element("18538067", info + clusters, unknown=True)


def ogg(seconds: float = 3.0, *, codec: str = "opus") -> bytes:
    head = b"OpusHead" + bytes(11)
    rate = 48_000
    if codec == "vorbis":
        rate = 16_000
        head = b"\x01vorbis" + bytes(4) + b"\x01" + struct.pack("<I", rate) + bytes(14)

    def page(position: int, body: bytes) -> bytes:
        return (
            b"OggS\x00\x00" + struct.pack("<Q", position) + bytes(12) + bytes([1, len(body)]) + body
        )

    return page(0, head) + page(2**64 - 1, AUDIO_MARK) + page(int(seconds * rate), AUDIO_MARK)


def _box(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body) + 8) + kind + body


def mp4(seconds: float = 3.0, *, live: bool = False, version: int = 0) -> bytes:
    """A finished file, or a live recording that names no length but has fragments."""
    length = 0 if live else int(seconds * 1000)

    def header(kind: bytes) -> bytes:
        if version == 1:
            return _box(kind, b"\x01" + bytes(3 + 16) + struct.pack(">IQ", 1000, length))
        return _box(kind, bytes(4 + 8) + struct.pack(">II", 1000, length) + bytes(8))

    moov = _box(b"moov", header(b"mvhd") + _box(b"trak", _box(b"mdia", header(b"mdhd"))))
    out = _box(b"ftyp", b"isom" + bytes(8)) + moov
    if live:
        time = struct.pack(">I", int(seconds * 1000))
        out += _box(b"moof", _box(b"traf", _box(b"tfdt", bytes(4) + time)))
    return out + struct.pack(">I", 0) + b"mdat" + AUDIO_MARK


def wav(seconds: float = 3.0) -> bytes:
    rate = 1_000
    fmt = b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate, 1, 8)
    body = (AUDIO_MARK * (int(seconds * rate) // len(AUDIO_MARK) + 1))[: int(seconds * rate)]
    data = b"data" + struct.pack("<I", 0xFFFFFFFF) + body
    return b"RIFF" + struct.pack("<I", 0) + b"WAVE" + fmt + data


@pytest.mark.parametrize(
    ("data", "kind", "container"),
    [
        (webm(), "audio/webm", "webm"),
        (ogg(), "audio/ogg", "ogg"),
        (ogg(codec="vorbis"), "audio/ogg", "ogg"),
        (mp4(), "audio/mp4", "mp4"),
        (mp4(version=1), "audio/mp4", "mp4"),
        (mp4(live=True), "audio/mp4", "mp4"),
        (wav(), "audio/wav", "wav"),
        (wav(), "audio/x-wav", "wav"),
    ],
)
def test_container_and_length_are_read_from_the_content(
    data: bytes, kind: str, container: str
) -> None:
    recording = inspect_recording(data, kind)
    assert recording.container == container
    assert recording.seconds == pytest.approx(3.0, abs=0.01)
    assert recording.filename == f"speech.{container}"
    assert "CANARY" not in repr(recording)
    assert "CANARY" not in repr(Transcript(SPOKEN, "de"))


@pytest.mark.parametrize(
    ("make", "kind"),
    [
        (webm, "audio/webm"),
        (ogg, "audio/ogg"),
        (mp4, "audio/mp4"),
        (lambda s: mp4(s, live=True), "audio/mp4"),
        (wav, "audio/wav"),
    ],
)
def test_recordings_over_a_minute_are_refused(make: Any, kind: str) -> None:
    # A recorder that stops at 60 s flushes its last block after that.
    assert inspect_recording(make(60), kind).seconds == pytest.approx(60, abs=0.1)
    with pytest.raises(RecordingTooLongError):
        inspect_recording(make(63), kind)


def test_a_wav_cannot_hide_its_length_in_the_byte_rate() -> None:
    pcm = b"\x80" * (8_000 * 600)
    for rate, block in ((0xFFFFFFFF, 1), (8_000, 0xFFFF)):
        fmt = b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, 8_000, rate, block, 8)
        data = b"RIFF" + bytes(4) + b"WAVE" + fmt + b"data" + struct.pack("<I", len(pcm)) + pcm
        with pytest.raises(RecordingError):
            inspect_recording(data, "audio/wav")


def test_a_short_stated_length_does_not_make_a_large_recording_cheap() -> None:
    padding = _element("EC", bytes(400_000))
    recording = inspect_recording(webm(1) + padding, "audio/webm")
    assert recording.seconds == pytest.approx(1, abs=0.01)
    assert recording.booked_seconds > 100
    assert inspect_recording(webm(3), "audio/webm").booked_seconds == pytest.approx(3, abs=0.01)
    assert inspect_recording(wav(3), "audio/wav").booked_seconds == pytest.approx(3, abs=0.01)
    unknown = inspect_recording(_box(b"ftyp", b"isom"), "audio/mp4")
    assert unknown.booked_seconds == MAX_SECONDS


def test_slots_follow_the_size_of_a_recording() -> None:
    assert SpeechSlots(SpeechSettings()).total == 32
    assert SpeechSlots(SpeechSettings(max_bytes=10 * 1024 * 1024)).total == 3
    slots = SpeechSlots(SpeechSettings(max_bytes=10 * 1024 * 1024))
    taken = (slots.take("a"), slots.take("b"), slots.take("c"))
    with taken[0], taken[1], taken[2], pytest.raises(SpeechBusyError), slots.take("d"):
        raise AssertionError("no slot was free")
    with slots.take("d"):
        pass


def test_a_file_without_a_length_is_left_to_the_size_cap() -> None:
    head = _element("1A45DFA3", _element("4282", b"webm"))
    assert inspect_recording(head, "audio/webm").seconds is None
    assert inspect_recording(ogg()[:60], "audio/ogg").seconds is None
    assert inspect_recording(_box(b"ftyp", b"isom"), "audio/mp4").seconds is None
    assert inspect_recording(b"RIFF" + bytes(4) + b"WAVE", "audio/wav").seconds is None


@pytest.mark.parametrize(
    ("data", "kind"),
    [
        (b"", "audio/webm"),
        (b"<html>", "audio/webm"),
        (b"\x1a\x45\xdf\xa3" + bytes(40), "audio/webm"),  # Matroska without the WebM type
        (webm(), "audio/ogg"),  # content and declared type differ
        (wav(), "audio/mpeg"),
        (webm() + b"\x00\x00", "audio/webm"),
        (_element("1A45DFA3", _element("4282", b"webm")) + b"\xe7\xff", "audio/webm"),
        (webm() + _element("4489", b"\x00\x00"), "audio/webm"),
        (ogg() + b"no page here, but long enough to look at", "audio/ogg"),
        (_box(b"ftyp", b"isom") + struct.pack(">I", 3) + b"moov", "audio/mp4"),
        (_box(b"ftyp", b"isom") + _box(b"mvhd", b"\x00"), "audio/mp4"),
        (_box(b"ftyp", b"isom") + _box(b"tfdt", b""), "audio/mp4"),
        (b"RIFF" + bytes(4) + b"WAVEfmt " + struct.pack("<I", 16), "audio/wav"),
        # Millions of empty parts must not keep the event loop busy.
        (_element("1A45DFA3", _element("4282", b"webm")) + b"\xec\x80" * 60_000, "audio/webm"),
        (_box(b"ftyp", b"isom") + _box(b"free", b"") * 60_000, "audio/mp4"),
        (b"OggS" + bytes(23) + (b"OggS" + bytes(23)) * 60_000, "audio/ogg"),
        (b"RIFF" + bytes(4) + b"WAVE" + (b"JUNK" + bytes(4)) * 60_000, "audio/wav"),
    ],
)
def test_other_content_is_refused(data: bytes, kind: str) -> None:
    with pytest.raises(RecordingError) as caught:
        inspect_recording(data, kind)
    assert "CANARY" not in str(caught.value)


def test_language_falls_back_to_the_person_then_the_browser() -> None:
    assert speech_language("de-DE", "en") == "de"
    assert speech_language("fr", "de_AT") == "de"
    assert speech_language(None, "") == "en"


# ---------------------------------------------------------------- the route


def _manifest(speech_class: str = "internal", photo_class: str | None = None) -> dict[str, Any]:
    manifest = without_llm(manifest_dict())
    permissions = manifest["spec"]["permissions"]
    if photo_class is not None:
        # Photos and speech are entries of their own; the photo comes first.
        permissions.append({"kind": "media", "capture": ["photo"], "class": photo_class})
    permissions.append({"kind": "media", "capture": ["speech"], "class": speech_class})
    return manifest


def _speech_model(**backend: Any) -> dict[str, Any]:
    return {
        "alias": "speech",
        "backends": [
            {
                "id": "asr",
                "base_url": "https://asr-local.example.com/v1",
                "model": "asr-large",
                "location": "local",
                "max_class": "confidential",
                "api_key_ref": "env:PAPAIA_STUDIO_SECRET_ASR",
                **backend,
            }
        ],
    }


def _control_plane(manifest: dict[str, Any] | None = None, **release: Any) -> FakeControlPlane:
    cp = FakeControlPlane()
    cp.add_release(release_doc(manifest=manifest or _manifest(), **release))
    cp.bundle["llm_models"].append(_speech_model())
    return cp


async def _start(cp: FakeControlPlane, **options: Any) -> Harness:
    options.setdefault("speech", SETTINGS)
    options.setdefault("environ", {"PAPAIA_STUDIO_SECRET_ASR": "asr-key"})
    h = build_harness(cp, **options)
    await h.gateway.state.poll_once()
    await h.login()
    return h


async def _stop(h: Harness) -> None:
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


@pytest.fixture
async def voice() -> AsyncIterator[Harness]:
    h = await _start(_control_plane())
    yield h
    await _stop(h)


@pytest.fixture
def backend() -> Any:
    with respx.mock(assert_all_called=False) as router:
        yield router.post(ASR).mock(return_value=httpx.Response(200, json={"text": SPOKEN}))


async def _say(
    h: Harness, body: bytes | None = None, *, headers: dict[str, str] | None = None
) -> httpx.Response:
    base = {
        CSRF_HEADER: h.csrf,
        "Origin": PUBLIC_URL,
        "Content-Type": "audio/webm;codecs=opus",
        "X-Papaia-Studio-App": SLUG,
        "X-Papaia-Studio-Version": RELEASE_ID,
    }
    sent = {k: v for k, v in (base | (headers or {})).items() if v}
    return await h.client.post(
        "/gw/v1/speech", content=webm() if body is None else body, headers=sent
    )


def _error(response: httpx.Response, status: int, code: str, reason: str) -> dict[str, Any]:
    assert response.status_code == status, response.text
    body = response.json()
    assert body["ok"] is False
    assert body["error"]["code"] == code
    assert reason in body["error"]["reason_codes"]
    assert "CANARY" not in response.text
    assert response.headers["cache-control"] == "no-store"
    return dict(body["error"])


async def test_recordings_do_not_pile_up_while_the_model_is_slow() -> None:
    """One session, twenty large recordings, a model that does not answer."""
    answer = asyncio.Event()
    held = read = 0

    async def slow(_: httpx.Request) -> httpx.Response:
        nonlocal held
        held += 1
        await answer.wait()
        return httpx.Response(200, json={"text": SPOKEN})

    async def body() -> AsyncIterator[bytes]:
        nonlocal read
        read += 1
        yield webm()

    with respx.mock(assert_all_called=False) as router:
        router.post(ASR).mock(side_effect=slow)
        h = await _start(_control_plane(), user_bucket=BucketSpec(rate=20, burst=40))
        sent = [asyncio.create_task(_say(h, body())) for _ in range(20)]  # type: ignore[arg-type]
        answers = asyncio.as_completed(sent)
        refusals = [await next(answers) for _ in range(18)]
        # Refused before a byte of the recording was read.
        assert (held, read) == (2, 2)
        for refused in refusals:
            assert refused.status_code == 429
            assert int(refused.headers["retry-after"]) >= 1
        answer.set()
        assert sorted(r.status_code for r in await asyncio.gather(*sent))[:2] == [200, 200]
        # The slots are free again.
        await asyncio.sleep(0)
        assert not h.gateway.rpc._speech_slots._running
        await _stop(h)


async def test_a_refused_call_does_not_read_the_recording() -> None:
    read = 0

    async def body() -> AsyncIterator[bytes]:
        nonlocal read
        read += 1
        yield webm()

    h = await _start(_control_plane(), speech=SpeechSettings())
    _error(await _say(h, body()), 403, "method_not_allowed", "speech_not_set_up")  # type: ignore[arg-type]
    await _stop(h)
    assert read == 0


def _outcome(h: Harness, outcome: str) -> float:
    metrics = h.client._transport.app.state.metrics  # type: ignore[attr-defined]  # noqa: SLF001
    wanted = f'papaia_studio_speech_requests_total{{outcome="{outcome}"}} '
    return next(
        (float(ln[len(wanted) :]) for ln in metrics.render().splitlines() if ln.startswith(wanted)),
        0.0,
    )


async def test_a_recording_becomes_text(voice: Harness, backend: respx.Route) -> None:
    response = await _say(voice)
    assert response.status_code == 200, response.text
    # The person's language (de-DE) is used when the app names none.
    assert response.json() == {"text": SPOKEN, "language": "de"}
    assert response.headers["cache-control"] == "no-store"
    (sent,) = backend.calls
    assert sent.request.headers[DATA_CLASS_HEADER] == "internal"
    assert sent.request.headers["authorization"] == "Bearer asr-key"
    assert sent.request.headers["content-type"].startswith("multipart/form-data")
    body = sent.request.content
    for part in (
        b'name="model"\r\n\r\nasr-large\r\n',
        b'name="language"\r\n\r\nde\r\n',
        b'name="response_format"\r\n\r\njson\r\n',
        b'name="file"; filename="speech.webm"\r\nContent-Type: audio/webm\r\n',
    ):
        assert part in body
    assert webm() in body
    (record,) = [d for d in voice.decisions() if d.method == "media.listen"]
    assert record.decision == "allow" and record.scope == "media:speech"
    assert record.user != "u-alice"  # a pseudonym
    assert [r["method"] for r in voice.sink.access()] == ["media.listen"]
    assert _outcome(voice, "recognised") == 1


async def test_the_app_chooses_the_language(voice: Harness, backend: respx.Route) -> None:
    response = await _say(voice, headers={"X-Papaia-Studio-Language": "en"})
    assert response.json()["language"] == "en"
    assert b'name="language"\r\n\r\nen\r\n' in backend.calls.last.request.content


async def test_the_frame_label_rises_without_the_model_mark(backend: respx.Route) -> None:
    h = await _start(_control_plane(_manifest("personal", photo_class="public")))
    try:
        assert (await h.label()).data_class is DataClass.PUBLIC
        assert (await _say(h)).status_code == 200
        # The class of the speech entry, not of the photo entry before it.
        assert backend.calls.last.request.headers[DATA_CLASS_HEADER] == "personal"
        label = await h.label()
        assert label.data_class is DataClass.PERSONAL
        # ADR-0090: the person's own words are input, not model output.
        assert label.model is False
    finally:
        await _stop(h)


async def test_the_call_is_as_sensitive_as_the_frame(voice: Harness, backend: respx.Route) -> None:
    await voice.raise_label(DataClass.CONFIDENTIAL)
    assert (await _say(voice)).status_code == 200
    assert backend.calls.last.request.headers[DATA_CLASS_HEADER] == "confidential"
    assert (await voice.label()).data_class is DataClass.CONFIDENTIAL


async def test_photos_keep_the_class_of_their_own_entry() -> None:
    from test_attachments import _upload, jpeg  # noqa: PLC0415

    manifest = _manifest("confidential")
    manifest["spec"]["permissions"].append(
        {"kind": "media", "capture": ["photo"], "class": "internal"}
    )
    h = await _start(_control_plane(manifest))
    try:
        created = await _upload(h, jpeg())
        store = h.gateway.rpc.attachments
        assert store is not None
        record = await store.get("default", created.json()["id"])
        assert record is not None and record.label.data_class is DataClass.INTERNAL
    finally:
        await _stop(h)


async def test_silence_is_an_empty_text_and_noise_is_cleaned(
    voice: Harness, backend: respx.Route
) -> None:
    backend.mock(return_value=httpx.Response(200, json={"text": "  \n "}))
    assert (await _say(voice)).json()["text"] == ""
    backend.mock(
        return_value=httpx.Response(200, json={"text": " eins\n\x00" + chr(0x202E) + "zwei  "})
    )
    assert (await _say(voice)).json()["text"] == "eins zwei"


# ----------------------------------------------------------------- refusals


async def test_session_csrf_and_request_shape(voice: Harness, backend: respx.Route) -> None:
    _error(await _say(voice, headers={CSRF_HEADER: "wrong"}), 403, "csrf_failed", "csrf_failed")
    _error(
        await _say(voice, headers={"Origin": "https://evil.example"}),
        403,
        "csrf_failed",
        "csrf_failed",
    )
    _error(
        await _say(voice, headers={"Sec-Fetch-Site": "cross-site"}),
        403,
        "csrf_failed",
        "csrf_failed",
    )
    for kind in ("", "application/json", "video/webm", "audio/mpeg"):
        _error(
            await _say(voice, headers={"Content-Type": kind}),
            400,
            "invalid_params",
            "speech_invalid",
        )
    for name, value in (
        ("X-Papaia-Studio-App", "BAD"),
        ("X-Papaia-Studio-Version", ""),
        ("X-Papaia-Studio-Frame", "short"),
        ("X-Papaia-Studio-Language", "fr"),
    ):
        _error(await _say(voice, headers={name: value}), 400, "invalid_params", "invalid_params")
    assert len(voice.sink.events("csrf_failure")) == 3
    assert _outcome(voice, "refused") == 11
    voice.client.cookies.clear()
    _error(await _say(voice), 401, "session_expired", "session_expired")
    assert backend.call_count == 0


async def test_recordings_are_checked(voice: Harness, backend: respx.Route) -> None:
    _error(await _say(voice, b""), 400, "invalid_params", "speech_invalid")
    _error(await _say(voice, ogg()), 400, "invalid_params", "speech_invalid")
    _error(await _say(voice, webm(63)), 413, "payload_too_large", "speech_too_long")
    assert backend.call_count == 0


async def test_the_size_cap_holds_for_declared_and_streamed_bodies(backend: respx.Route) -> None:
    h = await _start(_control_plane(), speech=SpeechSettings(model="speech", max_bytes=1000))
    try:
        _error(await _say(h, bytes(1001)), 413, "payload_too_large", "speech_too_long")

        async def chunks() -> AsyncIterator[bytes]:
            for _ in range(11):
                yield bytes(100)

        streamed = await h.client.post(
            "/gw/v1/speech",
            content=chunks(),
            headers={
                CSRF_HEADER: h.csrf,
                "Origin": PUBLIC_URL,
                "Content-Type": "audio/webm",
                "X-Papaia-Studio-App": SLUG,
                "X-Papaia-Studio-Version": RELEASE_ID,
            },
        )
        _error(streamed, 413, "payload_too_large", "speech_too_long")
        assert backend.call_count == 0
    finally:
        await _stop(h)


@pytest.mark.parametrize("speech", [SpeechSettings(), SpeechSettings(model="not-in-the-catalog")])
async def test_without_a_model_speech_is_not_set_up(
    speech: SpeechSettings, backend: respx.Route
) -> None:
    h = await _start(_control_plane(), speech=speech)
    try:
        error = _error(await _say(h), 403, "method_not_allowed", "speech_not_set_up")
        assert error["message_key"] == "gateway.speech_not_set_up"
        info = (await h.client.get("/gw/v1/session")).json()
        assert info["speech"] is (speech.model is not None)
        assert backend.call_count == 0
    finally:
        await _stop(h)


async def test_the_permission_is_needed_and_must_be_approved(backend: respx.Route) -> None:
    photo_only = manifest_dict()
    photo_only["spec"]["permissions"].append(
        {"kind": "media", "capture": ["photo"], "class": "internal"}
    )
    for cp, code in (
        (_control_plane(photo_only), "undeclared"),
        (_control_plane(approved_scopes=["media:photo"]), "unapproved"),
    ):
        h = await _start(cp)
        try:
            _error(await _say(h), 403, code, code)
        finally:
            await _stop(h)
    assert backend.call_count == 0


@pytest.mark.parametrize(
    ("level", "target"),
    [("app", APP_ID), ("scope", "media:speech"), ("scope", "llm:speech")],
)
async def test_switches_stop_speech(
    voice: Harness, backend: respx.Route, level: str, target: str
) -> None:
    voice.control_plane.kill(level, target)
    await voice.gateway.state.poll_once()
    _error(await _say(voice), 403, "killed", "killed")
    assert backend.call_count == 0


async def test_a_volume_freeze_stops_speech(backend: respx.Route) -> None:
    h = await _start(_control_plane(), volume=VolumeSettings(auto_freeze=True))
    try:
        anomaly = Anomaly("u-alice", 99, 1.0)
        now = datetime.now(UTC)
        assert await h.gateway.rpc.volume.freeze(
            tenant=TENANT, app_id=APP_ID, anomaly=anomaly, now=now
        )
        _error(await _say(h), 403, "killed", "volume_frozen")
        assert backend.call_count == 0
    finally:
        await _stop(h)


async def test_the_platform_halt_stops_speech(tmp_path: Path, backend: respx.Route) -> None:
    write_halt(tmp_path)
    h = await _start(_control_plane(), halt_dir=tmp_path)
    try:
        error = _error(await _say(h), 403, "killed", "platform_halt")
        assert error["module_code"] == "STUDIO-HALT-002"
        assert backend.call_count == 0
    finally:
        await _stop(h)


async def test_groups_of_the_model_and_of_an_unreviewed_author_count(
    backend: respx.Route,
) -> None:
    cases: tuple[tuple[list[str], dict[str, Any], str], ...] = (
        (["works-council"], {}, "user_forbidden"),
        # The author of a draft must hold what the draft uses.
        (["hr"], {"reviewed": False, "author": {**release_doc()["author"], "groups": ["x"]}},
         "author_ceiling"),
    )  # fmt: skip
    for groups, release, code in cases:
        cp = _control_plane(**release)
        cp.bundle["llm_models"][-1]["required_groups"] = groups
        h = await _start(cp)
        try:
            _error(await _say(h), 403, code, code)
        finally:
            await _stop(h)
    assert backend.call_count == 0


async def test_no_backend_for_the_class_is_refused_and_audited(
    voice: Harness, backend: respx.Route
) -> None:
    await voice.raise_label(DataClass.PROFESSIONAL_SECRET)
    error = _error(await _say(voice), 403, "data_class", "class_policy")
    assert "ifc_llm_label" in error["reason_codes"]
    # A backend outside is not used for what must stay local.
    voice.control_plane.bundle["llm_models"][-1] = _speech_model(
        location="third_country", max_class="professional_secret"
    )
    voice.reload_bundle()
    _error(await _say(voice), 403, "data_class", "class_policy")
    assert backend.call_count == 0


async def test_the_platform_catalog_bounds_the_route(tmp_path: Path, backend: respx.Route) -> None:
    # The folder holds no catalog: every route is closed.
    routes = ModelRoutes(ServicesReader(tmp_path / "services.json"))
    h = await _start(_control_plane(), model_routes=routes)
    try:
        _error(await _say(h), 403, "data_class", "class_policy")
        assert backend.call_count == 0
        assert isinstance(h.gateway.rpc.audit, MemoryAuditRecorder)
        (row,) = h.gateway.rpc.audit.events
        assert (row["catalog_id"], row["operation"], row["effect"]) == (
            "studio.llm",
            "transcribe",
            "send",
        )
        assert row["result"] == "denied" and row["data_class"] == "internal"
        assert row["object_ref"] == {"type": "model_alias", "id": "speech"}
        assert "CANARY" not in json.dumps(row)
    finally:
        await _stop(h)


async def test_a_refusal_of_the_model_gateway_is_audited(
    voice: Harness, backend: respx.Route
) -> None:
    doc = json.loads((REFUSALS / "class_exceeded.json").read_text("utf-8"))
    backend.mock(
        return_value=httpx.Response(doc["status"], headers=doc["headers"], json=doc["body"])
    )
    _error(await _say(voice), 403, "data_class", "class_exceeded")
    assert isinstance(voice.gateway.rpc.audit, MemoryAuditRecorder)
    (row,) = voice.gateway.rpc.audit.events
    assert row["operation"] == "transcribe" and row["error_code"] == "class_exceeded"


async def test_rate_limits_apply_per_app_and_before_the_release_lookup(
    backend: respx.Route,
) -> None:
    h = await _start(_control_plane(), user_bucket=BucketSpec(rate=0.001, burst=1))
    try:
        assert (await _say(h)).status_code == 200
        for _ in range(3):
            limited = await _say(h)
            _error(limited, 429, "rate_limited", "rate_limited")
            assert int(limited.headers["retry-after"]) >= 1
        lookups = len(h.control_plane.resolve_assertions)
        # The session bucket (four times the app's) is empty now: no lookup any more.
        _error(await _say(h, headers={"X-Papaia-Studio-App": "other-app"}), 429, "rate_limited",
               "rate_limited")  # fmt: skip
        assert len(h.control_plane.resolve_assertions) == lookups
        assert backend.call_count == 1
    finally:
        await _stop(h)


async def test_recordings_count_against_the_token_budget(backend: respx.Route) -> None:
    cp = _control_plane()
    cp.bundle["budgets"] = {"app_monthly_tokens": 100}
    h = await _start(cp)
    try:
        # No usage reported: 3 s of speech are booked by their length.
        assert (await _say(h)).status_code == 200
        ledger = h.gateway.rpc._llm._ledger  # noqa: SLF001 - what was booked
        period = datetime.now(UTC).strftime("%Y-%m")
        booked = await ledger.used("default", "app", APP_ID, period)
        assert booked >= 3 * SPEECH_TOKENS_PER_SECOND - 1
        assert await ledger.used("default", "team", "purchasing", period) == booked
        _error(await _say(h), 403, "quota_exceeded", "quota_exceeded")
        assert backend.call_count == 1
        cp.bundle["budgets"] = {}
        h.reload_bundle()
        backend.mock(
            return_value=httpx.Response(200, json={"text": "ja", "usage": {"total_tokens": 7}})
        )
        assert (await _say(h)).status_code == 200
        assert await ledger.used("default", "app", APP_ID, period) == booked + 7
    finally:
        await _stop(h)


async def test_frames_are_required_and_bound_to_the_session(backend: respx.Route) -> None:
    h = await _start(_control_plane(), ifc=IfcSettings(require_frames=True))
    try:
        _error(await _say(h), 404, "not_found", "ifc_frame_required")
        _error(await _say(h, headers={"X-Papaia-Studio-Frame": "f" * 43}), 404, "not_found",
               "ifc_frame_unknown")  # fmt: skip
        frame = (await h.open_frame()).json()["frame"]
        assert (await _say(h, headers={"X-Papaia-Studio-Frame": frame})).status_code == 200
        await h.login(default_identity(sub="u-bob"))
        _error(await _say(h, headers={"X-Papaia-Studio-Frame": frame}), 404, "not_found",
               "ifc_frame_foreign_session")  # fmt: skip
        assert backend.call_count == 1
    finally:
        await _stop(h)


async def test_a_shared_terminal_may_listen_only_in_its_own_apps(
    voice: Harness, backend: respx.Route
) -> None:
    session = await voice.login()
    for allowed, status in ((APP_ID, 200), ("another-app", 403)):
        kiosk = KioskInfo("d-1", "Halle 2", 60, 30, False, frozenset({allowed}))
        await voice.sessions.create(replace(session, kind="kiosk", kiosk=kiosk))
        response = await _say(voice)
        assert response.status_code == status, response.text
    _error(response, 403, "method_not_allowed", "kiosk_not_allowed")
    assert backend.call_count == 1


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(500, text=SPOKEN),
        httpx.Response(400, json={"error": {"message": SPOKEN}}),
        httpx.Response(200, text=SPOKEN),
        httpx.Response(200, json=[SPOKEN]),
        httpx.Response(200, json={"text": [SPOKEN]}),
        httpx.Response(200, json={"text": SPOKEN + "x" * MAX_TRANSCRIPT_CHARS}),
        httpx.Response(200, json={"text": SPOKEN + "x" * 300_000}),
        httpx.Response(302, headers={"Location": "https://elsewhere.example.com/"}),
        httpx.ConnectError(SPOKEN),
        httpx.ReadTimeout(SPOKEN),
    ],
    ids=["500", "400", "no-json", "list", "no-text", "long", "huge", "redirect", "down", "slow"],
)
async def test_a_failing_backend_is_one_plain_answer(
    voice: Harness, backend: respx.Route, answer: Any
) -> None:
    backend.mock(**{"side_effect" if isinstance(answer, Exception) else "return_value": answer})
    error = _error(await _say(voice), 503, "unavailable", "unavailable")
    assert error["message_key"] == "gateway.speech_failed"
    assert (await voice.label()).data_class is DataClass.PUBLIC  # nothing was returned
    assert _outcome(voice, "failed") == 1


async def test_the_whole_recognition_is_bounded(backend: respx.Route) -> None:
    async def slow(_: httpx.Request) -> httpx.Response:
        await asyncio.sleep(30)
        return httpx.Response(200, json={"text": SPOKEN})

    backend.mock(side_effect=slow)
    h = await _start(_control_plane(), speech=SpeechSettings(model="speech", timeout=0.05))
    try:
        _error(await _say(h), 503, "unavailable", "unavailable")
    finally:
        await _stop(h)


async def test_the_outbound_allowlist_and_a_missing_key(backend: respx.Route) -> None:
    cases: tuple[dict[str, Any], ...] = (
        {"outbound_hosts": ("other.example.com",)},
        {"environ": {}},
    )
    for options in cases:
        h = await _start(_control_plane(), **options)
        try:
            _error(await _say(h), 503, "unavailable", "unavailable")
        finally:
            await _stop(h)
    assert backend.call_count == 0


# ------------------------------------------------- nothing keeps the words


def _assert_silent(records: list[logging.LogRecord]) -> None:
    """No log record carries the recording or the text, in either format or raw."""
    for record in records:
        rendered = [JsonFormatter().format(record), TextFormatter().format(record)]
        rendered += [record.getMessage(), repr(vars(record))]
        if record.exc_info and record.exc_info[1] is not None:
            rendered += traceback.format_exception(record.exc_info[1])
        for text in rendered:
            assert "CANARY" not in text, record.name


@pytest.mark.parametrize("fault", ["none", "backend", "decode", "crash"])
async def test_no_log_line_error_or_record_carries_recording_or_text(
    voice: Harness,
    backend: respx.Route,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
) -> None:
    caplog.set_level(logging.DEBUG)
    if fault == "backend":
        backend.mock(return_value=httpx.Response(500, text=SPOKEN))
    elif fault == "decode":
        backend.mock(return_value=httpx.Response(200, text=SPOKEN))
    elif fault == "crash":

        async def crash(*_: Any, **__: Any) -> None:
            raise RuntimeError(SPOKEN)

        monkeypatch.setattr(voice.gateway.rpc._llm, "record_usage", crash)  # noqa: SLF001
    response = await _say(voice)
    if fault == "none":
        assert response.json()["text"] == SPOKEN
    else:
        code = "internal" if fault == "crash" else "unavailable"
        _error(response, 500 if fault == "crash" else 503, code, code)
    assert caplog.records
    _assert_silent(caplog.records)
    kept = [voice.sink.records, voice.decisions(), voice.gateway.rpc.audit.events]  # type: ignore[attr-defined]
    assert "CANARY" not in repr(kept)
    assert "CANARY" not in repr(voice.control_plane.security_events)
    # Nor a fingerprint of the words, which would allow a guess to be checked.
    assert all(not r.get("arg_hash") for r in voice.sink.access())


@pytest.mark.postgres
async def test_no_table_holds_recording_or_text(
    voice: Harness,
    backend: respx.Route,
    pool: AsyncConnectionPool[Any],  # noqa: F811 - fixture
) -> None:
    rpc = voice.gateway.rpc
    rpc._decisions = PostgresDecisionLog(pool)  # noqa: SLF001 - the production stores
    rpc._frames = PostgresFrameStore(pool)  # noqa: SLF001
    rpc._llm._ledger = PostgresBudgetLedger(pool)  # noqa: SLF001
    rpc.audit = PostgresAuditRecorder(pool)
    assert (await _say(voice)).status_code == 200
    doc = json.loads((REFUSALS / "class_exceeded.json").read_text("utf-8"))
    backend.mock(
        return_value=httpx.Response(doc["status"], headers=doc["headers"], json=doc["body"])
    )
    assert (await _say(voice)).status_code == 403
    filled = set()
    async with pool.connection() as conn:
        tables = await (
            await conn.execute(
                "SELECT schemaname, tablename FROM pg_tables "
                "WHERE schemaname NOT IN ('pg_catalog', 'information_schema')"
            )
        ).fetchall()
        for schema, table in tables:
            query = sql.SQL("SELECT t::text FROM {} t").format(sql.Identifier(schema, table))
            rows = [r[0] for r in await (await conn.execute(query)).fetchall()]
            if rows:
                filled.add(table)
            for row in rows:
                assert "CANARY" not in row, table
                assert AUDIO_MARK.hex() not in row, table
    # The scan saw the rows of these calls, not an empty database.
    assert {"decision_log", "audit_outbox", "llm_usage"} <= filled, filled


# --------------------------------------------------------- settings and texts


def test_settings() -> None:
    env = {
        "PAPAIA_STUDIO_PUBLIC_URL": PUBLIC_URL,
        "PAPAIA_STUDIO_OIDC_ISSUER": ISSUER,
        "PAPAIA_STUDIO_OIDC_CLIENT_ID": "papaia-studio",
        "PAPAIA_STUDIO_CONTROL_PLANE_URL": "http://cp.internal",
        "PAPAIA_STUDIO_SESSION_ENCRYPTION_KEY": base64.b64encode(SESSION_KEY).decode(),
        "PAPAIA_STUDIO_PSEUDONYM_KEY": base64.b64encode(PSEUDONYM_KEY).decode(),
    }
    settings = load_settings(env)
    assert settings.speech_model is None
    assert (settings.speech_max_bytes, settings.speech_timeout) == (1_048_576, 60)
    for name, value in (
        ("MODEL", "../x"),
        ("MAX_BYTES", "99999999"),
        ("MAX_BYTES", "1"),
        ("TIMEOUT", "0"),
        ("TIMEOUT", "301"),
    ):
        with pytest.raises(ConfigError, match=f"SPEECH_{name}"):
            load_settings({**env, f"PAPAIA_STUDIO_SPEECH_{name}": value})


def test_every_refusal_has_its_text_in_both_languages() -> None:
    for reason in ("speech_not_set_up", "speech_invalid", "speech_too_long", "speech_failed"):
        texts = GATEWAY_MESSAGES[f"gateway.{reason}"]
        assert texts["de"] and texts["en"] and texts["de"] != texts["en"]
