"""scripts/ci/verify_signature.py: cosign image signatures checked with the release key (PLT-36-A3).

The fixture is real `cosign sign` output (cosign 2.4.1, throwaway key, private
key deleted; tests/repo/fixtures/cosign/README.md). Every change to payload,
digest, repository, key or signature must make the check fail.
"""

from __future__ import annotations

import base64
import json
import subprocess
import sys
from pathlib import Path

import pytest
import verify_signature as vs
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "ci" / "verify_signature.py"
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "cosign"
FIXTURE_DIGEST = "sha256:d82c2ab94640ded77cf76514ce6a84870761105058a4a9e51b05a8a79be97a6c"
FIXTURE_REFERENCE = "registry:5000/test/busybox"
STUDIO_REFERENCE = "ghcr.io/fidonis/papaia-studio-gateway"
STUDIO_DIGEST = "sha256:" + "4e" * 32


def _fixture_signature() -> str:
    manifest = json.loads((FIXTURE / "signature-manifest.json").read_text(encoding="utf-8"))
    signature: str = manifest["layers"][0]["annotations"]["dev.cosignproject.cosign/signature"]
    return signature


def _fixture_payload() -> bytes:
    return (FIXTURE / "payload.json").read_bytes()


def _fixture_key() -> ec.EllipticCurvePublicKey:
    return vs.load_public_key((FIXTURE / "cosign.pub").read_bytes())


def _simple_signing(digest: str, reference: str) -> bytes:
    body = {
        "critical": {
            "identity": {"docker-reference": reference},
            "image": {"docker-manifest-digest": digest},
            "type": "cosign container image signature",
        },
        "optional": None,
    }
    return json.dumps(body, separators=(",", ":")).encode()


def _new_key() -> tuple[ec.EllipticCurvePrivateKey, bytes]:
    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return key, pem


def _sign(key: ec.EllipticCurvePrivateKey, payload: bytes) -> str:
    return base64.b64encode(key.sign(payload, ec.ECDSA(hashes.SHA256()))).decode()


def _download_line(payload: bytes, signature: str) -> str:
    return json.dumps(
        {
            "Base64Signature": signature,
            "Payload": base64.b64encode(payload).decode(),
            "Cert": None,
            "Chain": None,
            "Bundle": None,
            "RFC3161Timestamp": None,
        }
    )


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - this interpreter and script, test arguments
        [sys.executable, str(SCRIPT), *args], capture_output=True, text=True, check=False
    )


def test_real_cosign_signature_verifies() -> None:
    vs.verify(
        _fixture_key(), _fixture_payload(), _fixture_signature(), FIXTURE_DIGEST, FIXTURE_REFERENCE
    )


def test_changed_payload_byte_fails() -> None:
    payload = _fixture_payload().replace(b'"optional":null', b'"optional":{}')
    with pytest.raises(vs.SignatureError, match="does not verify"):
        vs.verify(_fixture_key(), payload, _fixture_signature(), FIXTURE_DIGEST, FIXTURE_REFERENCE)


def test_other_key_fails() -> None:
    _, pem = _new_key()
    with pytest.raises(vs.SignatureError, match="does not verify"):
        vs.verify(
            vs.load_public_key(pem),
            _fixture_payload(),
            _fixture_signature(),
            FIXTURE_DIGEST,
            FIXTURE_REFERENCE,
        )


def test_other_digest_fails() -> None:
    with pytest.raises(vs.SignatureError, match="another digest"):
        vs.verify(
            _fixture_key(),
            _fixture_payload(),
            _fixture_signature(),
            STUDIO_DIGEST,
            FIXTURE_REFERENCE,
        )


def test_other_repository_fails() -> None:
    with pytest.raises(vs.SignatureError, match="another reference"):
        vs.verify(
            _fixture_key(),
            _fixture_payload(),
            _fixture_signature(),
            FIXTURE_DIGEST,
            STUDIO_REFERENCE,
        )


def test_studio_image_signed_with_a_fresh_key_verifies() -> None:
    key, pem = _new_key()
    payload = _simple_signing(STUDIO_DIGEST, STUDIO_REFERENCE)
    vs.verify(
        vs.load_public_key(pem), payload, _sign(key, payload), STUDIO_DIGEST, STUDIO_REFERENCE
    )


@pytest.mark.parametrize(
    ("digest", "reference"),
    [
        ("sha256:" + "AB" * 32, STUDIO_REFERENCE),
        ("sha256:abc", STUDIO_REFERENCE),
        ("sha512:" + "ab" * 64, STUDIO_REFERENCE),
        (STUDIO_DIGEST, STUDIO_REFERENCE + ":0.2.0"),
        (STUDIO_DIGEST, STUDIO_REFERENCE + "@" + STUDIO_DIGEST),
        (STUDIO_DIGEST, "Ghcr.io/Fidonis/x"),
        (STUDIO_DIGEST, "ghcr.io/" + "a" * 300),
    ],
)
def test_malformed_digest_or_reference_is_refused(digest: str, reference: str) -> None:
    key, pem = _new_key()
    payload = _simple_signing(digest, reference)
    with pytest.raises(vs.SignatureError):
        vs.verify(vs.load_public_key(pem), payload, _sign(key, payload), digest, reference)


