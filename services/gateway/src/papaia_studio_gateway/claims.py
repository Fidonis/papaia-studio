"""Mapping of IdP claims to a papaia Studio identity (spec section 4).

The mapping is configuration, not code: claim names for groups, roles,
qualification, department, tenant, person id and account type come from
``PAPAIA_STUDIO_CLAIM_*``. The qualification source is either a claim (``ty_qual``
with values such as ``"Q3"``) or a group pattern written as
``group:<regex>`` whose first capture group is the level, for example
``group:^papaia-studio-q([0-4])$``.

Microsoft Entra ID omits the ``groups`` claim when a user is in too many
groups ("group overage") and instead sends ``_claim_names``/``_claim_sources``
(or ``hasgroups``). With ``PAPAIA_STUDIO_ENTRA_GROUP_OVERAGE=true`` the gateway then
asks Microsoft Graph for the user's group ids with the user's access token.
Without the flag, an overage is treated as "no groups", which is the fail
closed reading: groups only ever grant rights.

Role names of the platform (``studio-admin``, ``studio-reviewer``,
``papaia-auditor``) are translated to Studio's own roles in exactly one place,
:data:`BASE_ROLES`, before anything else sees the roles (ADR-0091).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from types import MappingProxyType
from typing import Any, Final

import httpx
import jwt

from papaia_studio_core.principal import AccountType, Principal
from papaia_studio_core.qualification import Evidence, EvidenceSource, QualificationLevel

__all__ = [
    "BASE_ROLES",
    "ClaimMapping",
    "ClaimMappingError",
    "GraphGroupResolver",
    "Identity",
    "complete_groups",
    "map_claims",
    "studio_roles",
    "subject_in_token",
    "subject_of",
]

_MAX_GROUPS = 2_000
_MAX_ITEM_LENGTH = 255
_TENANT_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")
_LOCALE_PATTERN = re.compile(r"^[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{2,8}){0,3}$")
# person_id is the identity provider's user id, shared by the suite (CORE-P01):
# 1 to 255 printable ASCII characters without spaces or quotes.
_PERSON_ID_PATTERN = re.compile(r"[!#-~]{1,255}")


#: Role of the platform (or an older shipped name) -> Studio's roles.
#:
#: ``studio-member`` and ``studio-author`` are missing on purpose: they give no
#: administrative role. So are the duty roles: whoever administers Studio must
#: not thereby stop apps, resolve pseudonyms or approve as data protection
#: officer, information security officer, works council or data owner. Those
#: roles are assigned to named people under their own names.
BASE_ROLES: Final[Mapping[str, frozenset[str]]] = MappingProxyType(
    {
        "studio-reviewer": frozenset({"team_reviewer"}),
        "reviewer": frozenset({"team_reviewer"}),
        "studio-admin": frozenset({"platform_admin", "connector_admin", "inventory_admin"}),
        "papaia-auditor": frozenset({"auditor"}),
    }
)


#: Names translated in the papaia stack only. In a company's own identity
#: provider ``reviewer`` may be a role of any other software; there it must not
#: turn into the right to approve releases.
_SUITE_ONLY: Final = frozenset({"reviewer"})


def studio_roles(roles: Iterable[str], *, suite: bool = False) -> frozenset[str]:
    """``roles`` plus what they mean in Studio; the original names stay."""
    held = frozenset(roles)
    known = held & BASE_ROLES.keys() - (frozenset() if suite else _SUITE_ONLY)
    return held.union(*(BASE_ROLES[name] for name in known))


class ClaimMappingError(ValueError):
    """The IdP claims cannot be mapped to a valid identity (login is refused)."""


#: The groups that carry a level in the papaia stack (add-on README, Keycloak checklist).
_SUITE_LEVEL_GROUP: Final = re.compile(r"/?papaia-studio-q([0-4])")


@dataclass(frozen=True, slots=True)
class ClaimMapping:
    """Configured claim names (see ``PAPAIA_STUDIO_CLAIM_*``)."""

    #: Claim holding the stable subject (S7). ``sub`` by default; Microsoft
    #: Entra ID deployments use ``oid``, because Entra's ``sub`` is pairwise
    #: (it differs per application) and would split one person into several.
    subject: str = "sub"
    groups: str = "groups"
    roles: str = "roles"
    qualification: str = "ty_qual"
    department: str | None = None
    tenant: str | None = None
    person_id: str | None = None
    account_type: str | None = None
    display_name: str = "name"
    locale: str = "locale"
    attributes: tuple[str, ...] = ()
    default_tenant: str = "default"
    entra_group_overage: bool = False
    #: The realm is the papaia stack's own (``PAPAIA_STUDIO_MODE=suite``).
    suite: bool = False

    @property
    def qualification_group_pattern(self) -> re.Pattern[str] | None:
        """Compiled ``group:<regex>`` pattern, if configured.

        In the papaia stack a group ``papaia-studio-q<level>`` counts beside the
        claim: a group is assigned in the manager, while the attribute behind the
        claim first needs an entry in the realm's user profile.
        """
        if not self.qualification.startswith("group:"):
            return _SUITE_LEVEL_GROUP if self.suite else None
        pattern = re.compile(self.qualification.removeprefix("group:"))
        if pattern.groups < 1:
            raise ValueError("qualification group pattern needs one capture group")
        return pattern


@dataclass(frozen=True, slots=True)
class Identity:
    """The mapped user as kept in the session.

    ``qualification`` is the level asserted by the IdP (claim or group), if
    any; stored evidence from the LMS or quiz lives in the control plane and is
    not needed at runtime, where only Q0 (use) matters.
    """

    sub: str
    tenant: str
    display_name: str
    locale: str
    groups: frozenset[str] = frozenset()
    roles: frozenset[str] = frozenset()
    qualification: QualificationLevel | None = None
    qualification_source: EvidenceSource | None = None
    attributes: Mapping[str, str] = field(default_factory=dict)
    person_id: str | None = None
    account_type: AccountType = AccountType.PERSONAL
    #: ``preferred_username`` and ``email`` of the IdP, kept for sources that
    #: enforce rights themselves (``user_context`` data sources, S5). The
    #: address also goes to the control plane with works-council requests,
    #: for the members' mail digest (ADR-0056); nowhere else.
    username: str | None = None
    email: str | None = None

    def principal(self, session_start: datetime) -> Principal:
        """Core principal; IdP-asserted qualification is valid from login on."""
        evidence: tuple[Evidence, ...] = ()
        if self.qualification is not None and self.qualification_source is not None:
            evidence = (Evidence(self.qualification, self.qualification_source, session_start),)
        return Principal(
            sub=self.sub,
            tenant=self.tenant,
            groups=self.groups,
            roles=self.roles,
            qualifications=evidence,
            attributes=dict(self.attributes),
            person_id=self.person_id,
            account_type=self.account_type,
        )

    def qualification_claims(self) -> list[dict[str, Any]]:
        """Evidence as forwarded in the control-plane assertion."""
        if self.qualification is None or self.qualification_source is None:
            return []
        return [{"level": int(self.qualification), "source": self.qualification_source.value}]

    def to_json(self) -> dict[str, Any]:
        """Serializable form for the session store (no tokens)."""
        return {
            "sub": self.sub,
            "tenant": self.tenant,
            "display_name": self.display_name,
            "locale": self.locale,
            "groups": sorted(self.groups),
            "roles": sorted(self.roles),
            "qualification": None if self.qualification is None else int(self.qualification),
            "qualification_source": (
                None if self.qualification_source is None else self.qualification_source.value
            ),
            "attributes": dict(sorted(self.attributes.items())),
            "person_id": self.person_id,
            "account_type": self.account_type.value,
            "username": self.username,
            "email": self.email,
        }

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> Identity:
        """Inverse of :meth:`to_json`."""
        qual = data.get("qualification")
        source = data.get("qualification_source")
        return cls(
            sub=str(data["sub"]),
            tenant=str(data["tenant"]),
            display_name=str(data["display_name"]),
            locale=str(data["locale"]),
            groups=frozenset(data.get("groups", ())),
            roles=frozenset(data.get("roles", ())),
            qualification=None if qual is None else QualificationLevel(int(qual)),
            qualification_source=None if source is None else EvidenceSource(source),
            attributes={str(k): str(v) for k, v in dict(data.get("attributes", {})).items()},
            person_id=data.get("person_id"),
            account_type=AccountType(data.get("account_type", AccountType.PERSONAL.value)),
            username=_optional_str(data.get("username")),
            email=_optional_str(data.get("email")),
        )


def _optional_str(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _single_string(value: Any) -> str | None:
    """A string claim, or the first element of a list claim (B-DEPT).

    Keycloak emits user attributes as one-element lists when the mapper is
    marked multivalued, and some directories always do. The first element is
    used; anything that is not a bounded, printable string is dropped.
    """
    if isinstance(value, list | tuple) and value:
        value = value[0]
    if (
        isinstance(value, str)
        and 0 < len(value) <= _MAX_ITEM_LENGTH
        and value.isprintable()
        and value == value.strip()
    ):
        return value
    return None


def current_claims(
    mapping: ClaimMapping, id_token: str, userinfo: Mapping[str, Any]
) -> dict[str, Any] | None:
    """Claims of a person after a refresh that brought no new ID token.

    ``userinfo`` was read with the fresh access token, so it is the state of
    now; ``id_token`` is the session's own, verified at sign-in, and only adds
    what userinfo does not repeat. Nothing that carries rights is taken from
    it: a group that is gone from userinfo is gone. ``None`` when userinfo
    names no right at all, because this provider then keeps them elsewhere.
    """
    names = [mapping.groups, mapping.roles, *mapping.attributes]
    if mapping.qualification_group_pattern is None:
        names.append(mapping.qualification)
    if mapping.department is not None:
        names.append(mapping.department)
    if all(_nested(userinfo, name) is None for name in names):
        return None
    try:
        signed_in = jwt.decode(id_token, options={"verify_signature": False})
    except jwt.InvalidTokenError:
        return None
    rights = {name.split(".")[0] for name in names}
    return {**{k: v for k, v in signed_in.items() if k not in rights}, **userinfo}


def subject_of(mapping: ClaimMapping, claims: Mapping[str, Any]) -> str:
    """The subject claim named by the mapping; raises when it is unusable."""
    sub = _nested(claims, mapping.subject)
    if not isinstance(sub, str) or not 0 < len(sub) <= _MAX_ITEM_LENGTH:
        raise ClaimMappingError("token has no usable subject")
    return sub


def _string_list(value: Any) -> list[str]:
    """Claim values as a list of bounded, printable strings (others dropped)."""
    if isinstance(value, str):
        items: Sequence[Any] = [value]
    elif isinstance(value, list | tuple):
        items = value
    else:
        return []
    result = []
    for item in items[:_MAX_GROUPS]:
        if (
            isinstance(item, str)
            and 0 < len(item) <= _MAX_ITEM_LENGTH
            and item.isprintable()
            and item == item.strip()
        ):
            result.append(item)
    return result


def subject_in_token(token: str, claim: str) -> str | None:
    """The subject claim ``claim`` of a JWT, read without verification; ``None`` if absent.

    Only for comparing a token the gateway holds with the person of its
    session; never for deciding who someone is.
    """
    try:
        claims = jwt.decode(token, options={"verify_signature": False})
    except jwt.InvalidTokenError:
        return None
    sub = _nested(claims, claim)
    return sub if isinstance(sub, str) and 0 < len(sub) <= _MAX_ITEM_LENGTH else None


def _nested(claims: Mapping[str, Any], path: str) -> Any:
    """Claim lookup with dotted paths (Keycloak puts roles in ``realm_access.roles``)."""
    current: Any = claims
    for part in path.split("."):
        if not isinstance(current, Mapping) or part not in current:
            return None
        current = current[part]
    return current


def has_group_overage(claims: Mapping[str, Any], groups_claim: str) -> bool:
    """True when Entra signals that groups were omitted from the token."""
    names = claims.get("_claim_names")
    if isinstance(names, Mapping) and groups_claim in names:
        return True
    return claims.get("hasgroups") is True


def _qualification(
    mapping: ClaimMapping, claims: Mapping[str, Any], groups: list[str]
) -> tuple[QualificationLevel | None, EvidenceSource | None]:
    if not mapping.qualification.startswith("group:"):
        raw = _nested(claims, mapping.qualification)
        if isinstance(raw, str | int) and not isinstance(raw, bool):
            try:
                return QualificationLevel.parse(raw), EvidenceSource.IDP_CLAIM
            except ValueError:
                # A level nobody can read is no level, whatever the groups say.
                return None, None
    pattern = mapping.qualification_group_pattern
    if pattern is not None:
        best: QualificationLevel | None = None
        for group in groups:
            # The stack's sign-in adds the name of every path. A group further down
            # the tree that merely bears the name of a level gives none.
            if mapping.suite and any(path.endswith("/" + group) for path in groups):
                continue
            match = pattern.fullmatch(group)
            if match is None:
                continue
            try:
                level = QualificationLevel.parse(match.group(1))
            except ValueError:
                continue
            best = level if best is None else max(best, level)
        return best, (EvidenceSource.IDP_GROUP if best is not None else None)
    return None, None


def _person_id(mapping: ClaimMapping, claims: Mapping[str, Any]) -> str | None:
    """The suite-wide person id, or ``None`` when not configured or absent.

    A token that carries a person id *and* ``client_id`` is refused: the user
    id mapper also fits a service account, and a service account must never
    count as a person for separation of duties (CORE-P01).
    """
    if not mapping.person_id:
        return None
    raw_person = _nested(claims, mapping.person_id)
    if raw_person is None:
        return None
    if isinstance(raw_person, bool) or not isinstance(raw_person, str | int):
        raise ClaimMappingError("token has an invalid person id")
    person_id = str(raw_person)
    if not _PERSON_ID_PATTERN.fullmatch(person_id):
        raise ClaimMappingError("token has an invalid person id")
    if claims.get("client_id") is not None:
        raise ClaimMappingError("token is both a person and a service")
    return person_id


def _with_names(groups: Iterable[str]) -> frozenset[str]:
    """``groups`` plus the name of every one given as a full path (``/Sales/Purchasing``)."""
    held = frozenset(groups)
    names = {g.rstrip("/").rpartition("/")[2] for g in held if g.startswith("/")} - {""}
    return held | names


def complete_groups(
    mapping: ClaimMapping, identity: Identity, known: Iterable[str] = ()
) -> Identity:
    """The identity of a token another module exchanged, with the groups Studio knows by name.

    Such a token is mapped by the exchanging module's client: it may carry no
    groups at all, or full paths. ``known`` are the groups of the person's last sign-in in
    the console; they count only when the token names none. A path adds the
    group's name. A level written as a group is read again from the result.
    """
    groups = _with_names(identity.groups or _string_list(list(known)))
    if groups == identity.groups:
        return identity
    completed = replace(identity, groups=groups)
    if identity.qualification is None and mapping.qualification_group_pattern is not None:
        level, source = _qualification(mapping, {}, sorted(groups))
        completed = replace(completed, qualification=level, qualification_source=source)
    return completed


def map_claims(  # noqa: PLR0912 - one branch per mapped claim
    mapping: ClaimMapping, claims: Mapping[str, Any], *, extra_groups: Sequence[str] | None = None
) -> Identity:
    """Map validated ID token (and userinfo) claims to an :class:`Identity`.

    ``extra_groups`` are groups resolved out of band (Entra overage); they
    replace the token's group claim.
    """
    sub = subject_of(mapping, claims)

    tenant = mapping.default_tenant
    if mapping.tenant:
        raw_tenant = _nested(claims, mapping.tenant)
        if not isinstance(raw_tenant, str) or not _TENANT_PATTERN.fullmatch(raw_tenant):
            raise ClaimMappingError("token has no valid tenant claim")
        tenant = raw_tenant

    groups = (
        _string_list(list(extra_groups))
        if extra_groups is not None
        else _string_list(_nested(claims, mapping.groups))
    )
    if mapping.suite:
        # The stack's client sends full paths, which name one group exactly; apps
        # and reviews name a team by its name.
        groups = sorted(_with_names(groups))
    roles = studio_roles(_string_list(_nested(claims, mapping.roles)), suite=mapping.suite)
    level, source = _qualification(mapping, claims, groups)

    attributes: dict[str, str] = {}
    if mapping.department:
        department = _single_string(_nested(claims, mapping.department))
        if department is not None:
            attributes["department"] = department
    for name in mapping.attributes:
        value = _nested(claims, name)
        if isinstance(value, bool):
            attributes[name] = "true" if value else "false"
        elif isinstance(value, str | int) and len(str(value)) <= _MAX_ITEM_LENGTH:
            attributes[name] = str(value)

    person_id = _person_id(mapping, claims)

    account_type = AccountType.PERSONAL
    if mapping.account_type:
        raw_account = _nested(claims, mapping.account_type)
        try:
            account_type = AccountType(str(raw_account).lower())
        except ValueError:
            # Unknown account kinds must not be treated as personal accounts:
            # only personal accounts may author or approve.
            account_type = AccountType.SHARED

    display = _nested(claims, mapping.display_name)
    if not isinstance(display, str) or not display.strip():
        display = (
            claims.get("preferred_username")
            if isinstance(claims.get("preferred_username"), str)
            else sub
        )
    locale = _nested(claims, mapping.locale)
    if not isinstance(locale, str) or not _LOCALE_PATTERN.fullmatch(locale):
        # Unknown: the console then falls back to the person's browser and the
        # deployment's default language instead of forcing English (UX-04).
        locale = ""

    return Identity(
        sub=sub,
        tenant=tenant,
        display_name=str(display)[:200],
        locale=locale.replace("_", "-"),
        groups=frozenset(groups),
        roles=roles,
        qualification=level,
        qualification_source=source,
        attributes=attributes,
        person_id=person_id,
        account_type=account_type,
        username=_single_string(claims.get("preferred_username")),
        # Only a verified address may name the person to a row-level-security
        # source: an IdP that lets people change their e-mail without
        # verification would otherwise let them read another person's rows
        # (RT-11, third review round).
        email=_single_string(claims.get("email")) if claims.get("email_verified") is True else None,
    )


class GraphGroupResolver:
    """Resolves Entra group overage through Microsoft Graph.

    Calls ``POST /me/getMemberObjects`` (transitive membership, security and
    Microsoft 365 groups) with the user's access token and follows
    ``@odata.nextLink`` pages up to a fixed bound. Only next links on the
    configured Graph host are followed, so a manipulated response cannot send
    the user's token elsewhere.
    """

    def __init__(self, http: httpx.AsyncClient, *, base_url: str, max_pages: int = 20) -> None:
        self._http = http
        self._base = base_url.rstrip("/")
        self._origin = httpx.URL(self._base).copy_with(path="/", query=None, fragment=None)
        self._max_pages = max_pages

    async def groups(self, access_token: str) -> list[str]:
        """Group object ids of the token's user."""
        headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
        url = f"{self._base}/me/getMemberObjects"
        response = await self._http.post(url, json={"securityEnabledOnly": False}, headers=headers)
        result: list[str] = []
        for _ in range(self._max_pages):
            if response.status_code != 200:  # noqa: PLR2004
                raise ClaimMappingError("group overage could not be resolved")
            try:
                body = response.json()
            except ValueError as exc:
                raise ClaimMappingError("group overage response is not JSON") from exc
            values = body.get("value") if isinstance(body, dict) else None
            result.extend(_string_list(values))
            next_link = body.get("@odata.nextLink") if isinstance(body, dict) else None
            if not isinstance(next_link, str):
                return result[:_MAX_GROUPS]
            target = httpx.URL(next_link)
            if (target.scheme, target.host, target.port) != (
                self._origin.scheme,
                self._origin.host,
                self._origin.port,
            ):
                raise ClaimMappingError("group overage pagination left the Graph host")
            response = await self._http.get(target, headers=headers)
        raise ClaimMappingError("group overage has too many pages")
