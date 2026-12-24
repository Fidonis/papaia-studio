"""Recordings for speech recognition (ADR-0090): checked, passed on, dropped.

The app frame never gets the microphone. The shell records in its own dialog
and sends the recording to ``POST /gw/v1/speech``. The gateway does not trust
that step:

* the content decides what the file is (magic bytes of WebM, Ogg, MP4 and
  WAV), never its name; a declared type that does not match is refused;
* the length is read from the container where it names one and must not exceed
  :data:`MAX_SECONDS`. A file without a length is bounded by the size cap.

A recording lives only as long as its recognition takes. It is never stored,
logged, hashed or repeated in an error, and :class:`Recording` hides its bytes
from ``repr`` so that no traceback or log line can carry them.
"""

from __future__ import annotations

import struct
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Final, Literal

__all__ = [
    "AUDIO_TYPES",
    "MAX_SECONDS",
    "SPEECH_LANGUAGES",
    "Recording",
    "RecordingError",
    "RecordingTooLongError",
    "SpeechBusyError",
    "SpeechLanguage",
    "SpeechSettings",
    "SpeechSlots",
    "Transcript",
    "inspect_recording",
    "speech_language",
]

SpeechLanguage = Literal["de", "en"]
SPEECH_LANGUAGES: Final[tuple[SpeechLanguage, ...]] = ("de", "en")

#: Longest recording (ADR-0090).
MAX_SECONDS: Final = 60
#: A recorder that stops at 60 s still flushes its last block.
_TOLERANCE_SECONDS: Final = 1.5
#: Elements, pages or boxes read at most; 60 s of speech need about 3,000.
_MAX_PARTS: Final = 50_000

#: Declared content types and the container each one must hold.
AUDIO_TYPES: Final[dict[str, str]] = {
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/mp4": "mp4",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/wave": "wav",
}
_MIME: Final = {
    "webm": "audio/webm",
    "ogg": "audio/ogg",
    "mp4": "audio/mp4",
    "wav": "audio/wav",
}


class RecordingError(ValueError):
    """The body is no recording the platform takes (messages never quote it)."""


class SpeechBusyError(RuntimeError):
    """Too many recordings are being recognised at this moment."""


class RecordingTooLongError(RecordingError):
    """The recording is longer than :data:`MAX_SECONDS`."""


@dataclass(frozen=True, slots=True)
class SpeechSettings:
    """``PAPAIA_STUDIO_SPEECH_*``; without a model, speech is not set up."""

    #: Alias of the tenant's model catalog that recognises speech.
    model: str | None = None
    #: The shell records at 32 kbit/s, so a minute stays below 300 kB.
    max_bytes: int = 1024 * 1024
    #: Total time of one recognition, not of one network step.
    timeout: float = 60.0


#: Memory the recordings of one gateway process may take together. A recording
#: is held about three times while it is sent on (body, form, buffer).
_MEMORY: Final = 96 * 1024 * 1024
_COPIES: Final = 3
#: Recordings one session may have under way: the shell has one dialog per window.
_PER_SESSION: Final = 2


