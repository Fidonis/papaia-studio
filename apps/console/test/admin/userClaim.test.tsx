/**
 * RT-11 in the console: a data source that hands the signed-in person to
 * row-level security by a name people may be able to change
 * (`preferred_username`, `email`) is flagged in the catalog and when a second
 * person confirms the change (ADR-0053 item 4).
 */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { MutableClaimWarning, mutableUserClaimInDiff, mutableUserClaimOf } from "../../src/features/admin/shared/pending";
import { createTranslator } from "../../src/i18n";
import { axe, renderApp, renderWithProviders, sessionWith } from "../utils";

const SOURCE = {
  id: "s-1",
  name: "hr-db",
  kind: "postgres",
  dsn_ref: "env:PAPAIA_STUDIO_SECRET_HR",
  base_url: null,
  credential_ref: null,
  pool_max_size: 4,
  statement_timeout_ms: 15000,
  enabled: true,
  identity: "user_context",
  options: { user_context: { user_claim: "email", groups: true } },
  state: "active",
  created_at: "2026-11-01T00:00:00Z",
  pending_change_id: null,
};

const CREATION = [
  "--- data-sources/hr-db (in force)",
  "+++ data-sources/hr-db (proposed)",
  "@@ -0,0 +1,6 @@",
  "+name: hr-db",
  "+kind: postgres",
  "+identity: user_context",
  "+user_context:",
  "+  user_claim: preferred_username",
  "+  groups: true",
].join("\n");

describe("changeable user claim (RT-11)", () => {
  it("finds the claim in a stored source and in a proposed diff", () => {
    expect(mutableUserClaimOf(SOURCE)).toBe("email");
    expect(mutableUserClaimOf({ ...SOURCE, options: { user_context: { user_claim: "sub" } } })).toBeNull();
    expect(mutableUserClaimOf({ ...SOURCE, identity: "service" })).toBeNull();
    expect(mutableUserClaimInDiff(CREATION)).toBe("preferred_username");
    expect(mutableUserClaimInDiff(CREATION.replace("preferred_username", "sub"))).toBeNull();
    // A removed line is not a new risk.
    expect(mutableUserClaimInDiff("@@ -1,1 +1,1 @@\n-  user_claim: email\n+  user_claim: sub")).toBeNull();
    expect(mutableUserClaimInDiff('@@ -1 +1 @@\n+  "user_claim": "email",')).toBe("email");
  });

  it("warns the confirming person and has German texts", async () => {
    const { container } = renderWithProviders(<MutableClaimWarning diff={CREATION} />);
    expect(await screen.findByText("Row-level security by a changeable name")).toBeInTheDocument();
    expect(screen.getByText(/by “preferred_username”/u)).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    expect(createTranslator("de").t("adminArea.changes.mutableClaimTitle")).toBe("Zeilenschutz über einen änderbaren Namen");
  });

  it("flags the source in the data catalog", async () => {
    renderApp("/admin/integrations/catalog?tab=sources", {
      session: sessionWith(["platform_admin", "connector_admin"]),
      routes: { "GET /api/v1/data-sources": [SOURCE, { ...SOURCE, id: "s-2", name: "erp", identity: "service", options: {} }] },
    });
    const alert = await screen.findByText("Row-level security relies on a name people may be able to change");
    const box = alert.closest("[role='alert'], .alert") ?? document.body;
    expect(within(box as HTMLElement).getByText("hr-db")).toBeInTheDocument();
    expect(within(box as HTMLElement).queryByText("erp")).toBeNull();
    expect(screen.getByText(/Changeable name/u)).toBeInTheDocument();
  });

  it("shows the warning in the approval dialog of a pending change", async () => {
    renderApp("/admin/policies?tab=changes", {
      session: sessionWith(["platform_admin"]),
      routes: {
        "GET /api/v1/config-changes": { items: [{ id: "c-1", collection: "data-sources", name: "hr-db", status: "pending", proposed_at: "2026-11-15T08:00:00Z", is_own: false, diff: CREATION }], next_page_token: null },
      },
    });
    await userEvent.click(await screen.findByRole("button", { name: "Approve" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Row-level security by a changeable name")).toBeInTheDocument();
  });
});