@pytest.mark.parametrize(
    "payload",
    [
        b"not json",
        b"[]",
        json.dumps({"critical": {}, "optional": None}).encode(),
        _simple_signing(STUDIO_DIGEST, STUDIO_REFERENCE).replace(b'"optional"', b'"extra"'),
        _simple_signing(STUDIO_DIGEST, STUDIO_REFERENCE).replace(b"image signature", b"other"),
        _simple_signing(STUDIO_DIGEST, STUDIO_REFERENCE)[:-1] + b',"more":1}',
        b" " * (vs.MAX_PAYLOAD_BYTES + 1),
    ],
)
def test_malformed_payload_is_refused(payload: bytes) -> None:
    key, pem = _new_key()
    with pytest.raises(vs.SignatureError):
        vs.verify(
            vs.load_public_key(pem), payload, _sign(key, payload), STUDIO_DIGEST, STUDIO_REFERENCE
        )


@pytest.mark.parametrize("signature", ["", "%%%", "QQ", "A" * (vs.MAX_SIGNATURE_CHARS + 4)])
def test_malformed_signature_is_refused(signature: str) -> None:
    with pytest.raises(vs.SignatureError):
        vs.verify(_fixture_key(), _fixture_payload(), signature, FIXTURE_DIGEST, FIXTURE_REFERENCE)


def test_only_ecdsa_p256_public_keys_are_accepted() -> None:
    ed = ed25519.Ed25519PrivateKey.generate().public_key()
    ed_pem = ed.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    p384 = ec.generate_private_key(ec.SECP384R1()).public_key()
    p384_pem = p384.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    private_pem = ec.generate_private_key(ec.SECP256R1()).private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    for pem in (ed_pem, p384_pem, private_pem, b"garbage", b"x" * (vs.MAX_KEY_BYTES + 1)):
        with pytest.raises(vs.SignatureError):
            vs.load_public_key(pem)


def test_download_with_one_valid_entry_passes(tmp_path: Path) -> None:
    key, pem = _new_key()
    other, _ = _new_key()
    payload = _simple_signing(STUDIO_DIGEST, STUDIO_REFERENCE)
    (tmp_path / "key.pub").write_bytes(pem)
    lines = [
        _download_line(payload, _sign(other, payload)),
        _download_line(payload, _sign(key, payload)),
    ]
    (tmp_path / "sig.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    result = _run(
        "--key", str(tmp_path / "key.pub"),
        "--digest", STUDIO_DIGEST,
        "--reference", STUDIO_REFERENCE,
        "--download", str(tmp_path / "sig.jsonl"),
    )  # fmt: skip
    assert result.returncode == 0, result.stderr
    assert "verified (1 of 2)" in result.stdout


@pytest.mark.parametrize(
    "content",
    [
        "",
        "not json\n",
        "[]\n",
        json.dumps({"Base64Signature": "QQ==", "Payload": "e30=", "Unknown": 1}) + "\n",
        json.dumps({"Base64Signature": "QQ=="}) + "\n",
        json.dumps({"Base64Signature": "QQ==", "Payload": "%%"}) + "\n",
    ],
)
def test_download_without_a_valid_entry_fails(tmp_path: Path, content: str) -> None:
    (tmp_path / "sig.jsonl").write_text(content, encoding="utf-8")
    result = _run(
        "--key", str(FIXTURE / "cosign.pub"),
        "--digest", FIXTURE_DIGEST,
        "--reference", FIXTURE_REFERENCE,
        "--download", str(tmp_path / "sig.jsonl"),
    )  # fmt: skip
    assert result.returncode == 1
    assert "Traceback" not in result.stderr


def test_command_with_payload_and_signature(tmp_path: Path) -> None:
    result = _run(
        "--key", str(FIXTURE / "cosign.pub"),
        "--digest", FIXTURE_DIGEST,
        "--reference", FIXTURE_REFERENCE,
        "--payload", str(FIXTURE / "payload.json"),
        "--signature", _fixture_signature(),
    )  # fmt: skip
    assert result.returncode == 0, result.stderr
    missing = _run(
        "--key", str(tmp_path / "missing.pub"),
        "--digest", FIXTURE_DIGEST,
        "--reference", FIXTURE_REFERENCE,
        "--payload", str(FIXTURE / "payload.json"),
        "--signature", _fixture_signature(),
    )  # fmt: skip
    assert missing.returncode == 1
    assert "Traceback" not in missing.stderr
