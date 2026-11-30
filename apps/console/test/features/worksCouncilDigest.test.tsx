/**
 * Works-council mail reminder (contract §4 M8, ADR-0056): members see which
 * (masked) address gets the mail and change cadence, immediate mails,
 * language and opt-out; other readers of the feed and installations without
 * the digest see nothing.
 */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { WcDigestSettings } from "../../src/api/contract02";
import { PLATFORM_ROLES } from "../../src/features/admin/permissions";
import { digestInput } from "../../src/features/workscouncil/DigestSettings";
import { axe, renderApp, sessionWith } from "../utils";

const SETTINGS: WcDigestSettings = {
  available: true,
  address_known: true,
  address_hint: "b…@example.org",
  address_refused: false,
  enabled: true,
  cadence: "weekly",
  immediate: true,
  locale: null,
  effective_locale: "en",
  last_sent_at: null,
};

const FEED = { "GET /api/v1/works-council/feed": { items: [], next_page_token: null } };

describe("works-council mail reminder", () => {
  it("keeps the other settings when one changes", () => {
    expect(digestInput(SETTINGS, { cadence: "daily" })).toEqual({ enabled: true, cadence: "daily", immediate: true, locale: null });
  });

  it("shows the masked address and saves a change", async () => {
    const { calls, container } = renderApp("/compliance/works-council", {
      routes: {
        ...FEED,
        "GET /api/v1/works-council/digest": SETTINGS,
        "PUT /api/v1/works-council/digest": { ...SETTINGS, cadence: "daily" },
      },
      session: sessionWith([PLATFORM_ROLES.worksCouncil]),
    });
    const card: HTMLElement = (await screen.findByRole("heading", { name: "Mail reminder" })).closest("section") ?? document.body;
    expect(await within(card).findByText(/b…@example\.org/u)).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.selectOptions(within(card).getByRole("combobox", { name: "Overview" }), "daily");
    expect(await screen.findByText("Mail settings saved.")).toBeInTheDocument();
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ enabled: true, cadence: "daily", immediate: true, locale: null });
  });

  it("opts out", async () => {
    const { calls } = renderApp("/compliance/works-council", {
      routes: { ...FEED, "GET /api/v1/works-council/digest": SETTINGS, "PUT /api/v1/works-council/digest": { ...SETTINGS, enabled: false } },
      session: sessionWith([PLATFORM_ROLES.worksCouncilReader]),
    });
    await userEvent.click(await screen.findByRole("switch", { name: "Send me mail reminders" }));
    expect(await screen.findByText("Mail settings saved.")).toBeInTheDocument();
    expect(calls.find((c) => c.method === "PUT")?.body).toMatchObject({ enabled: false });
  });

  it("explains a refused address", async () => {
    renderApp("/compliance/works-council", {
      routes: { ...FEED, "GET /api/v1/works-council/digest": { ...SETTINGS, address_known: false, address_hint: null, address_refused: true } },
      session: sessionWith([PLATFORM_ROLES.worksCouncil]),
    });
    expect(await screen.findByText(/outside the organisation's mail domains/u)).toBeInTheDocument();
  });

  it("is hidden when the digest is off and for readers outside the works council", async () => {
    const off = renderApp("/compliance/works-council", {
      routes: { ...FEED, "GET /api/v1/works-council/digest": { ...SETTINGS, available: false } },
      session: sessionWith([PLATFORM_ROLES.worksCouncil]),
    });
    await screen.findByRole("heading", { level: 1 });
    await new Promise((resolve) => { setTimeout(resolve, 20); });
    expect(screen.queryByRole("heading", { name: "Mail reminder" })).not.toBeInTheDocument();
    off.unmount();
    const dpo = renderApp("/compliance/works-council", { routes: FEED, session: sessionWith([PLATFORM_ROLES.dpoReader]) });
    await screen.findByRole("heading", { level: 1 });
    expect(dpo.calls.some((c) => c.url.includes("works-council/digest"))).toBe(false);
  });
});
