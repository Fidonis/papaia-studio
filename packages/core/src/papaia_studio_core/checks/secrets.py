"""Secret scanning (spec section 12): known token patterns plus entropy.

Apps must never contain credentials (principle 2): the platform injects every
downstream credential in the gateway. A credential found in a bundle is
therefore always a mistake and blocks promotion.

* Known formats (cloud keys, VCS tokens, private keys, JWTs, credentials in
  URLs) are ``block``.
* ``password = "..."``-style assignments and high-entropy string literals are
  ``warn``: they are often but not always secrets.
* Credential files (``.env``, private keys, ``.npmrc``...) are ``block`` by name.

Findings never include the matched value; reports are shown to people and
stored, and repeating a secret there would spread it further.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import PurePosixPath

from papaia_studio_core.checks.findings import CheckCode, Finding, Severity

__all__ = ["is_sensitive_filename", "scan_secrets", "shannon_entropy"]

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private_key", re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----")),
    ("cloud_access_key_id", re.compile(r"\b(?:AKIA|ASIA|AGPA|AIDA|AROA)[0-9A-Z]{16}\b")),
    ("vcs_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,255}\b")),
    ("vcs_fine_grained_token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,255}\b")),
    ("vcs_personal_token", re.compile(r"\bglpat-[A-Za-z0-9_\-]{20,}\b")),
    ("chat_token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}\b")),
    ("payment_live_key", re.compile(r"\b[rs]k_live_[A-Za-z0-9]{20,}\b")),
    ("cloud_api_key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("llm_api_key", re.compile(r"\bsk-[A-Za-z0-9][A-Za-z0-9_\-]{30,}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    ("storage_account_key", re.compile(r"AccountKey=[A-Za-z0-9+/=]{40,}")),
    ("npm_token", re.compile(r"\bnpm_[A-Za-z0-9]{36}\b")),
)
_URL_CREDENTIALS = re.compile(
    r"\b[a-z][a-z0-9+.\-]*://[^\s/:@'\"`<>]{1,128}:[^\s/@'\"`<>]{1,256}@[^\s/'\"`<>]+"
)
_ASSIGNMENT = re.compile(
    r"(?i)\b(?:pass(?:word|wd)?|pwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token"
    r"|client[_-]?secret|private[_-]?key)\b[\"']?\s*[:=]\s*[\"'`]([^\"'`\s]{8,})[\"'`]"
)
_PLACEHOLDER = re.compile(
    r"(?i)^(?:changeme|change[_-]?me|example|placeholder|dummy|test|secret|password|x+|\*+|<[^>]*>"
    r"|\$\{[^}]*\}|\{\{[^}]*\}\}|%[A-Z_]+%|your[_-].*|redacted)$"
)
_QUOTED_TOKEN = re.compile(r"[\"'`]([A-Za-z0-9+/=_\-]{24,256})[\"'`]")

_SENSITIVE_NAMES = frozenset(
    {
        ".env",
        ".npmrc",
        ".pypirc",
        ".netrc",
        ".git-credentials",
        "id_rsa",
        "id_dsa",
        "id_ecdsa",
        "id_ed25519",
        "credentials.json",
        "service-account.json",
        ".htpasswd",
    }
)
_SENSITIVE_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".kdbx", ".ppk")
#: Files whose content is legitimately full of high-entropy strings (hashes).
_ENTROPY_EXEMPT = frozenset(
    {"package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml"}
)


def is_sensitive_filename(path: str) -> bool:
    """Whether a file name indicates credential material or VCS metadata."""
    pure = PurePosixPath(path)
    name = pure.name.lower()
    if ".git" in pure.parts[:-1] or name in _SENSITIVE_NAMES:
        return True
    if name.startswith(".env.") and name not in {".env.example", ".env.sample", ".env.template"}:
        return True
    return name.endswith(_SENSITIVE_SUFFIXES)


def shannon_entropy(value: str) -> float:
    """Shannon entropy in bits per character."""
    if not value:
        return 0.0
    counts = Counter(value)
    length = len(value)
    return -sum((c / length) * math.log2(c / length) for c in counts.values())


_HEX_MIN_LENGTH = 32
_HEX_MIN_ENTROPY = 3.0
_MIXED_MIN_ENTROPY = 4.0


def _looks_random(token: str) -> bool:
    has_lower = any(c.islower() for c in token)
    has_upper = any(c.isupper() for c in token)
    has_digit = any(c.isdigit() for c in token)
    if re.fullmatch(r"[0-9a-f]+", token):
        return len(token) >= _HEX_MIN_LENGTH and shannon_entropy(token) > _HEX_MIN_ENTROPY
    classes = sum((has_lower, has_upper, has_digit))
    if classes < 3:  # noqa: PLR2004 - lower, upper and digit all present
        return False
    return shannon_entropy(token) > _MIXED_MIN_ENTROPY


def _line(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def scan_secrets(text: str, path: str) -> list[Finding]:
    """Scan one text file. Matched values are never part of a finding."""
    findings: list[Finding] = []
    for name, pattern in _PATTERNS:
        for match in pattern.finditer(text):
            findings.append(
                Finding(
                    Severity.BLOCK, CheckCode.SECRET_PATTERN, path, _line(text, match.start()), name
                )
            )
    for match in _URL_CREDENTIALS.finditer(text):
        password = match.group(0).split("://", 1)[1].split("@", 1)[0].split(":", 1)[1]
        if not _PLACEHOLDER.match(password):
            findings.append(
                Finding(
                    Severity.BLOCK,
                    CheckCode.SECRET_URL_CREDENTIALS,
                    path,
                    _line(text, match.start()),
                )
            )
    if PurePosixPath(path).name in _ENTROPY_EXEMPT:
        return findings
    for match in _ASSIGNMENT.finditer(text):
        if not _PLACEHOLDER.match(match.group(1)):
            findings.append(
                Finding(
                    Severity.WARN, CheckCode.SECRET_ASSIGNMENT, path, _line(text, match.start())
                )
            )
    blocked_lines = {f.line for f in findings if f.severity is Severity.BLOCK}
    for match in _QUOTED_TOKEN.finditer(text):
        if _line(text, match.start()) in blocked_lines:
            continue  # already reported as a known secret format
        if _looks_random(match.group(1)):
            findings.append(
                Finding(
                    Severity.WARN, CheckCode.SECRET_HIGH_ENTROPY, path, _line(text, match.start())
                )
            )
    return findings
