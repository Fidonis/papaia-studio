"""Names of the platform roles (spec section 4, IAM-04).

The control plane defines the roles with their meaning
(``papaia_studio_control_plane.roles.Role``); this module only carries the
names so that the gateway can keep every platform role out of downstream
tokens *by default* without depending on the control plane. A contract test
in the control plane keeps both lists identical.

Why a built-in deny-list: connector operators must not learn who holds a
governance role, and a downstream system that keys on role names must not
be steered by them. A deployment that forgets to configure
``PAPAIA_STUDIO_ROLE_DENYLIST`` therefore still strips all of them (MFR-06,
secure by default); the variable only adds further roles.
"""

from __future__ import annotations

__all__ = ["PLATFORM_ROLE_NAMES"]

PLATFORM_ROLE_NAMES: frozenset[str] = frozenset(
    {
        "platform_admin",
        "connector_admin",
        "killswitch",
        "privacy_coordinator",
        "iso_breakglass",
        "helpdesk",
        "qualification_admin",
        "inventory_admin",
        "works_council_reader",
        "dpo_reader",
        "auditor",
        "team_reviewer",
        "data_owner",
        "iso",
        "dpo",
        "works_council",
    }
)
