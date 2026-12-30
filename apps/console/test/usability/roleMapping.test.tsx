/**
 * "Rollen-Zuordnung" (usability review 0.4.0): a read-only page that shows
 * which role or group of the identity provider leads to which right, found
 * by searching for roles or the identity provider.
 */
import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { PLATFORM_ROLES } from "../../src/features/admin/permissions";
import { axe, renderApp, sessionWith } from "../utils";

const ADMIN = sessionWith([PLATFORM_ROLES.platformAdmin], 4);
const MAPPING = {
  claims: { roles: "roles", groups: "groups", qualification: "ty_qual" },
  qualification_group: null,
  suite: false,
  translations: [{ idp_role: "studio-admin", studio_roles: ["connector_admin", "inventory_admin", "platform_admin"] }],
};
const RBAC = {
  k_min: 5,
  mappings: [{ name: "admins", idp_groups: ["it-admins"], roles: ["platform_admin"], qualification: null }],
  qualification_by_level: {},
  roles: [
    { role: "platform_admin", holders: 2, via_mappings: ["admins"] },
    { role: "killswitch", holders: 0, via_mappings: [] },
  ],
  apps: [],
};
const ROUTES = { "GET /gw/v1/admin/role-mapping": MAPPING, "GET /api/v1/admin/rbac": RBAC };

describe("role mapping", () => {
  it("shows claims, translations, roles and group mappings, read only", async () => {
    const { container } = renderApp("/admin/role-mapping", { routes: ROUTES, session: ADMIN });
    expect(await screen.findByRole("heading", { level: 1, name: "Role mapping" })).toBeInTheDocument();
    expect(screen.getByText("Read only")).toBeInTheDocument();
    expect(screen.getByText(/changed at the identity provider \(for example Keycloak\) or in the manager/u)).toBeInTheDocument();
    expect(await screen.findByText("from the claim “ty_qual”")).toBeInTheDocument();
    const translations = screen.getByRole("table", { name: "Role names Studio translates" });
    expect(within(translations).getByRole("row", { name: /studio-admin/u })).toHaveTextContent("Platform administration");
    const roles = await screen.findByRole("table", { name: "Roles in Studio" });
    const admin = within(roles).getByRole("row", { name: /platform_admin/u });
    expect(admin).toHaveTextContent("admins");
    expect(admin).toHaveTextContent("2");
    expect(within(roles).getByRole("row", { name: /killswitch/u })).toHaveTextContent("Trigger and lift the emergency stop");
    const mappings = screen.getByRole("table", { name: "Group mappings" });
    expect(within(mappings).getByRole("row", { name: /admins/u })).toHaveTextContent("it-admins");
    expect(screen.queryByRole("button", { name: /save|edit/iu })).toBeNull();
    expect(await axe(container)).toHaveNoViolations();
  });

  it.each(["Keycloak", "roles"])("is found by searching for “%s”", async (word) => {
    renderApp(`/search?q=${word}`, { session: ADMIN });
    const pages = await screen.findByRole("region", { name: "Pages" });
    expect(within(pages).getByRole("link", { name: /Role mapping/u })).toHaveAttribute("href", "/admin/role-mapping");
  });

  it("is not offered to a person without an administration role", async () => {
    renderApp("/search?q=Keycloak", { session: sessionWith([], 2) });
    expect(await screen.findByText("No page matches “Keycloak”.")).toBeInTheDocument();
  });
});
