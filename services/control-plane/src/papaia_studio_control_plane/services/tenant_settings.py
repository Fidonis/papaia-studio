"""Tenant settings: platform behaviour an administrator may tune (ADR-0023).

Stored as the configuration document ``tenant-settings/default`` so that the
same change path (console, ``papaia-studio admin apply``, trail event, four-eyes
where needed) covers them. Absent settings mean the defaults below, which
are the safe choice: anomalies are reported and the app owners and the
security role are notified, but nothing is stopped automatically.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.models import ConfigDocument

__all__ = [
    "LINK_HOST_PATTERN",
    "SETTINGS_COLLECTION",
    "SETTINGS_NAME",
    "TenantSettings",
    "load_tenant_settings",
]

#: Same grammar as the SDK's ``isHostPattern`` (lower-case DNS names, optional ``*.``).
LINK_HOST_PATTERN = r"^(?:\*\.)?(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}$"

LinkHost = Annotated[str, Field(max_length=253, pattern=LINK_HOST_PATTERN)]

SETTINGS_COLLECTION = "tenant-settings"
SETTINGS_NAME = "default"


class TenantSettings(BaseModel):
    """Per-tenant settings (validated; unknown keys are refused)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    display_name: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    default_locale: Literal["de", "en"] = "de"
    support_contact: Annotated[str, Field(min_length=3, max_length=255)] | None = None
    #: What happens when the gateway reports an anomaly of severity ``high``
    #: or ``critical`` for an app: ``notify`` only, ``freeze`` (no changes,
    #: app keeps running) or ``kill`` (app kill switch; a person with the
    #: ``killswitch`` role must confirm it like any other switch).
    anomaly_response: Literal["notify", "freeze", "kill"] = "notify"
    #: Factor over the 14-day baseline at which the gateway reports a volume spike.
    anomaly_spike_factor: Annotated[float, Field(ge=2.0, le=100.0)] = 5.0
    #: Rows per app and day that connectors and views may return in total
    #: (information-flow volume budget); ``None`` disables the budget.
    app_daily_row_budget: Annotated[int, Field(ge=1, le=100_000_000)] | None = None
    #: Rows per user, app and day; ``None`` disables the budget.
    user_daily_row_budget: Annotated[int, Field(ge=1, le=10_000_000)] | None = None
    #: External links apps may ask the shell to open (``ui.openLink``,
    #: ADR-0010): ``host.example`` matches that host, ``*.host.example`` every
    #: subdomain. Empty (the default) refuses every external link.
    link_allow_hosts: Annotated[list[LinkHost], Field(max_length=200)] = []
    #: Offer the bare origin (``https://host/``) of hosts not on the list;
    #: path, query and fragment are dropped because they can carry app data.
    link_allow_unlisted: bool = False
    security_event_retention_days: Annotated[int, Field(ge=30, le=3650)] = 365
    problem_report_retention_days: Annotated[int, Field(ge=7, le=3650)] = 180
    #: Organisation size profile (M9, ADR-0037); chosen through
    #: ``PUT /api/v1/admin/profile``, which proposes the mapped preset.
    size_profile: Literal["small", "professional", "midsize", "large"] | None = None
    works_council_present: bool = False
    #: Role name or mail address told about overdue post-reviews (M9).
    escalation_contact: Annotated[str, Field(min_length=3, max_length=255)] | None = None
    #: Mail domains of the organisation; recipients elsewhere are external (S12).
    internal_mail_domains: Annotated[list[LinkHost], Field(max_length=50)] = []


async def load_tenant_settings(session: AsyncSession, tenant: str) -> TenantSettings:
    """Settings of ``tenant`` (defaults when none were applied)."""
    row = (
        await session.execute(
            select(ConfigDocument.spec).where(
                ConfigDocument.tenant_id == tenant,
                ConfigDocument.collection == SETTINGS_COLLECTION,
                ConfigDocument.name == SETTINGS_NAME,
            )
        )
    ).scalar_one_or_none()
    return TenantSettings.model_validate(row or {})


_RESPONSE_STRENGTH = {"notify": 0, "freeze": 1, "kill": 2}


def _budget_weaker(old: int | None, new: int | None) -> bool:
    """A budget gets weaker when it is removed or raised."""
    return old is not None and (new is None or new > old)


def weakens_protection(old: TenantSettings, new: TenantSettings) -> bool:
    """``True`` when ``new`` opens a path out of the platform that ``old`` kept closed.

    New external link hosts, offering unlisted origins, higher or removed
    volume budgets and a softer anomaly response all let more data leave
    through apps; one administrator (or a stolen CLI token) must not be able to
    do that alone (SR-02, ADR-0030). Tightening applies directly.
    """
    return (
        bool(set(new.link_allow_hosts) - set(old.link_allow_hosts))
        or (new.link_allow_unlisted and not old.link_allow_unlisted)
        or _budget_weaker(old.app_daily_row_budget, new.app_daily_row_budget)
        or _budget_weaker(old.user_daily_row_budget, new.user_daily_row_budget)
        or _RESPONSE_STRENGTH[new.anomaly_response] < _RESPONSE_STRENGTH[old.anomaly_response]
        # A new internal domain turns its recipients from external into
        # internal mail, which lets higher classes reach them (S12).
        or bool(set(new.internal_mail_domains) - set(old.internal_mail_domains))
    )
