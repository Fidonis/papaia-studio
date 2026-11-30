/**
 * Error summary (ADR-0064): on a failed submit the form's errors appear at
 * the top as links, the summary takes focus and each link focuses its field.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { axe, renderApp } from "../utils";

describe("error summary on new app", () => {
  it("takes focus on a failed submit, lists both errors and leads to the fields", async () => {
    const { container } = renderApp("/apps/new", { routes: { "GET /api/v1/builder/manifest-options": { teams: [] } } });
    await userEvent.click(await screen.findByRole("button", { name: "Check for similar apps" }));
    const summary = await screen.findByRole("alert", { name: "Please correct 2 entries" });
    await waitFor(() => {
      expect(summary).toHaveFocus();
    });
    const toName = within(summary).getByRole("link", { name: "Please enter a name." });
    within(summary).getByRole("link", { name: "Please state the purpose." });
    await userEvent.click(toName);
    expect(screen.getByRole("textbox", { name: /App name/u })).toHaveFocus();
    // The inline error stays next to the field.
    expect(screen.getAllByText("Please enter a name.")).toHaveLength(2);
    expect(await axe(container)).toHaveNoViolations();

    await userEvent.type(screen.getByRole("textbox", { name: /App name/u }), "Purchases");
    await userEvent.type(screen.getByRole("textbox", { name: /Purpose/u }), "Collect purchase requests");
    await userEvent.click(screen.getByRole("button", { name: "Check for similar apps" }));
    await waitFor(() => {
      expect(screen.queryByRole("alert", { name: /Please correct/u })).toBeNull();
    });
  });
});
