/**
 * Person-facing additions of release 0.2: release-status badge (B-BADGE),
 * platform identity (S5), kiosk shell (S9), "My data" (S10), deputies and
 * review capacity (S2), audit-relevant flag (S11), build rules (S3) and
 * knowledge-map hints (KM-5).
 */
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { MyData } from "../../src/api/contract02";
import { asReleaseStatus } from "../../src/api/contract02";
import { AppStatusBadge, PlatformIdentityNote } from "../../src/components/Governance";
import { BuildRulesDrawer } from "../../src/features/builder/BuildRules";
import { delegableRoles, DeputiesSection, deputyInput, lastDeputyDay, ReviewCapacityCard } from "../../src/features/deputies/Deputies";
import { createActivitySource, keepAliveInterval, secondsLeftAt, SESSION_ENDING, throttled } from "../../src/features/kiosk/idle";
import { KioskIdleGuard } from "../../src/features/kiosk/KioskIdle";
import { deviceLine, kioskPublicView, normaliseCode } from "../../src/features/kiosk/KioskPages";
import { AuditRelevantCard } from "../../src/features/myapps/AuditRelevant";
import { KnowledgeHintsBlock } from "../../src/features/myapps/KnowledgeHints";
import { usesPlatformIdentity } from "../../src/features/runner/FrameBar";
import { createTranslator } from "../../src/i18n";
import { axe, json, LAUNCH, renderApp, renderWithProviders, SESSION, sessionWith } from "../utils";

afterEach(() => {
  vi.useRealTimers();
});

describe("release status badge", () => {
  it("maps 0.1 statuses and unknown values and labels them in both languages", () => {
    expect(asReleaseStatus("draft")).toBe("private");
    expect(asReleaseStatus("team")).toBe("testgroup");
    expect(asReleaseStatus("something-new")).toBe("preview");
    expect(createTranslator("de").t("runner.status.post_review_pending")).toBe("Prüfung ausstehend");
    expect(createTranslator("en").t("runner.status.withVersion", { status: "Reviewed", version: 7 })).toBe("Reviewed · Version 7");
  });

  it("shows status and version as one badge", async () => {
    renderWithProviders(<AppStatusBadge status="testgroup" version={2} />);
    expect(await screen.findByText("Test group · Version 2")).toBeInTheDocument();
  });
});

describe("platform identity", () => {
  it("is flagged when a granted access runs with platform rights", () => {
    const [first] = LAUNCH.data_access;
    if (first === undefined) throw new Error("fixture");
    expect(usesPlatformIdentity(LAUNCH)).toBe(false);
    expect(usesPlatformIdentity({ data_access: [{ ...first, identity: "platform" }] })).toBe(true);
    expect(usesPlatformIdentity({ data_access: [{ ...first, granted: false, identity: "platform" }] })).toBe(false);
  });

  it("names the sources read with platform rights on the data sheet", async () => {
    renderWithProviders(<PlatformIdentityNote sources={["HR view"]} />);
    expect(await screen.findByText(/Read with platform rights: HR view/u)).toBeInTheDocument();
  });
});

