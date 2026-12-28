/** The overview as the start of the day: tasks, own apps, new apps; each section fails alone. */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { TaskList, TaskListItem } from "../../src/api/contract02";
import { markTourCompleted } from "../../src/features/tour/steps";
import { APP, page } from "../fixtures";
import { axe, json, renderApp } from "../utils";

function task(id: string, title: string, extra: Partial<TaskListItem> = {}): TaskListItem {
  return {
    id,
    source: "studio",
    source_label: "Studio",
    kind: "review",
    title: { de: title, en: title },
    subject: null,
    folder: null,
    created_at: "2026-11-14T08:00:00Z",
    due_at: null,
    risk_level: null,
    link: { kind: "studio", path: `/reviews/${id}` },
    ...extra,
  };
}
const shared = (n: number): TaskListItem =>
  task(`studio:app_view:${String(n)}`, `View app: Shared ${String(n)}`, { kind: "app_view", subject: `Shared ${String(n)}`, link: { kind: "studio", path: `/a/shared-${String(n)}` } });

const TASKS: TaskList = {
  tasks: [task("1", "First"), shared(1), task("2", "Second"), shared(2), task("3", "Third"), task("4", "Fourth"), shared(3), shared(4), shared(5)],
  count: 12,
  overdue: 0,
  unavailable: [],
  hints: { de: [], en: [] },
};
const app = (n: number) => ({ id: `app-${String(n)}`, slug: `app-${String(n)}`, name: `App ${String(n)}` });
const LISTS = { favourites: [app(1), app(2)], recent: [app(2), ...[3, 4, 5, 6, 7, 8, 9].map(app)] };
const ME = { sub: "u-anna", tenant: "default", roles: [], groups: [], qualification: { level: "Q2", maintenance_level: "Q2", state: "valid" } };
const ROUTES: Record<string, unknown> = {
  "GET /api/v1/me": ME,
  "GET /gw/v1/me/tasks": TASKS,
  "GET /api/v1/me/apps": LISTS,
  "GET /api/v1/apps": page([]),
};
const region = (name: string): Promise<HTMLElement> => screen.findByRole("region", { name });

