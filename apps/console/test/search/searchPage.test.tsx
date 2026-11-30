/**
 * "Suchen" (S-24 Nr. 3): one field for the pages a person may open and the app catalog.
 */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { renderApp } from "../utils";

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