describe("kiosk", () => {
  it("normalises enrolment codes and counts down", () => {
    expect(normaliseCode(" abcd 1234 ")).toBe("ABCD-1234");
    expect(secondsLeftAt(30, 0, 12_000)).toBe(18);
    expect(secondsLeftAt(30, 0, 40_000)).toBe(0);
    expect(kioskPublicView("/catalog", "/login")).toBeNull();
    expect(kioskPublicView(undefined, "/login")).toBeNull();
  });

  it("offers sign-in on the start page and enrolment without a session", async () => {
    window.history.pushState({}, "", "/kiosk/enrol");
    const { calls } = renderApp("/kiosk/enrol", { routes: { "GET /gw/v1/session": json({ title: "unauthorized", status: 401 }, 401), "POST /gw/v1/kiosk/enrol": {} } });
    const input = await screen.findByRole("textbox", { name: /Enrolment code/u });
    await userEvent.type(input, "abcd1234");
    await userEvent.click(screen.getByRole("button", { name: "Enrol" }));
    expect(await screen.findByText("The device is enrolled.")).toBeInTheDocument();
    expect(calls.find((c) => c.url.endsWith("/kiosk/enrol"))?.body).toEqual({ code: "ABCD-1234" });
    window.history.pushState({}, "", "/");
  });

  it("warns 20 seconds before the idle end with an alert dialog", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const session = { ...SESSION, kiosk: { device_name: "Hall 3", idle_seconds: 30, max_session_minutes: 60 } };
    renderWithProviders(<KioskIdleGuard />, { session });
    // The guard mounts once the session has loaded; advance second by second until the warning shows.
    for (let i = 0; i < 25 && screen.queryByRole("alertdialog") === null; i += 1) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1000);
      });
    }
    const dialog = await screen.findByRole("alertdialog", { name: "Session ending soon" });
    expect(within(dialog).getByRole("button", { name: "Continue" })).toBeInTheDocument();
    await act(async () => {
      within(dialog).getByRole("button", { name: "Continue" }).click();
      await Promise.resolve();
    });
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });

  it("counts activity from the app frame like input on the shell (UI-02)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const session = { ...SESSION, kiosk: { device_name: "Hall 3", idle_seconds: 30, max_session_minutes: 60 } };
    const activity = createActivitySource();
    const { calls } = renderWithProviders(<KioskIdleGuard activity={activity} />, { session });
    const sessionReads = (): number => calls.filter((c) => c.method === "GET" && c.url === "/gw/v1/session").length;
    // The provider's own session read happens first.
    await waitFor(() => {
      expect(sessionReads()).toBeGreaterThan(0);
    });
    const atStart = sessionReads();
    for (let i = 0; i < 40; i += 1) {
      if (i % 5 === 0) activity.emit();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1000);
      });
      expect(screen.queryByRole("alertdialog")).toBeNull();
    }
    for (let i = 0; i < 15 && screen.queryByRole("alertdialog") === null; i += 1) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1000);
      });
    }
    const dialog = await screen.findByRole("alertdialog", { name: "Session ending soon" });
    // The frame's activity also kept the server session alive, throttled to every 10 s.
    expect(sessionReads() - atStart).toBeGreaterThanOrEqual(3);
    expect(sessionReads() - atStart).toBeLessThanOrEqual(5);
    // During the warning, frame activity does not hide it; only "Continue" does.
    act(() => {
      activity.emit();
    });
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
    // Glove-size buttons (UI-12).
    for (const name of ["Continue", "Switch person"]) {
      expect(within(dialog).getByRole("button", { name })).toHaveClass("btn--kiosk");
    }
  });

  it("lets the shell drop what it holds before the person is signed out (ADR-0115)", async () => {
    const session = { ...SESSION, kiosk: { device_name: "Hall 3", idle_seconds: 30, max_session_minutes: 60 } };
    const order: string[] = [];
    const ending = (): void => {
      order.push("ending");
    };
    window.addEventListener(SESSION_ENDING, ending);
    try {
      const { calls } = renderWithProviders(<KioskIdleGuard />, { session, routes: { "POST /gw/v1/auth/logout": () => (order.push("logout"), new Response(null, { status: 204 })) } });
      vi.useFakeTimers({ shouldAdvanceTime: true });
      for (let i = 0; i < 25 && screen.queryByRole("alertdialog") === null; i += 1) {
        await act(async () => {
          await vi.advanceTimersByTimeAsync(1000);
        });
      }
      await act(async () => {
        within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Switch person" }).click();
        await Promise.resolve();
      });
      await waitFor(() => {
        expect(calls.some((c) => c.url.endsWith("/logout"))).toBe(true);
      });
      expect(order[0]).toBe("ending");
    } finally {
      window.removeEventListener(SESSION_ENDING, ending);
    }
  });

  it("throttles the server keep-alive", () => {
    const clock = { now: 0 };
    const action = vi.fn();
    const ping = throttled(action, 10_000, () => clock.now);
    ping();
    ping();
    clock.now = 9_999;
    ping();
    clock.now = 10_000;
    ping();
    expect(action).toHaveBeenCalledTimes(2);
    expect(keepAliveInterval(30)).toBe(10_000);
    expect(keepAliveInterval(600)).toBe(200_000);
  });

  it("removes its listener from the activity source when unmounted", () => {
    const activity = createActivitySource();
    const listener = vi.fn();
    const off = activity.subscribe(listener);
    activity.emit();
    off();
    activity.emit();
    expect(listener).toHaveBeenCalledTimes(1);
  });

  it("shows the device name and location on the signed-out start page (UI-12)", async () => {
    window.history.pushState({}, "", "/kiosk");
    renderApp("/kiosk", {
      routes: {
        "GET /gw/v1/session": json({ title: "unauthorized", status: 401 }, 401),
        "GET /gw/v1/kiosk/device": { device_name: "Hall 3 terminal", location: "Shipping" },
      },
    });
    expect(await screen.findByText("Device: Hall 3 terminal · Shipping")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveClass("btn--kiosk");
    window.history.pushState({}, "", "/");
  });

  it("shows the tenant's name, logo and accent on a signed-in terminal (ADR-0059)", async () => {
    const session = { ...SESSION, kiosk: { device_name: "Hall 3", idle_seconds: 300, max_session_minutes: 60 } };
    const { calls } = renderApp("/kiosk", {
      session,
      routes: {
        "GET /api/v1/branding": { name: "Muster Werke", tagline: "Werk Nord", accent: "custom", accent_color: "#2f9e6e", accent_text: "#07070a", logo_url: "/api/v1/branding/logo?v=abc" },
        "GET /api/v1/apps/catalog": { items: [], next_page_token: null },
      },
    });
    const brand = await screen.findByTestId("kiosk-brand");
    await waitFor(() => { expect(within(brand).getByText("Muster Werke")).toBeInTheDocument(); });
    expect(within(brand).getByText("Werk Nord")).toBeInTheDocument();
    expect(brand.querySelector("img")?.getAttribute("src")).toBe("/api/v1/branding/logo?v=abc");
    expect(screen.getByRole("heading", { level: 1, name: "Hall 3" })).toBeInTheDocument();
    await waitFor(() => { expect(document.documentElement.style.getPropertyValue("--color-primary")).not.toBe(""); });
    // Only the effective branding is read: a terminal never asks for the administration view.
    expect(calls.some((c) => c.url.includes("/admin/branding"))).toBe(false);
  });

  it("leads a console page at a terminal to the start page, never to the catalog (S9)", async () => {
    const session = { ...SESSION, kiosk: { device_name: "Hall 3", idle_seconds: 300, max_session_minutes: 60 } };
    const { calls } = renderApp("/catalog", {
      session,
      routes: { "GET /api/v1/apps/catalog": { items: [], next_page_token: null } },
    });
    expect(await screen.findByRole("heading", { level: 1, name: "Hall 3" })).toBeInTheDocument();
    // The catalog's filters are not open to a terminal; the page that asks for them is never shown.
    expect(calls.some((c) => c.url.includes("/apps/facets"))).toBe(false);
    expect(screen.queryByText(/filters could not be loaded/iu)).toBeNull();
  });

  it("shows no device line on a browser that is not enrolled", async () => {
    window.history.pushState({}, "", "/kiosk");
    renderApp("/kiosk", {
      routes: {
        "GET /gw/v1/session": json({ title: "unauthorized", status: 401 }, 401),
        "GET /gw/v1/kiosk/device": json({ title: "not found", status: 404, code: "not_found" }, 404),
      },
    });
    expect(await screen.findByRole("link", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.queryByTestId("kiosk-device")).toBeNull();
    expect(deviceLine({ device_name: "Hall 3", location: " " })).toBe("Hall 3");
    window.history.pushState({}, "", "/");
  });

  it("uses glove-size controls on the enrolment form (UI-12)", async () => {
    window.history.pushState({}, "", "/kiosk/enrol");
    renderApp("/kiosk/enrol", { routes: { "GET /gw/v1/session": json({ title: "unauthorized", status: 401 }, 401) } });
    const input = await screen.findByRole("textbox", { name: /Enrolment code/u });
    expect(input.closest(".kiosk")).not.toBeNull();
    expect(input).toHaveClass("input");
    expect(screen.getByRole("button", { name: "Enrol" })).toHaveClass("btn--kiosk");
    window.history.pushState({}, "", "/");
  });
});

