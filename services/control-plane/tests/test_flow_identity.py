"""Whom a downstream system sees, per source of the information-flow register."""

from __future__ import annotations

import pytest

from papaia_studio_control_plane.services.flows import downstream_identity
from papaia_studio_core.catalog import AuthMode, CatalogView, ConnectorEntry, ToolEntry
from papaia_studio_core.classes import DataClass
from papaia_studio_core.scopes import parse_scope

CATALOG = CatalogView.of(
    connectors=[
        ConnectorEntry.of("erp", [ToolEntry("orders", DataClass.INTERNAL)]),
        ConnectorEntry.of("hr", [ToolEntry("staff", DataClass.EMPLOYEE)], AuthMode.TOKEN_EXCHANGE),
        ConnectorEntry.of(
            "old", [ToolEntry("list", DataClass.INTERNAL)], AuthMode.LEGACY_PASSTHROUGH
        ),
    ]
)


@pytest.mark.parametrize(
    ("scope", "expected"),
    [
        ("tool:erp/orders:read", ("gateway_sts", "user")),
        ("tool:hr/staff:read", ("token_exchange", "user")),
        ("tool:old/list:read", ("legacy_passthrough", "user")),
        ("view:open-orders", ("service_view", "service")),
        ("tool:unknown/x:read", (None, None)),
        ("store:notes", (None, None)),
    ],
)
def test_downstream_identity(scope: str, expected: tuple[str | None, str | None]) -> None:
    assert downstream_identity(parse_scope(scope), CATALOG) == expected
