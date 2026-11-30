"""Image scan gate: fixable findings block, the rest is reported (PLT-36-A4, PLT-38-A1).

Reads the complete Trivy JSON report (every severity, fixed and unfixed) of one
image and one platform and decides:

- a CRITICAL or HIGH finding with a non-empty ``FixedVersion`` fails the gate,
  unless a valid third-party entry of the exception file covers it;
- a CRITICAL or HIGH finding without a fix passes and is listed (output,
  ``--no-fix`` file, ``--summary`` table);
- MEDIUM, LOW and UNKNOWN are counted, not gated.

Exception entries (``.trivyignore.yaml``, docs/operations/release.md) only
exist for third-party images whose distribution already ships the fix while
the upstream image is not rebuilt yet. Each entry names the image by digest
(``repository@sha256:<hex>``, pinned in the add-on bundle), the package, the
finding id, a reason, ``added``, ``expires`` (at most 14 days later) and the
security officer's countersignature (``pending`` until signed; a release run,
``--release``, refuses an entry that is still pending). The gate
refuses an entry without a digest, with a longer term, for a digest that is no
longer pinned, for an own image, or one that covers a finding without a fix;
an expired or refused entry fails the run.

Only ids, packages, versions and severities are printed; titles and
descriptions of the report never are. A list of fixed versions
(``1.24.13, 1.25.7``) is printed as one field (``1.24.13,1.25.7``). Exit
code 0 = pass, 1 = fixable finding or refused/expired entry, 2 = unreadable or
malformed input.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import yaml
from release_check import ADDON_DIR, OWN_PREFIX, third_party_images

GATED = ("CRITICAL", "HIGH")
COUNTED = ("MEDIUM", "LOW", "UNKNOWN")
SEVERITIES = frozenset(GATED + COUNTED)
MAX_TERM = timedelta(days=14)
MAX_TEXT = 1000
SCHEMA_VERSION = 2
MAX_REPORT_BYTES = 512 * 1024 * 1024
ENTRY_FIELDS = frozenset(
    {"id", "image", "package", "reason", "added", "expires", "countersignature"}
)

# Printable ASCII without blanks: nothing from a report can start a new log
# line or a workflow command.
TOKEN = re.compile(r"[\x21-\x7e]{1,256}")
# A version, or the list of versions Trivy writes for language packages
# ("1.24.13, 1.25.7"): printable tokens without commas, joined by ", ".
# No control characters, no line breaks and no "::" (no workflow command).
VERSION_ITEM = r"(?:(?!::)[\x21-\x2b\x2d-\x7e]){1,128}"
VERSIONS = re.compile(rf"{VERSION_ITEM}(?:, {VERSION_ITEM}){{0,31}}")
MAX_VERSIONS_TEXT = 512
VULN_ID = re.compile(r"[A-Za-z][A-Za-z0-9]*-[A-Za-z0-9._:-]{1,96}")
PACKAGE = re.compile(r"[A-Za-z0-9@][A-Za-z0-9.+_:/@~-]{0,213}")
REPOSITORY = r"[a-z0-9][a-z0-9./_-]{0,254}"
DIGEST = r"sha256:[0-9a-f]{64}"
IMAGE_REF = re.compile(
    rf"(?P<repo>{REPOSITORY})(?::(?P<tag>[A-Za-z0-9_][A-Za-z0-9_.-]{{0,127}}))?(?:@(?P<digest>{DIGEST}))?"
)
ENTRY_IMAGE = re.compile(rf"(?P<repo>{REPOSITORY})@(?P<digest>{DIGEST})")
PLATFORM = re.compile(r"[a-z0-9]{1,16}/[a-z0-9]{1,16}(?:/v[0-9])?")
ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
SUMMARY_HEADER = (
    "| Image | Platform | Failing | Excepted | Without fix | Medium | Low | Unknown |\n"
    "|---|---|---|---|---|---|---|---|\n"
)


class GateError(Exception):
    """Unreadable or malformed input; the gate fails closed (exit 2)."""


@dataclass(frozen=True, order=True)
class Finding:
    vuln_id: str
    package: str
    installed: str
    fixed: str
    severity: str

    def line(self) -> str:
        fixed = f" fixed in {self.fixed}" if self.fixed else ""
        return f"{self.severity} {self.vuln_id} {self.package} {self.installed}{fixed}"


@dataclass(frozen=True)
class Entry:
    vuln_id: str
    image: str
    package: str
    added: date
    expires: date
    countersignature: str


# --- report -----------------------------------------------------------------


def _token(value: object, where: str, pattern: re.Pattern[str] = TOKEN) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise GateError(f"{where}: unexpected value")
    return value


def _versions(value: object, where: str) -> str:
    """A validated version (list), normalised to one field: ``1.24.13,1.25.7``."""
    if not isinstance(value, str) or len(value) > MAX_VERSIONS_TEXT:
        raise GateError(f"{where}: unexpected value")
    return ",".join(_token(value, where, VERSIONS).split(", "))


def load_report(path: Path) -> list[Finding]:
    """Every finding of a Trivy JSON report (schema 2), once, validated."""
    try:
        if path.stat().st_size > MAX_REPORT_BYTES:
            raise GateError(f"{path}: report larger than {MAX_REPORT_BYTES} bytes")
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GateError(f"{path}: not a readable JSON report ({type(exc).__name__})") from None
    if not isinstance(data, dict) or data.get("SchemaVersion") != SCHEMA_VERSION:
        raise GateError(f"{path}: not a Trivy JSON report of schema version 2")
    results = data.get("Results", [])
    if not isinstance(results, list):
        raise GateError(f"{path}: Results is not a list")
    findings: set[Finding] = set()
    for r_index, result in enumerate(results):
        if not isinstance(result, dict):
            raise GateError(f"{path}: result {r_index} is not an object")
        vulns = result.get("Vulnerabilities") or []
        if not isinstance(vulns, list):
            raise GateError(f"{path}: result {r_index}: Vulnerabilities is not a list")
        for v_index, vuln in enumerate(vulns):
            where = f"{path}: result {r_index}, finding {v_index}"
            if not isinstance(vuln, dict):
                raise GateError(f"{where}: not an object")
            severity = vuln.get("Severity")
            if severity not in SEVERITIES:
                raise GateError(f"{where}: unknown severity")
            fixed = vuln.get("FixedVersion") or ""
            findings.add(
                Finding(
                    vuln_id=_token(vuln.get("VulnerabilityID"), f"{where}: id", VULN_ID),
                    package=_token(vuln.get("PkgName"), f"{where}: package", PACKAGE),
                    installed=_versions(
                        vuln.get("InstalledVersion"), f"{where}: installed version"
                    ),
                    fixed=_versions(fixed, f"{where}: fixed version") if fixed else "",
                    severity=str(severity),
                )
            )
    return sorted(findings)


# --- exceptions ---------------------------------------------------------------


def pinned_third_party(root: Path) -> frozenset[str]:
    """``repository@digest`` of every third-party image pinned in the add-on bundle."""
    compose_file = root / ADDON_DIR / "docker-compose.yml"
    try:
        compose = yaml.safe_load(compose_file.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise GateError(f"{compose_file}: unreadable ({type(exc).__name__})") from None
    if not isinstance(compose, dict):
        raise GateError(f"{compose_file}: not a Compose file")
    pinned = set()
    for ref in third_party_images(compose):
        match = IMAGE_REF.fullmatch(ref)
        if match and match.group("digest"):
            pinned.add(f"{match.group('repo')}@{match.group('digest')}")
    return frozenset(pinned)


def _date(value: object) -> date | None:
    if isinstance(value, date):
        return value
    if isinstance(value, str) and ISO_DATE.fullmatch(value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None
    return None


class EntryRefusedError(Exception):
    """An exception entry the gate does not accept (it waives nothing, the run fails)."""


def _shape(raw: object) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise EntryRefusedError("not a mapping")
    keys = {str(key) for key in raw}
    if keys - ENTRY_FIELDS:
        raise EntryRefusedError(f"unknown fields {sorted(keys - ENTRY_FIELDS)}")
    if ENTRY_FIELDS - keys:
        raise EntryRefusedError(f"missing fields {sorted(ENTRY_FIELDS - keys)}")
    if not isinstance(raw["id"], str) or not VULN_ID.fullmatch(raw["id"]):
        raise EntryRefusedError("id is not a finding id")
    if not isinstance(raw["package"], str) or not PACKAGE.fullmatch(raw["package"]):
        raise EntryRefusedError("package is not a package name")
    for name in ("reason", "countersignature"):
        value = raw[name]
        if not isinstance(value, str) or not value.strip() or len(value) > MAX_TEXT:
            raise EntryRefusedError(
                f"{name} must be a non-empty text of at most {MAX_TEXT} characters"
            )
    return {str(key): value for key, value in raw.items()}


def _image(image: object, pinned: frozenset[str]) -> str:
    if not isinstance(image, str) or not ENTRY_IMAGE.fullmatch(image):
        raise EntryRefusedError("image must be repository@sha256:<digest> (one image digest)")
    if image.startswith(OWN_PREFIX):
        raise EntryRefusedError("an own image takes no exception for a finding with a fix")
    if image not in pinned:
        raise EntryRefusedError(f"{image} is not pinned in {ADDON_DIR}/docker-compose.yml")
    return image


def _term(raw_added: object, raw_expires: object, today: date) -> tuple[date, date]:
    added, expires = _date(raw_added), _date(raw_expires)
    if added is None or expires is None:
        raise EntryRefusedError("added and expires must be dates (YYYY-MM-DD)")
    if added > today:
        raise EntryRefusedError("added lies in the future")
    if expires < added or expires - added > MAX_TERM:
        raise EntryRefusedError("expires must be at most 14 days after added")
    if expires < today:
        raise EntryRefusedError(f"expired on {expires.isoformat()}")
    return added, expires


def _entry(raw: object, pinned: frozenset[str], today: date, release: bool) -> Entry:
    """The validated entry; raises EntryRefusedError."""
    fields = _shape(raw)
    try:
        image = _image(fields["image"], pinned)
        added, expires = _term(fields["added"], fields["expires"], today)
        if release and fields["countersignature"].strip().lower() == "pending":
            raise EntryRefusedError(
                "countersignature pending; a release needs the security officer's countersignature"
            )
    except EntryRefusedError as exc:
        raise EntryRefusedError(f"({fields['id']}) {exc}") from None
    return Entry(
        fields["id"], image, fields["package"], added, expires, fields["countersignature"].strip()
    )


def load_exceptions(
    path: Path, pinned: frozenset[str], today: date, release: bool = False
) -> tuple[list[Entry], list[str]]:
    """Valid entries and refusals of the exception file."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise GateError(f"{path}: unreadable ({type(exc).__name__})") from None
    if not isinstance(data, dict) or set(data) - {"vulnerabilities"}:
        raise GateError(f"{path}: only the key 'vulnerabilities' is allowed")
    raw_entries = data.get("vulnerabilities") or []
    if not isinstance(raw_entries, list):
        raise GateError(f"{path}: vulnerabilities is not a list")
    entries: list[Entry] = []
    refusals: list[str] = []
    for index, raw in enumerate(raw_entries):
        try:
            entries.append(_entry(raw, pinned, today, release))
        except EntryRefusedError as exc:
            refusals.append(f"exception {index} {exc}")
    return entries, refusals


