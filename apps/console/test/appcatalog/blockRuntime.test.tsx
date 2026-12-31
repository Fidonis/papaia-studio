/** The blocks of an app (ADR-0119): older building blocks are named, upgraded in the draft and listed in the inventory. */
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { OutdatedBlockRuntimes } from "../../src/features/inventory/OutdatedBlockRuntimes";
import { BlockRuntimeBlock } from "../../src/features/myapps/BlockRuntime";
import { axe, json, renderWithProviders, sessionWith } from "../utils";

const state = (status: string, version: string | null = "0.3.0"): Record<string, unknown> => ({
  status,
  version,
  build: status === "none" ? null : "abcdef012345",
  changed: status === "outdated" ? ["vendor/papaia-studio-blocks/blocks.js"] : [],
});
const OUTDATED = {
  current_version: "0.4.0",
  current_build: "0123456789ab",
  draft_commit: "c".repeat(40),
  draft: state("outdated"),
  release_number: 2,
  release: state("outdated"),
  changes: [
    { version: "Unreleased", lines: ["File columns in tables show the file's name."] },
    { version: "0.4.0", lines: ["Key figures can be shown without a rating."] },
  ],
  may_upgrade: true,
};
const REPORT = { blocked: false, counts: {}, findings: [] };
const UPGRADED = {
  commit_sha: "d".repeat(40),
  draft: "main",
  before: state("outdated"),
  after: state("current", "0.4.0"),
  files_added: 0,
  files_replaced: 2,
  files_removed: 1,
  report: REPORT,
};

describe("the blocks of an app", () => {
  it("names older building blocks with the changes and upgrades them in the draft", async () => {
    const { container, calls } = renderWithProviders(<BlockRuntimeBlock appId="a-1" />, {
      session: sessionWith([]),
      routes: {
        "GET /api/v1/apps/a-1/block-runtime": OUTDATED,
        "POST /api/v1/apps/a-1/block-runtime:upgrade": json(UPGRADED, 201),
      },
    });
    expect(await screen.findByText(/The draft uses older building blocks \(version 0\.3\.0\)\. The current version is 0\.4\.0\./u)).toBeInTheDocument();
    expect(screen.getByText(/The released version 2 uses older building blocks/u)).toBeInTheDocument();
    expect(screen.getByText("What changes")).toBeInTheDocument();
    expect(screen.getByText("Since the last version")).toBeInTheDocument();
    expect(screen.getByText("Key figures can be shown without a rating.")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(screen.getByRole("button", { name: "Upgrade building blocks" }));
    await waitFor(() => {
      expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/block-runtime:upgrade"))).toBe(true);
    });
    expect(await screen.findByText(/The current building blocks are in the draft\. The checks found nothing/u)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Versions" })).toHaveAttribute("href", "/apps/a-1/versions");
  });

  it("names the builds when the version did not change", async () => {
    renderWithProviders(<BlockRuntimeBlock appId="a-1" />, {
      session: sessionWith([]),
      routes: { "GET /api/v1/apps/a-1/block-runtime": { ...OUTDATED, current_version: "0.3.0" } },
    });
    expect(await screen.findByText(/an older build of the building blocks \(build abcdef012345\)\. The current build is 0123456789ab\./u)).toBeInTheDocument();
    expect(screen.queryByText(/The current version is 0\.3\.0/u)).toBeNull();
  });

  it("offers no button to people who do not own the app", async () => {
    renderWithProviders(<BlockRuntimeBlock appId="a-1" />, {
      session: sessionWith([]),
      routes: { "GET /api/v1/apps/a-1/block-runtime": { ...OUTDATED, may_upgrade: false } },
    });
    expect(await screen.findByText(/The draft uses older building blocks/u)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Upgrade building blocks" })).toBeNull();
  });

  it("shows nothing when the app has the current blocks", async () => {
    const { container, calls } = renderWithProviders(<BlockRuntimeBlock appId="a-2" />, {
      session: sessionWith([]),
      routes: {
        "GET /api/v1/apps/a-2/block-runtime": { ...OUTDATED, draft: state("current", "0.4.0"), release: null, release_number: null, changes: [], may_upgrade: false },
      },
    });
    await waitFor(() => {
      expect(calls.some((c) => c.url.endsWith("/block-runtime"))).toBe(true);
    });
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(container.querySelector("section.card")).toBeNull();
    expect(screen.queryByText("Building blocks")).toBeNull();
  });
});

describe("apps with older building blocks in the inventory", () => {
  it("lists them with the state of draft and release", async () => {
    const { container } = renderWithProviders(<OutdatedBlockRuntimes />, {
      session: sessionWith(["inventory_admin"]),
      routes: {
        "GET /api/v1/inventory/block-runtime": {
          current_version: "0.4.0",
          current_build: "0123456789ab",
          apps: [{ app_id: "a-1", name: "Mängel Halle 3", slug: "maengel", team: "controlling", draft: state("current", "0.4.0"), release_number: 2, release: state("outdated") }],
        },
      },
    });
    expect(await screen.findByRole("heading", { name: "Apps with older building blocks" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Mängel Halle 3" })).toHaveAttribute("href", "/inventory/a-1");
    expect(screen.getByText("older")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });
});
