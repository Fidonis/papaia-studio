/**
 * The console inside the kit frame: no header or sidebar of its own, the
 * command palette, focus management, and the living style guide (axe in
 * light and dark mode).
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";

import { ROLES } from "../../src/api/types";
import { renderApp, sessionWith, axe } from "../utils";

const CATALOG = {
  "GET /api/v1/catalog": { items: [], next_page_token: null },
  "GET /api/v1/catalog/facets": { departments: [], templates: [] },
};

afterEach(() => {
  document.documentElement.removeAttribute("data-theme");
});

describe("console inside the kit frame (ADR-0084)", () => {
  it("draws no header and no sidebar of its own", async () => {
    renderApp("/catalog", { routes: CATALOG, session: sessionWith([ROLES.killswitch], 2) });
    await screen.findByRole("heading", { level: 1, name: "App catalog" });
    const main = screen.getByRole("main");
    expect(main).toHaveAttribute("id", "pk-main");
    // Brand, switcher, navigation, account and page header are the frame's.
    expect(screen.queryByRole("banner")).toBeNull();
    expect(screen.queryByRole("complementary")).toBeNull();
    expect(screen.queryByRole("navigation", { name: "Main navigation" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Skip to content" })).toBeNull();
    expect(main.querySelectorAll("header, aside, main").length).toBe(0);
    expect(screen.queryByRole("button", { name: /User menu/u })).toBeNull();
  });

  it("moves focus to the new page heading after navigation", async () => {
    renderApp("/catalog", { routes: CATALOG });
    await screen.findByRole("heading", { level: 1, name: "App catalog" });
    await userEvent.keyboard("{Control>}k{/Control}");
    await userEvent.type(await screen.findByRole("combobox", { name: "Command palette" }), "qualif");
    await userEvent.keyboard("{Enter}");
    await waitFor(() => {
      expect(document.activeElement?.tagName).toBe("H1");
    });
  });

  it("never takes focus from a field the person already uses on the new page (UI-14)", async () => {
    renderApp("/catalog", { routes: CATALOG });
    await screen.findByRole("heading", { level: 1, name: "App catalog" });
    await userEvent.keyboard("{Control>}k{/Control}");
    await userEvent.type(await screen.findByRole("combobox", { name: "Command palette" }), "qualif");
    await userEvent.keyboard("{Enter}");
    // Something inside the new page takes focus before the console's timer fires.
    const content = await screen.findByTestId("console-content");
    const field = document.createElement("input");
    field.setAttribute("aria-label", "early field");
    content.appendChild(field);
    field.focus();
    await new Promise((resolve) => setTimeout(resolve, 120));
    expect(field).toHaveFocus();
    field.remove();
  });
});

describe("command palette", () => {
  it("opens with Ctrl+K, filters pages and navigates", async () => {
    renderApp("/catalog", { routes: CATALOG, session: sessionWith([ROLES.reviewer], 2) });
    await screen.findByRole("heading", { level: 1, name: "App catalog" });
    await userEvent.keyboard("{Control>}k{/Control}");
    const input = await screen.findByRole("combobox", { name: "Command palette" });
    expect(input).toHaveFocus();
    await userEvent.type(input, "qualif");
    const options = within(screen.getByRole("listbox", { name: "Results" })).getAllByRole("option");
    expect(options[0]).toHaveTextContent("My qualification");
    expect(input).toHaveAttribute("aria-activedescendant", options[0]?.id);
    await userEvent.keyboard("{Enter}");
    expect(await screen.findByRole("heading", { level: 1, name: /qualification/iu })).toBeInTheDocument();
  });

  it("only offers pages the user may open", async () => {
    renderApp("/catalog", { routes: CATALOG, session: sessionWith([], 0) });
    await screen.findByRole("heading", { level: 1, name: "App catalog" });
    await userEvent.keyboard("{Control>}k{/Control}");
    const input = await screen.findByRole("combobox", { name: "Command palette" });
    await userEvent.type(input, "kill");
    expect(screen.getByText("Nothing found.")).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("combobox", { name: "Command palette" })).toBeNull();
  });

  it("offers the pages of the former user menu", async () => {
    renderApp("/catalog", { routes: CATALOG });
    await screen.findByRole("heading", { level: 1, name: "App catalog" });
    await userEvent.keyboard("{Meta>}k{/Meta}");
    await userEvent.type(await screen.findByRole("combobox", { name: "Command palette" }), "my data");
    const options = within(screen.getByRole("listbox", { name: "Results" })).getAllByRole("option");
    expect(options[0]).toHaveTextContent("My data");
  });
});

describe("style guide", () => {
  it.each(["light", "dark"])("has no axe violations in %s mode", { timeout: 20_000 }, async (theme) => {
    document.documentElement.setAttribute("data-theme", theme);
    const { container } = renderApp("/styleguide");
    expect(await screen.findByRole("heading", { level: 1, name: "Style guide" })).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });
});
