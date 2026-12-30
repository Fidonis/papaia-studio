import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { CapabilityDiffList } from "../../src/components/Governance";
import type { CapabilityChange } from "../../src/api/types";
import { renderWithProviders } from "../utils";

function change(over: Partial<CapabilityChange>): CapabilityChange {
  return { kind: "store_grant", op: "added", subject: "orders:owner", tier: "T", before: null, after: null, ...over };
}

function show(changes: readonly CapabilityChange[]): void {
  renderWithProviders(<CapabilityDiffList changes={changes} />);
}

describe("change list of a review", () => {
  it("names the rights of a table in words instead of JSON", async () => {
    show([change({ after: '{"ops":["delete","insert","read","update"],"rows":"all"}' })]);
    expect(await screen.findByText(/after: .*read/iu)).toBeInTheDocument();
    expect(screen.queryByText(/"ops"/u)).toBeNull();
  });

  it("keeps long settings behind a toggle", async () => {
    const routes = JSON.stringify({ routes: [{ name: "Own plant", tone: "good", limits: [{ field: "lead", max: 90, unit: "mg/kg" }] }], resultColumn: "result" });
    show([change({ kind: "document_routes", subject: "read-report:routes", after: routes })]);
    expect(await screen.findByText("Show the settings")).toBeInTheDocument();
    expect(screen.queryByText(/before:/u)).toBeNull();
  });

  it("shows short values in the line as before", async () => {
    show([change({ kind: "visibility", subject: "reach", op: "changed", before: "private", after: "team" })]);
    expect(await screen.findByText(/before: .*after:/u)).toBeInTheDocument();
  });
});