const MY_DATA: MyData = {
  profile: { display_name: "Erika Muster", department: "", groups_count: 3, roles: ["default-roles-papaia-studio", "offline_access", "team_reviewer", "uma_authorization"] },
  qualifications: [{ level: "Q2", source: "lms", achieved_at: "2026-01-10T00:00:00Z", valid_until: null }],
  apps_owned: [
    { name: "Shift plan", role: "accountable" },
    { name: "Canteen", role: "deputy" },
  ],
  legacy_tools_owned: 0,
  store_rows: [
    { app_name: "Shift plan", table_label: "Notes", rows: 12 },
    { app_name: "", table_label: "", rows: 3, other_apps: true },
  ],
  requests: [{ id: "r-0", kind: "access", status: "export_approved", created_at: "2026-11-01T08:00:00Z" }],
  not_held: ["keystrokes", "screen_time"],
};

const DIGEST = {
  address_hint: "b…@example.org",
  enabled: true,
  cadence: "daily",
  immediate: false,
  locale: "de",
  idp_locale: "en",
  last_sent_at: null,
  created_at: "2026-11-02T08:00:00Z",
  pending_mails: 1,
  served_periods: 4,
} as const;

describe("my data", () => {
  it("shows what is stored and what is not, and sends a request", async () => {
    const { calls, container } = renderApp("/me/data", { routes: { "GET /api/v1/me/data": MY_DATA, "POST /api/v1/me/data/requests": { id: "r-1", kind: "access", status: "open", created_at: "2026-11-15T08:00:00Z" } } });
    expect(await screen.findByText("Erika Muster")).toBeInTheDocument();
    expect(screen.getByText("Keystrokes.")).toBeInTheDocument();
    // Apps the person cannot open appear without name or table (RT-09).
    expect(screen.getByText("Other apps you cannot open")).toBeInTheDocument();
    // Platform roles with labels only; identity-provider internals are counted, not named (UI-15).
    expect(screen.getByText("Team review")).toBeInTheDocument();
    expect(screen.queryByText(/default-roles|offline_access|uma_authorization/u)).toBeNull();
    expect(screen.getByText(/Plus 3 technical roles of your identity provider/u)).toBeInTheDocument();
    expect(screen.getByText("· Accountable")).toBeInTheDocument();
    expect(screen.getByText("· Deputy")).toBeInTheDocument();
    expect(screen.getByText("Copy approved")).toBeInTheDocument();
    expect(screen.queryByText("export_approved")).toBeNull();
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(screen.getByRole("button", { name: "Request a copy" }));
    const dialog = await screen.findByRole("dialog", { name: "Request a copy of your data" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Send request" }));
    expect(await screen.findByText("Request sent.")).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST" && c.url.endsWith("/me/data/requests"))?.body).toEqual({ kind: "access", note: "" });
  });

  it("shows the works-council mail reminder subscription (Art. 15 completeness)", async () => {
    const { container } = renderApp("/me/data", { routes: { "GET /api/v1/me/data": { ...MY_DATA, works_council_digest: DIGEST } } });
    expect(await screen.findByRole("heading", { name: "Works-council mail reminder" })).toBeInTheDocument();
    expect(screen.getByText("b…@example.org")).toBeInTheDocument();
    expect(screen.getByText("Daily")).toBeInTheDocument();
    expect(screen.getByText("German")).toBeInTheDocument();
    expect(screen.getByText("Not yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Change the mail reminder" })).toHaveAttribute("href", "/compliance/works-council");
    expect(await axe(container)).toHaveNoViolations();
  });

  it("has no mail reminder section without a subscription", async () => {
    renderApp("/me/data", { routes: { "GET /api/v1/me/data": { ...MY_DATA, works_council_digest: null } } });
    expect(await screen.findByText("Erika Muster")).toBeInTheDocument();
    expect(screen.queryByText("Works-council mail reminder")).toBeNull();
  });

  it("labels relations and statuses in German too", async () => {
    const { t } = createTranslator("de");
    expect(t("myData.ownerRoles.accountable")).toBe("Verantwortlich");
    expect(t("myData.ownerRoles.deputy")).toBe("Vertretung");
    expect(t("myData.statuses.searched")).toBe("In Bearbeitung");
  });

  it("is in the command palette", async () => {
    renderApp("/catalog", { routes: { "GET /api/v1/apps/catalog": { items: [], next_page_token: null } } });
    await screen.findByRole("heading", { level: 1 });
    await userEvent.keyboard("{Control>}k{/Control}");
    await userEvent.type(await screen.findByRole("combobox", { name: "Command palette" }), "My data");
    expect(screen.getByRole("option", { name: /My data/u })).toBeInTheDocument();
  });
});

describe("deputies", () => {
  it("checks the form and offers only held review roles", () => {
    expect(delegableRoles(["team_reviewer", "auditor"])).toEqual(["team_reviewer"]);
    expect(deputyInput({ sub: "u-anna", roles: [], from: "2026-12-01", until: "2026-12-10" })).toEqual({ error: "roles" });
    expect(deputyInput({ sub: "u-anna", roles: ["team_reviewer"], from: "2026-12-10", until: "2026-12-01" })).toEqual({ error: "period" });
    // At most 90 days: from the start of the first to the end of the last day.
    expect(deputyInput({ sub: "u-anna", roles: ["team_reviewer"], from: "2026-12-01", until: "2027-03-01" })).toEqual({ error: "periodTooLong" });
    expect("input" in deputyInput({ sub: "u-anna", roles: ["team_reviewer"], from: "2026-12-01", until: "2027-02-27" })).toBe(true);
    // The limit is the organisation's setting from the server (ADR-0074), e.g. parental leave.
    expect("input" in deputyInput({ sub: "u-anna", roles: ["team_reviewer"], from: "2026-12-01", until: "2029-11-29" }, 1095)).toBe(true);
    expect(deputyInput({ sub: "u-anna", roles: ["team_reviewer"], from: "2026-12-01", until: "2029-11-30" }, 1095)).toEqual({ error: "periodTooLong" });
    expect(deputyInput({ sub: "u-anna", roles: ["team_reviewer"], from: "2026-12-01", until: "2026-12-02" }, 1)).toEqual({ error: "periodTooLong" });
    expect(lastDeputyDay("2026-12-01", 90)).toBe("2027-02-28");
    expect(lastDeputyDay("2026-12-01", 1)).toBe("2026-12-01");
    expect(lastDeputyDay("", 90)).toBeUndefined();
    const ok = deputyInput({ sub: "u-anna", roles: ["team_reviewer"], from: "2026-12-01", until: "2026-12-10" });
    expect("input" in ok && ok.input.deputy_sub).toBe("u-anna");
  });

  it("offers approvals by name to people without a review role, when somebody could stand in", async () => {
    const routes = {
      "GET /api/v1/me/deputies": [],
      "GET /api/v1/me/deputies/candidates": [{ sub: "u-pia", display_name: "Pia Person", roles: ["named"] }],
      "POST /api/v1/me/deputies": { id: "d-1", deputy: { sub: "u-pia", display_name: "Pia Person" }, roles: ["named"], valid_from: "2026-12-01T00:00:00Z", valid_until: "2026-12-10T00:00:00Z" },
    };
    const { calls } = renderWithProviders(<DeputiesSection roles={["employee"]} reviewer />, { routes });
    const choice = await screen.findByRole("checkbox", { name: "By name or through a group" });
    expect(choice).toBeChecked();
    await userEvent.click(screen.getByRole("combobox", { name: /Deputy/u }));
    await userEvent.click(await screen.findByRole("option", { name: /Pia Person/u }));
    const [from, until] = document.querySelectorAll<HTMLInputElement>('input[type="date"]');
    if (from === undefined || until === undefined) throw new Error("date fields");
    await userEvent.type(from, "2026-12-01");
    await userEvent.type(until, "2026-12-10");
    await userEvent.click(screen.getByRole("button", { name: "Record deputy" }));
    await waitFor(() => {
      expect(calls.find((c) => c.method === "POST")?.body).toMatchObject({ deputy_sub: "u-pia", roles: ["named"] });
    });
    // Nobody named with them: nothing to offer.
    const alone = renderWithProviders(<DeputiesSection roles={["employee"]} reviewer />, { routes: { "GET /api/v1/me/deputies/candidates": [] } });
    await waitFor(() => {
      expect(alone.calls.some((c) => c.url.includes("/me/deputies/candidates"))).toBe(true);
    });
    expect(within(alone.container).queryByRole("heading", { name: "Deputies" })).toBeNull();
  });

  it("lists deputies and adds one", async () => {
    const { calls, container } = renderWithProviders(<DeputiesSection roles={["team_reviewer"]} />, {
      session: sessionWith(["team_reviewer"]),
      routes: {
        "GET /api/v1/me/deputies": [],
        "GET /api/v1/me/deputies/candidates": [
          { sub: "u-anna", display_name: "Anna Berger", roles: ["team_reviewer"] },
          { sub: "u-dpo", display_name: "Dora Datenschutz", roles: ["dpo"] },
        ],
        "POST /api/v1/me/deputies": { id: "d-1", deputy: { sub: "u-anna", display_name: "Anna" }, roles: ["team_reviewer"], valid_from: "2026-12-01T00:00:00Z", valid_until: "2026-12-10T23:59:59Z" },
      },
    });
    expect(await screen.findByText("No deputy recorded.")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    // A person picker by name instead of a raw account id (UI-14).
    expect(screen.queryByText(/Account ID|email address/u)).toBeNull();
    const picker = await screen.findByRole("combobox", { name: /Deputy/u });
    await userEvent.type(picker, "Ann");
    // Only people holding every chosen role are offered.
    expect(screen.queryByRole("option", { name: /Dora/u })).toBeNull();
    await userEvent.click(await screen.findByRole("option", { name: /Anna Berger/u }));
    const dates = container.querySelectorAll<HTMLInputElement>('input[type="date"]');
    const [from, until] = dates;
    if (from === undefined || until === undefined) throw new Error("date fields");
    await userEvent.type(from, "2026-12-01");
    await userEvent.type(until, "2026-12-10");
    await userEvent.click(screen.getByRole("button", { name: "Record deputy" }));
    expect(await screen.findByText("Deputy recorded.")).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")?.body).toMatchObject({ deputy_sub: "u-anna", roles: ["team_reviewer"] });
  });

  it("bounds the end date by the organisation's deputy period from the server", async () => {
    const { container } = renderWithProviders(<DeputiesSection roles={["team_reviewer"]} />, {
      session: sessionWith(["team_reviewer"]),
      routes: {
        "GET /api/v1/me": { sub: "u-erika", tenant: "default", roles: ["team_reviewer"], groups: [], qualification: { level: "Q4", maintenance_level: "Q4", state: "valid" }, deputy_max_days: 1095 },
        "GET /api/v1/me/deputies": [],
        "GET /api/v1/me/deputies/candidates": [{ sub: "u-anna", display_name: "Anna Berger", roles: ["team_reviewer"] }],
      },
    });
    expect(await screen.findByText(/At most 1095 days from the start/u)).toBeInTheDocument();
    const [from, until] = container.querySelectorAll<HTMLInputElement>('input[type="date"]');
    if (from === undefined || until === undefined) throw new Error("date fields");
    await userEvent.type(from, "2026-12-01");
    expect(until).toHaveAttribute("min", "2026-12-01");
    expect(until).toHaveAttribute("max", "2029-11-29");
  });

  it("explains when nobody can stand in and names an unknown person clearly", async () => {
    renderWithProviders(<DeputiesSection roles={["team_reviewer"]} />, {
      session: sessionWith(["team_reviewer"]),
      routes: { "GET /api/v1/me/deputies": [], "GET /api/v1/me/deputies/candidates": [] },
    });
    expect(await screen.findByText(/Nobody else holds one of your review roles yet/u)).toBeInTheDocument();
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(createTranslator("en").t("errors.codes.deputy_unknown")).toMatch(/not found/u);
    expect(createTranslator("de").t("errors.codes.deputy_unknown")).toMatch(/nicht gefunden/u);
  });

  it("is linked from the review queue and the command palette", async () => {
    renderApp("/reviews", { session: sessionWith(["team_reviewer"]), routes: { "GET /api/v1/reviews": { items: [], next_page_token: null } } });
    expect(await screen.findByRole("link", { name: /Name a deputy/u })).toHaveAttribute("href", "/qualification#deputies");
    await userEvent.keyboard("{Control>}k{/Control}");
    await userEvent.type(await screen.findByRole("combobox", { name: "Command palette" }), "deputies");
    expect(screen.getByRole("option", { name: /My deputies/u })).toBeInTheDocument();
  });

  it("renders nothing for people without a review role", async () => {
    renderWithProviders(<DeputiesSection roles={["auditor"]} />);
    expect(screen.queryByRole("heading", { name: "Deputies" })).toBeNull();
  });

  it("warns about tiers without enough reviewers", async () => {
    renderWithProviders(<ReviewCapacityCard />, {
      routes: { "GET /api/v1/admin/reviewer-capacity": { per_tier: [{ tier: "H", open: 4, overdue: 2, median_hours_to_decision_90d: 30, role_holders: 1, holders_with_deputy: 0 }], warnings: ["single_holder"] } },
    });
    expect(await screen.findByText(/only one person holds the role/u)).toBeInTheDocument();
    expect(screen.getByText("1, 0 of them with a deputy")).toBeInTheDocument();
  });
});

describe("audit-relevant flag", () => {
  it("shows the forced state and lets security force it with a reason", async () => {
    const { calls } = renderWithProviders(<AuditRelevantCard app={{ id: "app-1", audit_relevant: true, audit_relevant_forced: false } as { id: string }} builderHref="/build/app-1" />, {
      session: sessionWith(["iso"]),
      routes: { "POST /api/v1/apps/app-1:set-audit-relevant": {} },
    });
    expect(await screen.findByText("Audit-relevant")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("switch", { name: /Enforce by administration/u }));
    const dialog = await screen.findByRole("dialog", { name: "Make the assessment mandatory" });
    await userEvent.type(within(dialog).getByRole("textbox"), "IFS audit");
    await userEvent.click(within(dialog).getByRole("button", { name: "Confirm" }));
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ value: true, reason: "IFS audit" });
  });
});

