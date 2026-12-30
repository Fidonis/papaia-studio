/**
 * Storage budgets on the quotas panel (ADR-0118): use against the limit that
 * applies, file budgets in megabytes, empty means the default.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { QuotasPanel } from "../../src/features/admin/AdminPanels";
import { PLATFORM_ROLES } from "../../src/features/admin/permissions";
import { renderWithProviders, sessionWith } from "../utils";

const ADMIN = sessionWith([PLATFORM_ROLES.platformAdmin], 4);
const MB = 1024 * 1024;

const QUOTAS = [
  { id: "store_rows:default_app", scope: "default_app", target: "*", kind: "store_rows", limit: null, effective_limit: 1_000_000, used: 0, period: "total", enforced_by: "gateway" },
  { id: "store_rows:app:a1", scope: "app", target: "receipts", kind: "store_rows", limit: null, effective_limit: 1_000_000, used: 250_000, period: "total", enforced_by: "gateway" },
  { id: "file_bytes:app:a1", scope: "app", target: "receipts", kind: "file_bytes", limit: 200 * MB, effective_limit: 200 * MB, used: 50 * MB, period: "total", enforced_by: "gateway" },
];

describe("storage budgets", () => {
  it("shows use against the limit that applies and saves file budgets in bytes", async () => {
    const { calls } = renderWithProviders(<QuotasPanel />, {
      session: ADMIN,
      routes: { "GET /api/v1/quotas": QUOTAS, "PUT /api/v1/quotas/{quota_id}": QUOTAS[2] },
    });
    const table = await screen.findByRole("table");
    const rows = within(table).getAllByRole("row");
    const rowWith = (...words: string[]): HTMLElement => {
      const found = rows.find((r) => words.every((w) => r.textContent.includes(w)));
      if (found === undefined) throw new Error(`no row with ${words.join(", ")}`);
      return found;
    };
    const entries = rowWith("Stored entries", "receipts");
    expect(entries.textContent).toContain("250,000 of 1,000,000 (25 %)");
    expect(entries.textContent).toContain("Default");
    const files = rowWith("Photos and files");
    expect(files.textContent).toContain("50 MB of 200 MB (25 %)");
    const input = within(files).getByLabelText("Limit for receipts in MB");
    expect(input).toHaveValue(200);
    await userEvent.clear(input);
    await userEvent.type(input, "300");
    await userEvent.click(within(files).getByRole("button", { name: "Save" }));
    await waitFor(() => { expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ limit: 300 * MB }); });
  });
});