class SpeechSlots:
    """Bounds the recordings in flight, per session and for the process.

    A recording stays in memory until the model has answered. A slow model must
    therefore not let recordings pile up: whoever comes too many is asked to
    try again before a byte of the body is read.
    """

    def __init__(self, settings: SpeechSettings) -> None:
        self.total = max(2, _MEMORY // (_COPIES * settings.max_bytes))
        self._running: Counter[str] = Counter()

    @contextmanager
    def take(self, session: str) -> Iterator[None]:
        """Hold a slot; raises :class:`SpeechBusyError` when there is none."""
        if self._running[session] >= _PER_SESSION or self._running.total() >= self.total:
            raise SpeechBusyError
        self._running[session] += 1
        try:
            yield
        finally:
            self._running[session] -= 1
            if not self._running[session]:
                del self._running[session]


#: Bytes per second the shell records at (32 kbit/s).
_USUAL_RATE: Final = 4_000


@dataclass(frozen=True, slots=True)
class Recording:
    """A checked recording on its way to the model."""

    data: bytes = field(repr=False)
    container: str
    #: Length named by the container; ``None`` when it names none.
    seconds: float | None

    @property
    def booked_seconds(self) -> float:
        """Length for the budget when the model reports no usage.

        WebM, Ogg and MP4 state their length in fields the sender writes, so a
        short length never counts for less than the size suggests.
        """
        if self.container == "wav" and self.seconds is not None:
            return self.seconds
        stated = MAX_SECONDS if self.seconds is None else self.seconds
        return max(stated, len(self.data) / _USUAL_RATE)

    @property
    def mime(self) -> str:
        """Content type of the detected container."""
        return _MIME[self.container]

    @property
    def filename(self) -> str:
        """A neutral name; recognisers choose the decoder by its ending."""
        return f"speech.{self.container}"


@dataclass(frozen=True, slots=True)
class Transcript:
    """What the person said; the text stays out of ``repr``."""

    text: str = field(repr=False)
    language: SpeechLanguage


def speech_language(*candidates: str | None) -> SpeechLanguage:
    """The first candidate (``de-DE``, ``en``) in a supported language, else English."""
    for value in candidates:
        primary = (value or "").replace("_", "-").split("-", 1)[0].lower()
        for language in SPEECH_LANGUAGES:
            if primary == language:
                return language
    return "en"


def inspect_recording(data: bytes, content_type: str) -> Recording:
    """Check container and length of a recording; raises :class:`RecordingError`."""
    container = _container(data)
    if container is None:
        raise RecordingError("not a supported recording")
    if AUDIO_TYPES.get(content_type) != container:
        raise RecordingError("content does not match its declared type")
    try:
        seconds = _DURATIONS[container](data)
    except (struct.error, IndexError, OverflowError) as exc:
        raise RecordingError("malformed recording") from exc
    if seconds is not None and not seconds <= MAX_SECONDS + _TOLERANCE_SECONDS:
        raise RecordingTooLongError("recording is too long")
    return Recording(data, container, seconds)


def _container(data: bytes) -> str | None:
    if data[:4] == b"\x1a\x45\xdf\xa3" and b"webm" in data[:64]:
        return "webm"
    if data[:4] == b"OggS":
        return "ogg"
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "wav"
    if data[4:8] == b"ftyp":
        return "mp4"
    return None


# ------------------------------------------------------------------- WebM
_SEGMENT, _INFO, _CLUSTER, _BLOCK_GROUP = 0x18538067, 0x1549A966, 0x1F43B675, 0xA0
_SCALE, _DURATION, _CLUSTER_TIME = 0x2AD7B1, 0x4489, 0xE7
_SIMPLE_BLOCK, _BLOCK = 0xA3, 0xA1
_WEBM_PARENTS = frozenset({_SEGMENT, _INFO, _CLUSTER, _BLOCK_GROUP})


def _vint(data: bytes, at: int, *, keep_marker: bool) -> tuple[int | None, int]:
    """An EBML variable-length integer: ``(value, next position)``; ``None`` = unknown size."""
    first = data[at]
    if first == 0:
        raise RecordingError("malformed WebM")
    length = 9 - first.bit_length()
    if at + length > len(data):
        raise IndexError(at)
    value = int.from_bytes(data[at : at + length], "big")
    if not keep_marker:
        value &= (1 << (7 * length)) - 1
        if value == (1 << (7 * length)) - 1:
            return None, at + length
    return value, at + length


def _webm_parts(data: bytes) -> Iterator[tuple[int, bytes]]:
    """``(id, first bytes)`` of the elements that carry time, in file order.

    Parents are entered instead of skipped, because recorders write segment and
    clusters with an unknown size. A cut-off tail ends the walk.
    """
    at = 0
    for _ in range(_MAX_PARTS):
        if at >= len(data):
            return
        try:
            element, at = _vint(data, at, keep_marker=True)
            size, at = _vint(data, at, keep_marker=False)
        except IndexError:
            return
        if element in _WEBM_PARENTS:
            continue
        if size is None:
            raise RecordingError("malformed WebM")
        yield element or 0, data[at : at + min(size, 16)]
        at += size
    raise RecordingError("recording has too many parts")


def _webm_seconds(data: bytes) -> float | None:
    scale, declared, cluster, last = 1_000_000, 0.0, 0, 0
    for element, head in _webm_parts(data):
        if element == _SCALE:
            scale = int.from_bytes(head[:8], "big")
        elif element == _DURATION:
            declared = float(struct.unpack(">f" if len(head) == 4 else ">d", head)[0])  # noqa: PLR2004
        elif element == _CLUSTER_TIME:
            cluster = int.from_bytes(head[:8], "big")
            last = max(last, cluster)
        elif element in {_SIMPLE_BLOCK, _BLOCK}:
            _, after = _vint(head, 0, keep_marker=False)
            last = max(last, cluster + int(struct.unpack_from(">h", head, after)[0]))
    ticks = max(declared, float(last))
    return ticks * scale / 1e9 if ticks > 0 else None


# -------------------------------------------------------------------- Ogg
_OGG_HEADER = 27
_OPUS_RATE = 48_000
_NO_POSITION = 0xFFFFFFFFFFFFFFFF


def _ogg_seconds(data: bytes) -> float | None:
    at, last, rate = 0, 0, None
    for part in range(_MAX_PARTS):
        if at + _OGG_HEADER > len(data):
            break
        if data[at : at + 4] != b"OggS":
            raise RecordingError("malformed Ogg")
        segments = data[at + 26]
        body = at + _OGG_HEADER + segments
        size = sum(data[at + _OGG_HEADER : body])
        if part == 0:
            head = data[body : body + 16]
            if head.startswith(b"OpusHead"):
                rate = _OPUS_RATE
            elif head.startswith(b"\x01vorbis"):
                rate = int(struct.unpack_from("<I", head, 12)[0])
        position = int(struct.unpack_from("<Q", data, at + 6)[0])
        if position != _NO_POSITION:
            last = max(last, position)
        at = body + size
    else:
        raise RecordingError("recording has too many parts")
    return last / rate if rate and last else None


# -------------------------------------------------------------------- MP4
_MP4_PARENTS = frozenset({b"moov", b"trak", b"mdia", b"moof", b"traf"})


def _mp4_boxes(data: bytes) -> Iterator[tuple[bytes, bytes]]:
    """``(type, first bytes)`` of the boxes that are not parents, in file order."""
    at = 0
    for _ in range(_MAX_PARTS):
        if at + 8 > len(data):
            return
        size, header = int(struct.unpack_from(">I", data, at)[0]), 8
        kind = data[at + 4 : at + 8]
        if size == 1:
            size, header = int(struct.unpack_from(">Q", data, at + 8)[0]), 16
        elif size == 0:
            size = len(data) - at
        if size < header:
            raise RecordingError("malformed MP4")
        if kind in _MP4_PARENTS:
            at += header
            continue
        yield kind, data[at + header : at + min(size, header + 32)]
        at += size
    raise RecordingError("recording has too many parts")


def _mp4_time(head: bytes) -> tuple[int, int]:
    """``(timescale, duration)`` of an ``mvhd`` or ``mdhd`` box."""
    scale, duration = struct.unpack_from(
        ">IQ" if head[0] == 1 else ">II", head, 20 if head[0] == 1 else 12
    )
    unknown = 0xFFFFFFFFFFFFFFFF if head[0] == 1 else 0xFFFFFFFF
    return int(scale), 0 if duration == unknown else int(duration)


def _mp4_seconds(data: bytes) -> float | None:
    """The declared length, or the start of the last fragment of a live recording."""
    seconds, media_scale, fragment = 0.0, 0, 0
    for kind, head in _mp4_boxes(data):
        if kind in {b"mvhd", b"mdhd"}:
            scale, duration = _mp4_time(head)
            if scale:
                seconds = max(seconds, duration / scale)
            if kind == b"mdhd":
                media_scale = max(media_scale, scale)
        elif kind == b"tfdt":
            start = struct.unpack_from(">Q" if head[0] == 1 else ">I", head, 4)[0]
            fragment = max(fragment, int(start))
    if media_scale:
        seconds = max(seconds, fragment / media_scale)
    return seconds or None


# -------------------------------------------------------------------- WAV
def _wav_seconds(data: bytes) -> float | None:
    at, rate = 12, 0
    for _ in range(_MAX_PARTS):
        if at + 8 > len(data):
            return None
        kind, size = data[at : at + 4], int(struct.unpack_from("<I", data, at + 4)[0])
        if kind == b"fmt ":
            channels, samples, rate, block, bits = struct.unpack_from("<HIIHH", data, at + 10)
            # Decoders play by samples, channels and width; a rate that differs hides the length.
            if block * 8 != channels * bits or rate != samples * block:
                raise RecordingError("malformed WAV")
        elif kind == b"data":
            # Counted from the bytes that are there: streamed files declare any size.
            return min(size, len(data) - at - 8) / rate if rate else None
        at += 8 + size + size % 2
    raise RecordingError("recording has too many parts")


_DURATIONS: Final = {
    "webm": _webm_seconds,
    "ogg": _ogg_seconds,
    "mp4": _mp4_seconds,
    "wav": _wav_seconds,
}
