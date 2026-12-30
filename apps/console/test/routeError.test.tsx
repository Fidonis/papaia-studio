/**
 * The page a route shows when it fails to render (SK-2): plain words in the
 * person's language, "Neu laden" and "Zur Übersicht", a support code, the
 * error's message only behind a disclosure and never a stack trace.
 */
import { QueryClient } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { describe, expect, it, onTestFinished, vi } from "vitest";

import { Providers } from "../src/App";
import { errorSummary, RouteError } from "../src/layout/RouteError";
import { routes } from "../src/routes";
import { axe, CONFIG, fakeFetch, inKitFrame, SESSION } from "./utils";

function Broken(): ReactNode {
  throw new TypeError("Cannot read properties of undefined (reading 'length')");
}

function renderBroken(): ReturnType<typeof render> {
  vi.spyOn(console, "error").mockImplementation(() => undefined);
  onTestFinished(() => {
    vi.restoreAllMocks();
  });
  const { fetch } = fakeFetch({ "GET /gw/v1/session": SESSION });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter(
    [
      {
        errorElement: <RouteError />,
        children: [
          { path: "/", element: <h1>Overview page</h1> },
          { path: "/broken", element: <Broken /> },
        ],
      },
    ],
    { initialEntries: ["/broken"] },
  );
  return render(
    <Providers config={CONFIG} queryClient={queryClient} fetch={fetch}>
      <RouterProvider router={router} />
    </Providers>,
  );
}

describe("route error page", () => {
  it("is mounted on both route groups", () => {
    expect(routes).toHaveLength(2);
    for (const group of routes) expect(group.errorElement).toBeDefined();
  });

  it("says what happened in German and offers reload and the overview", async () => {
    const leave = inKitFrame({ lang: "de", theme: null });
    onTestFinished(leave);
    const { container } = renderBroken();
    expect(await screen.findByRole("heading", { level: 1, name: "Diese Seite ließ sich nicht anzeigen" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Neu laden" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Zur Übersicht" })).toHaveAttribute("href", "/");
    expect(container.querySelector("[data-pk-part='id']")?.textContent).toMatch(/^Kennung: /u);
    // No router default, no stack trace; the message only inside the closed disclosure.
    expect(screen.queryByText(/Unexpected Application Error/u)).toBeNull();
    expect(container.textContent).not.toMatch(/\bat \w+ \(/u);
    const details = container.querySelector("details");
    expect(details).not.toBeNull();
    expect(details?.open).toBe(false);
    expect(details?.textContent).toContain("TypeError");
    expect(await axe(container)).toHaveNoViolations();
  });

  it("goes to the overview", async () => {
    renderBroken();
    await userEvent.click(await screen.findByRole("link", { name: "Go to the overview" }));
    expect(await screen.findByRole("heading", { name: "Overview page" })).toBeInTheDocument();
  });

  it("summarises an error in one line", () => {
    expect(errorSummary(new Error("boom"))).toBe("Error: boom");
    expect(errorSummary("text")).toBe("text");
    expect(errorSummary(42)).toBe("");
  });
});