describe("builder helpers", () => {
  it("shows the build rules with a copy button and the vetted libraries", async () => {
    renderWithProviders(<BuildRulesDrawer open onClose={() => undefined} />, {
      routes: { "GET /api/v1/builder/prompt-pack": { locale: "en", markdown: "# Rules\nUse the SDK.", libraries: [{ name: "chart.js", version: "4.4.1", license: "MIT", purpose: "Charts" }] } },
    });
    expect(await screen.findByRole("button", { name: "Copy for chat assistant" })).toBeInTheDocument();
    expect(screen.getByRole("rowheader", { name: "chart.js" })).toBeInTheDocument();
  });

  it("words the three knowledge-hint cases and hides itself without a map", async () => {
    const first = renderWithProviders(
      <KnowledgeHintsBlock
        hints={{
          available: true,
          hints: [
            { source_id: "s1", system: "ERP", kind: "studio_connector", connector: "erp", suggested_scopes: ["tool:erp/get_order:read"] },
            { source_id: "s2", system: "CRM", kind: "not_connected", connector: null, suggested_scopes: [] },
          ],
        }}
      />,
    );
    expect(await screen.findByText(/Usable through the integration erp/u)).toBeInTheDocument();
    expect(screen.getByText(/Ask the platform administrators/u)).toBeInTheDocument();
    first.unmount();
    renderWithProviders(<KnowledgeHintsBlock hints={{ available: false, hints: [] }} />);
    expect(screen.queryByText("Where data for this purpose lives")).toBeNull();
  });
});
