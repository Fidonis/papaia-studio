/** The emergency stop says who may trigger it (usability review 0.4.0). */
import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { axe, renderApp, sessionWith } from "../utils";

const ROUTES = { "GET /api/v1/me": { tenant: "default" }, "GET /api/v1/killswitches": { items: [], next_page_token: null } };

describe("emergency stop without the role to trigger it", () => {
  it("names the role and links the role mapping", async () => {
    const { container } = renderApp("/admin/emergency-stop", { session: sessionWith(["platform_admin"], 1), routes: ROUTES });
    expect(await screen.findByText(/Only people with the role “Emergency stop” \(value in the claim: killswitch\) can\./u)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Role mapping" })).toHaveAttribute("href", "/admin/role-mapping");
    expect(await axe(container)).toHaveNoViolations();
  });

  it("names the role without a link for whom the role mapping is closed", async () => {
    renderApp("/admin/emergency-stop", { session: sessionWith(["helpdesk"], 0), routes: ROUTES });
    expect(await screen.findByText(/\(value in the claim: killswitch\)/u)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Role mapping" })).toBeNull();
  });
});
