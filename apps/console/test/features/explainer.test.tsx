/**
 * "Why can't I ...?": reason mapping and the explainer page.
 */
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { REASON_GROUPS, REASONS, reasonOf, reasonsIn, whyPath } from "../../src/features/explainer/reasons";
import { de } from "../../src/i18n/de";
import { axe, renderApp } from "../utils";

describe("reasons", () => {
  it("maps codes, message keys and aliases and falls back to a generic entry", () => {
    expect(reasonOf("policy.user_forbidden")).toBe("user_forbidden");
    expect(reasonOf("gateway.ifc_egress_label")).toBe("ifc_egress");
    expect(reasonOf("not_found")).toBe("app_unavailable");
    expect(reasonOf("something_new")).toBe("generic");
    expect(reasonOf(null)).toBe("generic");
    expect(reasonOf("__proto__")).toBe("generic");
    expect(whyPath("policy.killed")).toBe("/help/why?code=killed");
  });

  it("puts every reason into exactly one group and has text for each", () => {
    const grouped = REASON_GROUPS.flatMap((g) => reasonsIn(g));
    expect(new Set(grouped)).toEqual(new Set(Object.keys(REASONS)));
    for (const id of Object.keys(REASONS)) expect(de.whyNot.reasons).toHaveProperty(id);
  });
});

describe("explainer page", () => {
  it("focuses the explanation for the code in the URL", async () => {
    const { container } = renderApp("/help/why?code=policy.separation_of_duties");
    const entry = await screen.findByRole("article", { name: "Four-eyes principle" });
    // Focus moves in an effect after the entry is shown; a busy machine runs it a moment later.
    await waitFor(() => {
      expect(entry).toHaveFocus();
    }, { timeout: 5000 });
    expect(await axe(container)).toHaveNoViolations();
  });

  it("filters explanations by search", async () => {
    renderApp("/help/why");
    await userEvent.type(await screen.findByRole("searchbox", { name: "Search explanations" }), "zzzz-nothing");
    expect(await screen.findByText("No matching explanation")).toBeInTheDocument();
  });
});