# --- decision -----------------------------------------------------------------


@dataclass
class Decision:
    failing: list[Finding]
    excepted: list[tuple[Finding, Entry]]
    no_fix: list[Finding]
    counted: dict[str, int]
    refusals: list[str]
    unused: list[Entry]


def decide(findings: list[Finding], entries: list[Entry], image_key: str | None) -> Decision:
    """Apply the rule to the findings of one image (``image_key``: repository@digest)."""
    mine = [entry for entry in entries if image_key is not None and entry.image == image_key]
    used: set[int] = set()
    decision = Decision([], [], [], dict.fromkeys(COUNTED, 0), [], [])
    for finding in findings:
        if finding.severity not in GATED:
            decision.counted[finding.severity] += 1
            continue
        covering = [
            (i, e)
            for i, e in enumerate(mine)
            if e.vuln_id == finding.vuln_id and e.package == finding.package
        ]
        if not finding.fixed:
            decision.no_fix.append(finding)
            for i, entry in covering:
                used.add(i)
                decision.refusals.append(
                    f"exception {entry.vuln_id} {entry.package}: covers a finding without a fix;"
                    " remove it, the report lists the finding"
                )
            continue
        if covering:
            used.update(i for i, _ in covering)
            decision.excepted.append((finding, covering[0][1]))
        else:
            decision.failing.append(finding)
    decision.unused = [entry for i, entry in enumerate(mine) if i not in used]
    return decision


