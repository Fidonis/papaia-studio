/**
 * "Meine Aufgaben" (ADR-0066, PLT-81): one list and one count for every
 * module, as the gateway's collector answers them. Items link to where they
 * are decided, a Flow step served by a Studio app opens in Studio, other
 * modules open only over `https:` or are named instead, and a module that
 * does not answer is named in the collector's hint line.
 */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { TaskList, TaskListItem } from "../../src/api/contract02";
import { PLATFORM_ROLES } from "../../src/features/admin/permissions";
import { hintsIn, moduleLink, titleIn } from "../../src/features/inbox/InboxPage";
import { INBOX_REFRESH_MS } from "../../src/layout/AppLayout";
import { visibleNavigation } from "../../src/layout/navigation";
import { axe, renderApp, sessionWith } from "../utils";

/** The "My tasks" entry of the command palette (Ctrl+K). */
async function paletteEntry(): Promise<HTMLElement> {
  await userEvent.keyboard("{Control>}k{/Control}");
  const list = await screen.findByRole("listbox", { name: /./u });
  return within(list).getByRole("option", { name: /^My tasks/u });
}

function item(overrides: Partial<TaskListItem> & Pick<TaskListItem, "id">): TaskListItem {
  return {
    source: "studio",
    source_label: "Studio",
    kind: "review",
    title: { de: "Prüfung", en: "Review" },
    subject: null,
    folder: null,
    created_at: "2026-11-18T10:00:00Z",
    due_at: null,
    risk_level: null,
    link: null,
    ...overrides,
  };
}

const REVIEW = item({
  id: "studio:review:rv-1",
  title: { de: "Prüfung: Einkauf", en: "Review: Purchase requests" },
  subject: "Purchase requests",
  folder: "purchasing",
  due_at: "2020-01-01T00:00:00Z",
  risk_level: "H",
  link: { kind: "studio", path: "/reviews/rv-1" },
});

const FLOW_APPROVAL = item({
  id: "flow:approval:42",
  source: "flow",
  source_label: "Flow",
  kind: "run_approval",
  title: { de: "Freigabe im Ablauf „Rechnungen“", en: "Approval in workflow “Invoices”" },
  subject: "Invoices",
  folder: "Finance",
  due_at: "2026-12-01T09:00:00+00:00",
  link: { kind: "module", url: "https://flow.example/tasks/approvals/42" },
});

const FLOW_STUDIO_APP = item({
  id: "flow:approval:43",
  source: "flow",
  source_label: "Flow",
  kind: "studio_app",
  title: { de: "Formular im Ablauf „Kennzahlen“", en: "Fill in the form in workflow “KPI”" },
  subject: "KPI",
  link: { kind: "studio", path: "/tasks/43" },
});

const FLOW_NO_ADDRESS = item({
  id: "flow:approval:44",
  source: "flow",
  source_label: "Flow",
  kind: "run_approval",
  title: { de: "Freigabe ohne Adresse", en: "Approval without address" },
  link: null,
});

function list(tasks: readonly TaskListItem[], extra: Partial<TaskList> = {}): TaskList {
  return { tasks, count: tasks.length, overdue: 0, unavailable: [], hints: { de: [], en: [] }, ...extra };
}

const session = sessionWith([PLATFORM_ROLES.dataOwner], 2);

describe("inbox helpers", () => {
  it("opens other modules only over https", () => {
    expect(moduleLink("https://flow.example/tasks/approvals/42")).toBe("https://flow.example/tasks/approvals/42");
    expect(moduleLink("http://flow.example/tasks/approvals/42")).toBeNull();
    expect(moduleLink("javascript:alert(1)")).toBeNull();
    expect(moduleLink("/relative")).toBeNull();
  });

  it("picks the console language", () => {
    expect(titleIn({ de: "Prüfung", en: "Review" }, "en")).toBe("Review");
    expect(titleIn({ en: "Review" }, "de")).toBe("Review");
    const hints = { hints: { de: ["Flow ist gerade nicht erreichbar."], en: ["Flow is not reachable right now."] } };
    expect(hintsIn(hints, "de")).toEqual(["Flow ist gerade nicht erreichbar."]);
    expect(hintsIn(hints, "en")).toEqual(["Flow is not reachable right now."]);
  });

  it("refreshes the count often enough for a task done elsewhere to leave within 60 s", () => {
    expect(INBOX_REFRESH_MS).toBeLessThanOrEqual(60_000);
  });

  it("shows the menu entry to roles that can be the second person", () => {
    const ids = (roles: readonly string[], level = 1): string[] =>
      visibleNavigation(roles, level, () => true).flatMap((s) => s.items.map((i) => i.id));
    for (const role of [PLATFORM_ROLES.killswitch, PLATFORM_ROLES.platformAdmin, PLATFORM_ROLES.dataOwner, PLATFORM_ROLES.privacyCoordinator, PLATFORM_ROLES.dpo]) {
      expect(ids([role]), role).toContain("inbox");
    }
    expect(ids([PLATFORM_ROLES.auditor])).not.toContain("inbox");
    expect(ids([], 3)).not.toContain("inbox");
    expect(ids([], 4)).toContain("inbox");
  });
});

