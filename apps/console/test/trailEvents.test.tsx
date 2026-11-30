/**
 * The audit screen knows every governance trail event type of the control
 * plane, with a label in both languages (UX-11), and the screen shows labels,
 * short pseudonyms and a select instead of raw codes and free text.
 */
import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { PLATFORM_ROLES } from "../src/features/admin/permissions";
import { AuditPage, trailTarget } from "../src/features/compliance/AuditPage";
import { TRAIL_EVENT_TYPES, trailEventLabel } from "../src/features/compliance/trailEvents";
import { createTranslator } from "../src/i18n";
import { ROLES } from "../src/api/types";
import { json, renderWithProviders, sessionWith } from "./utils";

const TRAIL_SOURCE = "services/control-plane/src/papaia_studio_control_plane/governance_trail.py";

function repositoryFile(relative: string): string {
  let dir = process.cwd();
  while (!existsSync(join(dir, relative))) {
    const parent = dirname(dir);
    if (parent === dir) throw new Error(`${relative} not found`);
    dir = parent;
  }
  return readFileSync(join(dir, relative), "utf8");
}

/** Values of the `TrailEventType` enum, read from the Python source. */
function serverEventTypes(): string[] {
  const source = repositoryFile(TRAIL_SOURCE);
  const start = source.indexOf("class TrailEventType");
  const body = source.slice(start, source.indexOf("\n\n\n", start));
  return [...body.matchAll(/=\s*"([a-z_.]+)"/gu)].map((m) => m[1] ?? "");
}

describe("trail event registry", () => {
  it("matches the control plane's TrailEventType exactly", () => {
    expect([...TRAIL_EVENT_TYPES].sort()).toEqual(serverEventTypes().sort());
  });

  it("has a label in German and English for every type", () => {
    for (const locale of ["de", "en"] as const) {
      const tr = createTranslator(locale);
      for (const code of TRAIL_EVENT_TYPES) {
        const text = trailEventLabel(tr, code);
        expect(text, `${locale} ${code}`).not.toBe(code);
        expect(text).not.toMatch(/^[a-z_]+\.[a-z_]+$/u);
      }
    }
  });

  it("keeps unknown codes readable", () => {
    expect(trailEventLabel(createTranslator("en"), "future.thing")).toBe("Other event (future.thing)");
  });
});

describe("AuditPage", () => {
  it("shows labels, short pseudonyms and an event select", async () => {
    const actor = "a".repeat(64);
    const hash = "f".repeat(64);
    renderWithProviders(<AuditPage />, {
      session: sessionWith(Object.values(ROLES), 4),
      routes: {
        "GET /api/v1/trail/verify": json({ ok: true, checked: 1, anchor_day: null, first_invalid_seq: null }),
        "GET /api/v1/trail": json({
          items: [{ seq: 1, event_type: "release.promoted", actor, occurred_at: "2026-11-14T08:00:00Z", body: { app_id: "app-123" }, prev_hash: "0", hash }],
          next_after_seq: null,
        }),
      },
    });
    const table = await screen.findByRole("table");
    const row = (await within(table).findByText("Version released")).closest("tr");
    expect(row).not.toBeNull();
    const cells = within(row as HTMLElement);
    expect(cells.queryByText("release.promoted")).toBeNull();
    expect(cells.getByText(`${actor.slice(0, 10)}…`)).toHaveAttribute("title", actor);
    expect(cells.getByRole("button", { name: "Copy Pseudonym" })).toBeInTheDocument();
    const select = screen.getByRole("combobox", { name: "Event" });
    expect(within(select).getByRole("option", { name: "Emergency stop triggered" })).toHaveValue("kill.triggered");
  });

  it("reads newest first, names the app and narrows by app and pseudonym", async () => {
    const actor = "b".repeat(64);
    const appId = "6f1d2c1e-8a64-4c0e-9d7b-3f1a2b3c4d5e";
    const { calls } = renderWithProviders(<AuditPage />, {
      session: sessionWith([PLATFORM_ROLES.auditor], 1),
      routes: {
        "GET /api/v1/trail/verify": json({ ok: true, checked: 1, anchor_day: null, first_invalid_seq: null }),
        "GET /api/v1/trail": json({
          items: [{ seq: 7, event_type: "app.updated", actor, occurred_at: "2026-11-14T08:00:00Z", body: { subject: { app_id: appId }, data: { field: "name" } }, prev_hash: "0", hash: "f".repeat(64), app_id: appId, app_name: "Holiday planner" }],
          next_after_seq: null,
          next_before_seq: null,
        }),
      },
    });
    const link = await screen.findByRole("link", { name: "Holiday planner" });
    expect(link).toHaveAttribute("href", `/inventory/${appId}`);
    expect(calls.find((c) => c.url.startsWith("/api/v1/trail?"))?.url).toContain("order=desc");
    await userEvent.click(screen.getByRole("button", { name: "Show only events of Holiday planner" }));
    await waitFor(() => {
      expect(calls.some((c) => c.url.includes(`app_id=${appId}`))).toBe(true);
    });
    await userEvent.click(screen.getByRole("button", { name: "Show only events of this pseudonym" }));
    await waitFor(() => {
      expect(calls.some((c) => c.url.includes(`actor=${actor}`))).toBe(true);
    });
    await userEvent.click(screen.getByRole("button", { name: "App details changed" }));
    const drawer = await screen.findByRole("dialog", { name: "Event 7" });
    expect(within(drawer).getByText("name")).toBeInTheDocument();
  });

  it("finds the subject inside the body", () => {
    expect(trailTarget({ subject: { review_id: "rv-1" } })).toBe("rv-1");
    expect(trailTarget({ app_id: "old" })).toBe("old");
    expect(trailTarget({ subject: {} })).toBeNull();
  });
});
