/**
 * "Suchen" (S-24 Nr. 3): one field for the pages a person may open and the app catalog.
 */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { axe, renderApp, sessionWith } from "../utils";

describe("search page", () => {
  it("finds pages the person may open and hands the words to the catalog", async () => {
    renderApp("/search?q=apps");
    expect(await screen.findByRole("heading", { level: 1, name: "Search" })).toBeInTheDocument();
    const pages = await screen.findByRole("region", { name: "Pages" });
    expect(within(pages).getByRole("link", { name: /My apps/u })).toHaveAttribute("href", "/apps");
    // Administration pages are not offered to a person without the roles.
    expect(within(pages).queryByRole("link", { name: /Policies/u })).toBeNull();
    expect(within(pages).getByRole("link", { name: "Search the app catalog for “apps”" })).toHaveAttribute("href", "/catalog?q=apps");
  });

  it("keeps the words in the address", async () => {
    renderApp("/search");
    const field = await screen.findByRole("searchbox", { name: "Search term" });
    await userEvent.type(field, "catalog");
    await userEvent.click(screen.getByRole("button", { name: "Search" }));
    const pages = await screen.findByRole("region", { name: "Pages" });
    expect(within(pages).getByRole("link", { name: /App catalog/u })).toHaveAttribute("href", "/catalog");
  });

  it("says when no page matches", async () => {
    renderApp("/search?q=zzzzqqq");
    expect(await screen.findByText("No page matches “zzzzqqq”.")).toBeInTheDocument();
  });
});

describe("search page, pages the role does not open (usability review)", () => {
  it("names them on demand with the roles that open them", async () => {
    const { container } = renderApp("/search?q=audit", { session: sessionWith(["iso"], 2) });
    const pages = await screen.findByRole("region", { name: "Pages" });
    const more = within(pages).getByText(/more matching pages? (is|are) not open to your role/u);
    const details = more.closest("details");
    expect(details).not.toHaveAttribute("open");
    expect(within(details as HTMLElement).getByText(/Audit log/u)).toBeInTheDocument();
    expect(within(details as HTMLElement).getByText(/only with one of these roles: .*Audit/u)).toBeInTheDocument();
    expect(within(pages).queryByRole("link", { name: /Audit log/u })).toBeNull();
    expect(await axe(container)).toHaveNoViolations();
  });
});
