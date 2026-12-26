"""The platform four-eyes setting (E-18): read from the catalogue, never kept by Studio."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from papaia_studio_core.four_eyes import (
    FOUR_EYES_DEFAULT,
    KIT_SELF_REVIEW_CODE,
    SELF_APPROVAL_FLAG,
    SELF_REVIEW_CODE,
    FourEyesSetting,
    read_four_eyes,
    self_approval_detail,
    standalone_four_eyes,
    waivable,
)
from papaia_studio_core.messages import message
from papaia_studio_core.platform_services import load_catalogue
from papaia_studio_core.presets import PresetError, parse_preset
from papaia_studio_core.security_profile import SecurityProfile
from papaia_studio_core.sod import SodViolation

STANDARD = SecurityProfile.STANDARD
KRITIS = SecurityProfile.KRITIS
PRESETS = Path(__file__).resolve().parents[1] / "src" / "papaia_studio_core" / "presets"
EXAMPLE = (
    Path(__file__).resolve().parents[3]
    / "docs"
    / "contracts"
    / "examples"
    / "platform-services.example.json"
)


def _catalogue(**extra: Any) -> bytes:
    """A catalogue the kit accepts, without services and without the setting."""
    example: dict[str, Any] = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    document: dict[str, Any] = {
        key: example[key] for key in ("format", "addon_api", "identity", "models")
    }
    document.update(generated_at="2026-11-22T10:00:00Z", services=[])
    document.update(extra)
    return json.dumps(document).encode()


def test_constants_follow_the_kit_contract() -> None:
    assert FOUR_EYES_DEFAULT == "off"
    assert SELF_APPROVAL_FLAG == "selbstfreigabe"
    assert SELF_REVIEW_CODE == "STUDIO-REVIEW-001"
    assert KIT_SELF_REVIEW_CODE == "PK-REVIEW-SELF"


def test_default_is_off_in_standard() -> None:
    setting = read_four_eyes(_catalogue(), STANDARD)
    assert setting == FourEyesSetting("off", "catalog")
    assert setting.required is False


@pytest.mark.parametrize("value", ["on", "off"])
def test_catalogue_value_is_used_in_standard(value: str) -> None:
    setting = read_four_eyes(_catalogue(approvals={"four_eyes": value}), STANDARD)
    assert setting.value == value
    assert setting.source == "catalog"
    assert setting.required is (value == "on")


def test_explicit_standard_profile_in_catalogue_keeps_the_value() -> None:
    data = _catalogue(security_profile="standard", approvals={"four_eyes": "off"})
    assert read_four_eyes(data, STANDARD).value == "off"


@pytest.mark.parametrize("stated", ["off", None])
def test_kritis_is_always_on(stated: str | None) -> None:
    approvals = {} if stated is None else {"approvals": {"four_eyes": stated}}
    # Studio's own profile kritis wins over any catalogue value.
    assert read_four_eyes(_catalogue(**approvals), KRITIS) == FourEyesSetting("on", "kritis")
    # A kritis catalogue wins over Studio's standard profile.
    data = _catalogue(security_profile="kritis", **approvals)
    assert read_four_eyes(data, STANDARD) == FourEyesSetting("on", "kritis")
    # Without any catalogue kritis still means on.
    assert read_four_eyes(None, KRITIS) == FourEyesSetting("on", "kritis")


@pytest.mark.parametrize(
    "data",
    [
        None,
        b"",
        b"not json",
        b"[]",
        "ü".encode("latin-1"),
        json.dumps({"format": "something/else", "services": []}).encode(),
        _catalogue(security_profile="Kritis"),
        _catalogue(security_profile="kritisch"),
        _catalogue(security_profile=1),
        _catalogue(approvals={"four_eyes": "OFF"}),
        _catalogue(approvals={"four_eyes": False}),
        _catalogue(approvals={"four_eyes": "off\n"}),
        _catalogue(approvals={"four_eyes": ""}),
        _catalogue(approvals={"four_eyes": None}),
        _catalogue(approvals={"four_eyes": "off", "extra": True}),
        _catalogue(approvals={"single_admin_exception": True}),
        _catalogue(approvals="off"),
        _catalogue(approvals=None),
        b" " * (1024 * 1024 + 1),
    ],
)
def test_anything_unreadable_fails_closed(data: bytes | None) -> None:
    setting = read_four_eyes(data, STANDARD)
    assert setting == FourEyesSetting("on", "unavailable")
    assert setting.required is True


def test_only_person_violations_are_waived() -> None:
    assert waivable(
        (
            SodViolation.APPROVER_IS_REQUESTER,
            SodViolation.APPROVER_IS_AUTHOR,
            SodViolation.APPROVER_AUTHORED_FORK_ORIGIN,
            SodViolation.LINKED_ACCOUNT,
            SodViolation.DELEGATED_BY_INVOLVED_PERSON,
        )
    )
    # A functional account never approves, whatever the setting says.
    assert not waivable((SodViolation.APPROVER_IS_AUTHOR, SodViolation.NON_PERSONAL_ACCOUNT))
    assert not waivable(())


def test_self_approval_detail_only_while_off() -> None:
    off = FourEyesSetting("off", "catalog")
    on = FourEyesSetting("on", "catalog")
    assert self_approval_detail(off, self_approval=True) == {"selbstfreigabe": True}
    assert self_approval_detail(off, self_approval=False) == {}
    with pytest.raises(ValueError, match="four eyes"):
        self_approval_detail(on, self_approval=True)
    assert self_approval_detail(on, self_approval=False) == {}


def test_self_review_message_names_the_second_person() -> None:
    assert message("review.self", "de") == (
        "Sie können Ihre eigene Version nicht prüfen. Es wurde nichts geändert. "
        "Bitten Sie eine zweite Person mit der Rolle Studio-Prüfer um die Prüfung."
    )
    assert "second person" in message("review.self", "en")


@pytest.mark.parametrize("path", sorted(PRESETS.glob("*.yaml")), ids=lambda p: p.stem)
def test_presets_carry_no_four_eyes_rule_of_their_own(path: Path) -> None:
    """E-18, S-14 Nr. 3: the size profile switches nothing about four eyes."""
    text = path.read_text(encoding="utf-8").lower()
    for word in ("four_eyes", "four-eyes", "four eyes", "approvals", "single_admin", "self_review"):
        assert word not in text, f"{path.name} mentions {word!r}"
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    document["approvals"] = {"four_eyes": "off"}
    with pytest.raises(PresetError):
        parse_preset(yaml.safe_dump(document))


def test_the_services_reader_accepts_the_setting() -> None:
    """Offered sources keep syncing from a catalogue that states the setting."""
    data = _catalogue(security_profile="standard", approvals={"four_eyes": "on"})
    assert load_catalogue(data).services == ()
    with pytest.raises(ValueError, match="approvals"):
        load_catalogue(_catalogue(approvals={"single_admin_exception": True}))


@pytest.mark.parametrize("value", ["on", "off"])
def test_without_the_platform_the_operator_decides_except_under_kritis(value: Any) -> None:
    assert standalone_four_eyes(value, STANDARD) == FourEyesSetting(value, "standalone")
    assert standalone_four_eyes(value, KRITIS) == FourEyesSetting("on", "kritis")
