/**
 * Permanent notice in single-domain mode (modul-studio S-08 Nr. 7, STU-25-A8).
 *
 * Without a second domain the app host lies below the console's base domain
 * (E-20). Every page of the console then shows, at the top, a notice with
 * role `status` that cannot be closed: title, risk and remedy with a link to
 * the handbook. With a second domain there is no notice.
 */
import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ROLES } from "../src/api/types";
import { appDomainMode, parseRuntimeConfig } from "../src/config";
import { APP_DOMAIN_EXAMPLE, APP_DOMAIN_HANDBOOK_URL } from "../src/layout/AppDomainNotice";
import { de } from "../src/i18n/de";
import { contrast, resolveColours, section } from "./tokenValues";
import { axe, CONFIG, renderApp, sessionWith } from "./utils";

const SINGLE = { ...CONFIG, usercontentOrigin: "https://apps.example.test", appDomainMode: "single-domain" } as const;

const ROUTES = {
  "GET /api/v1/catalog": { items: [], next_page_token: null },
  "GET /api/v1/catalog/facets": { departments: [], templates: [] },
};

const PAGES = ["/catalog", "/apps", "/qualification", "/admin/overview", "/inventory", "/compliance/audit", "/does-not-exist"];

describe("appDomainMode", () => {
  it.each([
    ["https://studio.example.com", "https://example-apps.com", "two-origins"],
    ["https://studio.itest.papaia.localhost:8443", "https://itest.papaia-apps.localhost:8443", "two-origins"],
    ["https://studio.example.com", "https://apps.example.com", "single-domain"],
    ["https://studio.example.com", "https://crm.apps.example.com", "single-domain"],
    ["https://studio.itest.papaia.localhost:8443", "https://apps.itest.papaia.localhost:8443", "single-domain"],
    ["http://localhost:5173", "http://127.0.0.1:5174", "two-origins"],
    // Below a top-level domain of one label two names are separate sites.
    ["https://papaia-studio.localhost", "https://papaia-studio-apps.localhost", "two-origins"],
    ["https://studio.x.localhost", "https://apps.x.localhost", "single-domain"],
    ["https://studio.localhost", "https://apps.studio.localhost", "single-domain"],
    ["https://studio.internal", "https://apps.internal", "two-origins"],
  ])("%s with apps at %s is %s", (shell, apps, mode) => {
    expect(appDomainMode(shell, apps)).toBe(mode);
  });

  it("is part of the runtime configuration, derived from the shell and app origins", () => {
    expect(parseRuntimeConfig({ usercontentOrigin: "https://apps.example.com" }, "https://studio.example.com").appDomainMode).toBe("single-domain");
    expect(parseRuntimeConfig({ usercontentOrigin: "https://example-apps.com" }, "https://studio.example.com").appDomainMode).toBe("two-origins");
  });
});

describe("single-domain notice", () => {
  it.each(PAGES)("is shown on %s with role status, the fixed text and the handbook link", async (path) => {
    renderApp(path, { routes: ROUTES, config: SINGLE, session: sessionWith([ROLES.admin], 4) });
    const notice = await screen.findByRole("status", { name: "Studio apps run under your main domain" });
    expect(notice).toHaveTextContent(/share the site with papaia/u);
    expect(notice).toHaveTextContent(/second domain only for Studio apps/u);
    expect(notice).toHaveTextContent("(for example <name>-apps.<tld>)");
    const link = within(notice).getByRole("link", { name: /operations handbook/u });
    expect(link).toHaveAttribute("href", APP_DOMAIN_HANDBOOK_URL);
    // Permanent: nothing in it closes or hides it.
    expect(within(notice).queryByRole("button")).toBeNull();
  });

  it("is shown to people without an administration role as well", async () => {
    renderApp("/catalog", { routes: ROUTES, config: SINGLE, session: sessionWith([], 1) });
    expect(await screen.findByRole("status", { name: "Studio apps run under your main domain" })).toBeInTheDocument();
  });

  it("sits above the page, before the console's content", async () => {
    renderApp("/catalog", { routes: ROUTES, config: SINGLE });
    const notice = await screen.findByRole("status", { name: "Studio apps run under your main domain" });
    const content = screen.getByTestId("console-content");
    expect(notice.compareDocumentPosition(content) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it.each(PAGES.slice(0, 3))("is absent with a second domain on %s", async (path) => {
    renderApp(path, { routes: ROUTES, session: sessionWith([ROLES.admin], 4) });
    await screen.findByRole("main");
    expect(screen.queryByRole("status", { name: "Studio apps run under your main domain" })).toBeNull();
    expect(screen.queryByText("Studio apps run under your main domain")).toBeNull();
  });

  it("uses the fixed German wording of S-08 Nr. 7", () => {
    expect(de.appDomain.title).toBe("Studio-Apps laufen unter Ihrer Hauptdomain");
    expect(de.appDomain.risk).toBe(
      "Apps teilen sich die Website mit papaia. Sandbox und Sicherheitsrichtlinie schützen weiter, doch Apps sind von Anmeldung und Verwaltung schwächer getrennt als mit einer eigenen Domain.",
    );
    // The example domain is a placeholder value: catalogue texts carry no markup (W5).
    expect(de.appDomain.remedy.replace("{example}", APP_DOMAIN_EXAMPLE)).toBe(
      "Richten Sie eine zweite Domain nur für Studio-Apps ein (z. B. <name>-apps.<tld>) und tragen Sie sie in der Installation als Domain für Studio-Apps ein.",
    );
  });

  it("has no axe violations", async () => {
    const { container } = renderApp("/catalog", { routes: ROUTES, config: SINGLE });
    await screen.findByRole("status", { name: "Studio apps run under your main domain" });
    expect(await axe(container)).toHaveNoViolations();
  });
});

/*
 * Contrast of the notice (WCAG, contrast minimum): it is the kit's warning alert, text in
 * the kit's text colour on the warning tint, in light and dark mode. jsdom
 * cannot render, so the tokens are resolved from the kit's values.
 */
describe("notice contrast", () => {
  it("reads at 4.5:1 in both themes and is the kit's warning alert", async () => {
    const roles = section("/* Colour roles");
    for (const theme of ["light", "dark"] as const) {
      const colours = resolveColours(roles, theme);
      expect(contrast(colours["color-text"] ?? "", colours["color-warning-surface"] ?? ""), theme).toBeGreaterThanOrEqual(4.5);
    }
    renderApp("/catalog", { routes: ROUTES, config: SINGLE });
    const notice = await screen.findByRole("status", { name: "Studio apps run under your main domain" });
    expect(notice).toHaveClass("pk-alert", "alert--warning");
    expect(notice).toHaveAttribute("data-pk-tone", "warning");
  });
});