describe("overview sections", () => {
  it("shows the shared count, three tasks, eight apps and four new apps", async () => {
    markTourCompleted("u-anna");
    const { container } = renderApp("/", { routes: ROUTES });
    const tasks = await region("My tasks");
    // The count is the collector's, the same as in the other modules.
    expect(await within(tasks).findByText("12 open")).toBeInTheDocument();
    expect(within(tasks).getAllByRole("listitem")).toHaveLength(3);
    expect(within(tasks).getByRole("link", { name: "Third" })).toHaveAttribute("href", "/reviews/3");
    expect(within(tasks).queryByText("Fourth")).toBeNull();
    expect(within(tasks).getByRole("link", { name: "All tasks" })).toHaveAttribute("href", "/tasks");

    const apps = await region("My apps");
    const links = (await within(apps).findAllByRole("listitem")).map((li) => within(li).getByRole("link").getAttribute("href"));
    expect(links).toEqual([1, 2, 3, 4, 5, 6, 7, 8].map((n) => `/a/app-${String(n)}`));

    const fresh = await region("New for me");
    expect((await within(fresh).findAllByRole("link")).map((a) => a.getAttribute("href"))).toEqual([1, 2, 3, 4].map((n) => `/a/shared-${String(n)}`));
    expect(await axe(container)).toHaveNoViolations();
  });

  it("does not contradict itself when only new apps are open or a module is missing", async () => {
    const only = renderApp("/", { routes: { ...ROUTES, "GET /gw/v1/me/tasks": { ...TASKS, tasks: [shared(1)], count: 1 } } });
    expect(await within(await region("My tasks")).findByText("1 open: a new app, see “New for me”.")).toBeInTheDocument();
    only.unmount();
    const hint = "Flow is not reachable right now. Tasks from Flow cannot be retrieved right now.";
    renderApp("/", { routes: { ...ROUTES, "GET /gw/v1/me/tasks": { ...TASKS, tasks: [], count: 0, unavailable: ["flow"], hints: { de: [hint], en: [hint] } } } });
    const tasks = await region("My tasks");
    expect(await within(tasks).findByText("No tasks from the modules that answered.")).toBeInTheDocument();
    expect(within(tasks).getByText(hint)).toBeInTheDocument();
    expect(within(tasks).queryByText(/Nothing is waiting/u)).toBeNull();
  });

  it("offers the first app only to people with build right who own none", async () => {
    const none = renderApp("/", { routes: ROUTES });
    expect(await region("Your first app")).toBeInTheDocument();
    none.unmount();
    const owns = renderApp("/", { routes: { ...ROUTES, "GET /api/v1/apps": page([APP]) } });
    await within(await region("My apps")).findAllByRole("listitem");
    expect(screen.queryByRole("region", { name: "Your first app" })).toBeNull();
    owns.unmount();
    // Not known: nothing is claimed.
    renderApp("/", { routes: { ...ROUTES, "GET /api/v1/apps": json({}, 503) } });
    await within(await region("My apps")).findAllByRole("listitem");
    expect(screen.queryByRole("region", { name: "Your first app" })).toBeNull();
  });

  it("keeps the other sections when the tasks fail, and takes new apps from the catalog", async () => {
    let failing = true;
    const recent = new Date().toISOString();
    const card = (n: number, updated: string) => ({ ...app(n), description: "", updated_at: updated });
    renderApp("/", {
      routes: {
        ...ROUTES,
        "GET /gw/v1/me/tasks": () => (failing ? json({}, 503) : json(TASKS)),
        "GET /api/v1/apps/catalog": { items: [card(1, recent), card(20, recent), card(21, "2020-01-01T00:00:00Z")], next_page_token: null },
      },
    });
    const tasks = await region("My tasks");
    const sentence = await within(tasks).findByText(/This cannot be loaded right now\./u);
    expect(sentence).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(await within(await region("My apps")).findAllByRole("listitem")).toHaveLength(8);
    expect(await within(await region("New for me")).findByRole("link", { name: /App 20/u })).toBeInTheDocument();
    expect(within(await region("New for me")).getAllByRole("link")).toHaveLength(1);
    failing = false;
    await userEvent.click(within(tasks).getByRole("button", { name: "Try again" }));
    expect(await within(tasks).findByText("12 open")).toBeInTheDocument();
  });

  it("keeps the tasks when the app lists fail, and says so when nothing is there", async () => {
    const broken = renderApp("/", { routes: { ...ROUTES, "GET /api/v1/me/apps": json({}, 500) } });
    expect(await within(await region("My apps")).findByText(/This cannot be loaded right now\./u)).toBeInTheDocument();
    expect(await within(await region("My tasks")).findByText("12 open")).toBeInTheDocument();
    broken.unmount();
    renderApp("/", { routes: { ...ROUTES, "GET /gw/v1/me/tasks": { ...TASKS, tasks: [], count: 0 }, "GET /api/v1/me/apps": { favourites: [], recent: [] }, "GET /api/v1/apps/catalog": page([]) } });
    expect(await screen.findByText("Nothing is waiting for you right now.")).toBeInTheDocument();
    expect(await screen.findByText("Apps you open or mark with a star appear here.")).toBeInTheDocument();
    expect(await screen.findByText("In the last 14 days nothing was added that you have not opened yet.")).toBeInTheDocument();
  });

  it("shows apps released for everyone, which nobody shared with the person", async () => {
    const fresh = { ...APP, id: "app-new", slug: "canteen", name: "Canteen", updated_at: new Date().toISOString() };
    const old = { ...APP, id: "app-old", slug: "old", name: "Old", updated_at: "2020-01-01T00:00:00Z" };
    const known = { ...fresh, id: "app-1", slug: "app-1", name: "App 1" };
    renderApp("/", { routes: { ...ROUTES, "GET /gw/v1/me/tasks": { ...TASKS, tasks: [], count: 0 }, "GET /api/v1/apps/catalog": page([fresh, old, known]) } });
    const section = await region("New for me");
    expect(await within(section).findByRole("link", { name: /Canteen/u })).toHaveAttribute("href", "/a/canteen");
    expect(within(section).getAllByRole("link")).toHaveLength(1);
    expect(within(section).queryByText(/nothing was added/u)).toBeNull();
  });
});
