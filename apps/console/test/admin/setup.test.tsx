/**
 * Setup path for the first administrator (STU-31-A3 after Ä-56): three
 * steps, the platform setting "Freigaben: Vier-Augen-Prinzip an|aus" (E-18),
 * and the missing second reviewer named instead of "not allowed".
 */
import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { PLATFORM_ROLES } from "../../src/features/admin/permissions";
import { currentStep } from "../../src/features/admin/setup/SetupPage";
import { createTranslator } from "../../src/i18n";
import { visibleNavigation } from "../../src/layout/navigation";
import { axe, renderApp, sessionWith } from "../utils";

const ON = {
  active_connections: 1,
  four_eyes: { value: "on", source: "catalog" },
  reviewers: 1,
  second_reviewer_missing: true,
};
const OFF = { ...ON, four_eyes: { value: "off", source: "catalog" }, second_reviewer_missing: false };
const ADMIN = sessionWith([PLATFORM_ROLES.platformAdmin], 1);

describe("setup", () => {
  it("is in the menu for platform administrators only", () => {
    const ids = (roles: readonly string[]): string[] => visibleNavigation(roles, 1, () => true).flatMap((s) => s.items.map((i) => i.id));
    expect(ids([PLATFORM_ROLES.platformAdmin])).toContain("setup");
    expect(ids([PLATFORM_ROLES.dataOwner])).not.toContain("setup");
  });

  it("points at the first open step", () => {
    expect(currentStep({ active_connections: 0, second_reviewer_missing: true })).toBe(0);
    expect(currentStep({ active_connections: 2, second_reviewer_missing: true })).toBe(2);
    expect(currentStep({ active_connections: 2, second_reviewer_missing: false })).toBe(3);
  });

  it("shows the setting on and names the missing second person", async () => {
    const { container } = renderApp("/admin/setup", { routes: { "GET /api/v1/admin/setup": ON }, session: ADMIN });
    const step = (await screen.findByRole("heading", { name: "Who reviews" })).closest(".card");
    expect(step).not.toBeNull();
    const card = within(step as HTMLElement);
    expect(card.getByText("Approvals: four-eyes principle")).toBeInTheDocument();
    expect(card.getByText("on")).toBeInTheDocument();
    expect(card.getByText("A second person with the Studio reviewer role is missing for reviews.")).toBeInTheDocument();
    expect(card.queryByText(/not allowed/iu)).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Enable integrations" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Who may build" })).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("shows the setting off without a missing person", async () => {
    renderApp("/admin/setup", { routes: { "GET /api/v1/admin/setup": OFF }, session: ADMIN });
    const step = (await screen.findByRole("heading", { name: "Who reviews" })).closest(".card");
    const card = within(step as HTMLElement);
    expect(card.getByText("off")).toBeInTheDocument();
    expect(card.queryByText(/second person with the Studio reviewer role is missing/u)).not.toBeInTheDocument();
  });

  it("uses the German wording of the specification", () => {
    const de = createTranslator("de");
    expect(`${de.t("adminArea.setup.reviewers.setting")} ${de.t("adminArea.setup.reviewers.on")}|${de.t("adminArea.setup.reviewers.off")}`).toBe("Freigaben: Vier-Augen-Prinzip an|aus");
    expect(de.t("adminArea.setup.reviewers.missing")).toBe("Für die Prüfung fehlt eine zweite Person mit der Rolle Studio-Prüfer.");
    expect(de.t("adminArea.setup.reviewers.title")).toBe("Wer prüft");
  });
});
