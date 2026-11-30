/**
 * Qualification overview: ladder, days left, progress per level.
 */
import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { daysLeft, progressByLevel } from "../../src/features/qualification/QualificationPage";
import { QUALIFICATION } from "../fixtures";
import { axe, present, renderApp } from "../utils";

describe("qualification helpers", () => {
  it("counts whole days left", () => {
    const now = new Date("2026-11-14T12:00:00Z");
    expect(daysLeft("2026-12-01T00:00:00Z", now)).toBe(17);
    expect(daysLeft("2026-11-01T00:00:00Z", now)).toBeLessThan(0);
    expect(daysLeft(null, now)).toBeUndefined();
    expect(daysLeft("not a date", now)).toBeUndefined();
  });

  it("groups module progress by level", () => {
    const progress = progressByLevel([...QUALIFICATION.modules, { ...present(QUALIFICATION.modules[0]), id: "m-x", completed_at: "2026-01-01T00:00:00Z" }]);
    expect(progress.get(2)).toEqual({ done: 1, total: 2 });
    expect(progress.get(3)).toEqual({ done: 0, total: 1 });
  });
});

describe("qualification page", () => {
  it("shows the ladder with the current level and what each level allows", async () => {
    const { container } = renderApp("/qualification", { routes: { "GET /api/v1/qualifications/self": QUALIFICATION } });
    const ladder = await screen.findByRole("list", { name: "Levels" });
    const current = within(ladder).getAllByRole("listitem").find((li) => li.getAttribute("aria-current") === "step");
    expect(current).toHaveTextContent("Q1");
    expect(within(ladder).getByText("Review and approve other people's apps.")).toBeInTheDocument();
    expect(screen.getAllByText(/days? left/u).length).toBeGreaterThan(0);
    expect(await axe(container)).toHaveNoViolations();
  });
});