def _image_key(image: str) -> str | None:
    match = IMAGE_REF.fullmatch(image)
    if match is None or not match.group("digest"):
        return None
    return f"{match.group('repo')}@{match.group('digest')}"


def _append(path: Path, text: str, header: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    with path.open("a", encoding="utf-8") as handle:
        if header and header not in existing:
            handle.write(("\n" if existing and not existing.endswith("\n") else "") + header)
        handle.write(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--report", type=Path, required=True, help="Trivy JSON report")
    parser.add_argument("--image", required=True, help="the scanned image reference")
    parser.add_argument("--platform", required=True, help="the scanned platform, e.g. linux/amd64")
    parser.add_argument("--exceptions", type=Path, required=True, help="the exception file")
    parser.add_argument(
        "--no-fix", type=Path, required=True, help="list of findings without a fix (appended)"
    )
    parser.add_argument("--summary", type=Path, help="Markdown table of the counts (appended)")
    parser.add_argument(
        "--release",
        action="store_true",
        help="release run: refuse exception entries whose countersignature is still pending",
    )
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args(argv)
    label = "scan-gate"
    try:
        image = _token(args.image, "--image")
        if not IMAGE_REF.fullmatch(image):
            raise GateError("--image: not an image reference")
        platform = _token(args.platform, "--platform", PLATFORM)
        today = date.today()
        entries, refusals = load_exceptions(
            args.exceptions, pinned_third_party(args.root), today, args.release
        )
        findings = load_report(args.report)
    except GateError as exc:
        print(f"{label}: {exc}", file=sys.stderr)
        return 2
    decision = decide(findings, entries, _image_key(image))
    refusals += decision.refusals
    where = f"{label}: {image} ({platform})"
    for finding in decision.failing:
        print(f"{where}: FAIL {finding.line()}")
    for finding, entry in decision.excepted:
        signed = entry.countersignature.lower() != "pending"
        print(
            f"{where}: EXCEPTED {finding.line()} until {entry.expires.isoformat()}"
            f" (countersignature: {'signed' if signed else 'pending'})"
        )
    for finding in decision.no_fix:
        print(f"{where}: NO FIX {finding.line()}")
    for entry in decision.unused:
        print(f"{where}: exception {entry.vuln_id} {entry.package} matches no finding; remove it")
    for refusal in refusals:
        print(f"{label}: REFUSED {refusal}")
    counted = decision.counted
    print(
        f"{where}: {len(decision.failing)} failing, {len(decision.excepted)} excepted,"
        f" {len(decision.no_fix)} without fix; medium {counted['MEDIUM']},"
        f" low {counted['LOW']}, unknown {counted['UNKNOWN']}"
    )
    _append(
        args.no_fix,
        "".join(
            f"{image} {platform} {f.vuln_id} {f.package} {f.installed} {f.severity}\n"
            for f in decision.no_fix
        ),
    )
    if args.summary is not None:
        _append(
            args.summary,
            f"| {image} | {platform} | {len(decision.failing)} | {len(decision.excepted)}"
            f" | {len(decision.no_fix)} | {counted['MEDIUM']} | {counted['LOW']}"
            f" | {counted['UNKNOWN']} |\n",
            header="\n### Image scan\n\n" + SUMMARY_HEADER,
        )
    return 1 if decision.failing or refusals else 0


if __name__ == "__main__":
    sys.exit(main())
