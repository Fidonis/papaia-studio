/** The way back out of an app: another module, Studio's overview or tasks, else the catalog. */
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";

import { RunnerPage } from "../../src/features/runner/RunnerPage";
import { moduleWayBack, withoutOrigin } from "../../src/features/runner/wayBack";
import { WAY_BACK_META } from "../../src/lib/frame";
import { json, LAUNCH, renderApp, renderWithProviders, SESSION } from "../utils";

function opened(content: string | undefined): void {
  document.head.querySelector(`meta[name="${WAY_BACK_META}"]`)?.remove();
  if (content === undefined) return;
  const meta = document.createElement("meta");
  meta.name = WAY_BACK_META;
  meta.content = content;
  document.head.append(meta);
}

const WORK = JSON.stringify({ title: "Work", url: "https://work.example/projects/7" });
const LAUNCH_ROUTE = "GET /api/v1/apps/purchase-requests/launch";
const ROUTES = { [LAUNCH_ROUTE]: LAUNCH };
const run = (options: Parameters<typeof renderWithProviders>[1] = {}) => renderWithProviders(<RunnerPage />, { pattern: "/a/:slug/*", path: "/a/purchase-requests?from=work", routes: ROUTES, ...options });

afterEach(() => {
  opened(undefined);
});

describe("way back", () => {
  it("leads to the module that opened the app", async () => {
    opened(WORK);
    run();
    expect(await screen.findByRole("link", { name: "Back to Work" })).toHaveAttribute("href", "https://work.example/projects/7");
    expect(screen.queryByRole("link", { name: "Back to the app catalog" })).toBeNull();
    // The app does not learn where the person came from.
    expect(document.querySelector("iframe")?.getAttribute("src") ?? "").not.toContain("from=");
  });

  it("stays in the notices for an app that is stopped or cannot be opened", async () => {
    opened(WORK);
    const stopped = run({ routes: { [LAUNCH_ROUTE]: { ...LAUNCH, killed: { level: "app", support_code: null, since: "2026-11-14T08:00:00Z" } } } });
    expect(await screen.findByRole("heading", { name: "Purchase requests is paused" })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Back to Work" })).toHaveLength(2);
    stopped.unmount();
    run({ routes: { [LAUNCH_ROUTE]: json({ title: "not found" }, 404) } });
    expect(await screen.findByRole("heading", { name: "This app cannot be opened right now" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to Work" })).toHaveAttribute("href", "https://work.example/projects/7");
  });

  it.each([
    ["missing", undefined],
    ["empty", ""],
    ["no JSON", "{"],
    ["not https", JSON.stringify({ title: "Work", url: "http://work.example/" })],
    ["a script", JSON.stringify({ title: "Work", url: "javascript:alert(1)" })],
    ["with credentials", JSON.stringify({ title: "Work", url: "https://a:b@work.example/" })],
    ["without a title", JSON.stringify({ title: " ", url: "https://work.example/" })],
    ["another shape", JSON.stringify(["https://work.example/"])],
  ])("goes to the catalog when the reference is %s", async (_name, content) => {
    opened(content);
    expect(moduleWayBack()).toBeUndefined();
    run();
    expect(await screen.findByRole("link", { name: "Back to the app catalog" })).toHaveAttribute("href", "/catalog");
  });

  it("keeps a person at a shared device in Studio", async () => {
    opened(WORK);
    run({ session: { ...SESSION, kiosk: { device_name: "Hall 3", idle_seconds: 300, max_session_minutes: 60 } } });
    expect(await screen.findByRole("link", { name: "Back to the app catalog" })).toBeInTheDocument();
  });

  it("leads back to the overview, and no longer to the module of an earlier app", async () => {
    // The document was opened from Work, but this app was opened from the overview.
    opened(WORK);
    renderApp("/", {
      routes: {
        ...ROUTES,
        "GET /api/v1/me/apps": { favourites: [{ id: "app-123", slug: "purchase-requests", name: "Purchase requests" }], recent: [] },
      },
    });
    await userEvent.click(await screen.findByRole("link", { name: /Purchase requests/u }));
    expect(await screen.findByRole("link", { name: "Back to the overview" })).toHaveAttribute("href", "/");
  });

  it("removes only the reference from the address the app sees", () => {
    expect(withoutOrigin("?from=work.project.7&year=2027&fromage=1")).toBe("?year=2027&fromage=1");
    expect(withoutOrigin("?from=work")).toBe("");
    expect(withoutOrigin("")).toBe("");
  });
});