describe("inbox page", () => {
  it("lists every module's tasks with module, workflow and due date, and the menu shows the collector's count", async () => {
    const { container } = renderApp("/tasks", {
      routes: {
        // The count is the collector's sum of the sources' summaries, not the list length.
        "GET /gw/v1/me/tasks": list([FLOW_APPROVAL, FLOW_STUDIO_APP, REVIEW], { count: 5 }),
      },
      session,
    });
    const flow = await screen.findByRole("link", { name: /Approval in workflow “Invoices”/u });
    expect(flow).toHaveAttribute("href", "https://flow.example/tasks/approvals/42");
    expect(flow).toHaveAttribute("target", "_blank");
    expect(flow).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.getByRole("link", { name: "Fill in the form in workflow “KPI”" })).toHaveAttribute("href", "/tasks/43");
    expect(screen.getByRole("link", { name: "Review: Purchase requests" })).toHaveAttribute("href", "/reviews/rv-1");
    const rows = screen.getAllByRole("listitem").filter((li) => li.classList.contains("inbox-item"));
    expect(rows).toHaveLength(3);
    const first = rows[0];
    if (first === undefined) throw new Error("no row");
    expect(within(first).getByText("Flow")).toBeInTheDocument();
    // The workflow is named in the title; the folder follows it.
    expect(within(first).getByText("Finance")).toBeInTheDocument();
    expect(within(first).getByText("Approval")).toBeInTheDocument();
    expect(screen.getByText("5 open")).toBeInTheDocument();
    // nothing on this page decides
    expect(screen.queryByRole("button", { name: /approve|confirm|freigeben/iu })).not.toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    // The frame navigation carries no count yet (STUDIO-037): the palette's entry does.
    expect(await paletteEntry()).toHaveAccessibleName("My tasks, 5 open tasks");
  });

  it("names the module instead of linking to an address that does not exist", async () => {
    renderApp("/tasks", { routes: { "GET /gw/v1/me/tasks": list([FLOW_NO_ADDRESS]) }, session });
    expect(await screen.findByText("Approval without address")).toBeInTheDocument();
    expect(screen.getByText("Approval without address").closest("a")).toBeNull();
    expect(screen.getByText(/to be done in Flow/u)).toBeInTheDocument();
  });

  it("keeps Studio's tasks and names Flow when it does not answer", async () => {
    const hint = "Flow is not reachable right now. Tasks from Flow cannot be retrieved right now.";
    renderApp("/tasks", {
      routes: {
        "GET /gw/v1/me/tasks": list([REVIEW], { unavailable: ["flow"], hints: { de: ["Flow ist gerade nicht erreichbar."], en: [hint] } }),
      },
      session,
    });
    expect(await screen.findByText(hint)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Review: Purchase requests" })).toBeInTheDocument();
    expect(screen.queryByText(/Approval in workflow/u)).not.toBeInTheDocument();
  });

  it("shows no hint and no error without Flow, and nothing for a person without tasks", async () => {
    renderApp("/tasks", { routes: { "GET /gw/v1/me/tasks": list([]) }, session });
    expect(await screen.findByText("New tasks appear here as soon as someone submits something you may confirm or review.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to the App catalog" })).toHaveAttribute("href", "/catalog");
    expect(screen.queryByText(/not reachable/u)).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(await paletteEntry()).toHaveAccessibleName("My tasks");
  });
});
