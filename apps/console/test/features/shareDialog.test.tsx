/**
 * Sharing tab and share dialog (STU-11, spec S-13 no. 1, 4, 5): recipients
 * from the group directory by display name, the fixed sentence and one line
 * per app table, revocation that names the group and keeps the data, and the
 * mark for an owner who has left (PLT-68).
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { rightsSentence, shareLabel, tableLine } from "../../src/features/myapps/sharing";
import { createTranslator } from "../../src/i18n";
import { APP, page } from "../fixtures";
import { axe, json, present, renderApp } from "../utils";

const VERTRIEB = "6f1c2d9e-0b7a-4c55-9d1e-7a1b2c3d4e5f";
const BUCHHALTUNG = "1a2b3c4d-5e6f-4a1b-8c2d-3e4f5a6b7c8d";

const SHARES = {
  owner_active: true,
  shares: [
    { id: "s-team", audience_kind: "idp_group", principal: "controlling", label: null, role: "viewer", state: "active", created_at: "2026-11-20T08:00:00Z", revoked_at: null },
    { id: "s-sales", audience_kind: "idp_group", principal: VERTRIEB, label: { de: "Vertrieb", en: "Sales" }, role: "viewer", state: "active", created_at: "2026-11-21T08:00:00Z", revoked_at: null },
    { id: "s-old", audience_kind: "organisation", principal: null, label: null, role: "viewer", state: "revoked", created_at: "2026-11-19T08:00:00Z", revoked_at: "2026-11-19T09:00:00Z" },
  ],
};

const OPTIONS = {
  directory: "ok",
  audiences: ["only_me", "persons", "idp_group", "organisation"],
  groups: [
    { id: BUCHHALTUNG, path: "/buchhaltung", label: { de: "Buchhaltung", en: "Accounting" }, mine: true },
    { id: VERTRIEB, path: "/vertrieb", label: { de: "Vertrieb", en: "Sales" }, mine: false },
  ],
  connections: ["Archive"],
  tables: [{ table: "notes", readers: [{ owner: true, label: null }, { owner: false, label: "Accounting" }, { owner: false, label: "Sales" }], writers: [{ owner: false, label: "Accounting" }] }],
};

const ROUTES = {
  "GET /api/v1/apps/app-1": APP,
  "GET /api/v1/apps/app-1/data-flows": { app_id: "app-1", name: APP.name, slug: APP.slug, release_id: "r1", label_ceiling: "internal", sources: [], sinks: [], warnings: [] },
  "GET /api/v1/apps/app-1/owners": { accountable: "u-max", deputy: null },
  "GET /api/v1/apps/app-1/releases": page([]),
  "GET /api/v1/apps/app-1/problem-reports": page([]),
  "GET /api/v1/apps/app-1/shares": SHARES,
  "GET /api/v1/apps/app-1/share-options": OPTIONS,
  "GET /api/v1/me": { sub: "u-erika", tenant: "default", roles: [], groups: [], qualification: { level: "Q2", maintenance_level: "Q2", state: "valid" } },
};

describe("sharing texts", () => {
  const en = createTranslator("en");
  const de = createTranslator("de");

  it("uses the fixed sentence of the specification", () => {
    expect(rightsSentence(de, [])).toBeUndefined();
    expect(rightsSentence(de, ["Archiv"])).toBe("Jede Person sieht in dieser App nur die Daten, die sie in Archiv selbst sehen darf. Ihre Daten werden nicht weitergegeben.");
    expect(rightsSentence(de, ["Archiv", "ERP"])).toBe("Jede Person sieht in dieser App nur die Daten, die sie in den verbundenen Systemen selbst sehen darf. Ihre Daten werden nicht weitergegeben.");
    expect(rightsSentence(en, ["Archive"])).toBe("Every person sees in this app only the data they may see in Archive themselves. Their data is not passed on.");
  });

  it("writes one line per table with readers and writers", () => {
    expect(tableLine(de, present(OPTIONS.tables[0]))).toBe("Tabelle ‚notes‘: lesen: Verantwortliche der App, Accounting, Sales · schreiben: Accounting");
    expect(tableLine(de, { table: "form", readers: [{ owner: true, audience: false, label: null }], writers: [{ owner: false, audience: true, label: null }] })).toBe(
      "Tabelle ‚form‘: lesen: Verantwortliche der App · schreiben: alle, die die App öffnen dürfen",
    );
    expect(tableLine(en, { table: "log", readers: [], writers: [] })).toBe("Table ‘log’: read: nobody · write: nobody");
  });

  it("names a share by its display name in the current language", () => {
    expect(shareLabel(de, present(SHARES.shares[1]))).toBe("Vertrieb");
    expect(shareLabel(en, present(SHARES.shares[1]))).toBe("Sales");
    expect(shareLabel(en, present(SHARES.shares[0]))).toBe("controlling");
    expect(shareLabel(en, present(SHARES.shares[2]))).toBe("Everyone in the company");
  });
});

describe("sharing tab", () => {
  it("lists who the app is shared with and revokes a group share keeping the data", async () => {
    const user = userEvent.setup();
    const { container, calls } = renderApp("/apps/app-1?tab=sharing", {
      routes: { ...ROUTES, "POST /api/v1/apps/app-1/shares/s-sales:revoke": { ...SHARES.shares[1], state: "revoked", revoked_at: "2026-11-23T10:00:00Z" } },
    });
    const list = await screen.findByRole("table", { name: "Shared with" });
    expect(await within(list).findByText("Sales")).toBeInTheDocument();
    expect(within(list).getByText("controlling")).toBeInTheDocument();
    // Revoked shares are history, not offered for revocation.
    expect(within(list).queryByText("Everyone in the company")).not.toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    await user.click(screen.getByRole("button", { name: "Revoke sharing with Sales" }));
    const dialog = await screen.findByRole("dialog", { name: "Revoke sharing with “Sales”?" });
    expect(within(dialog).getByText(/lose access within one minute\. The app's data is kept\./u)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Revoke sharing" }));
    await waitFor(() => {
      expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/shares/s-sales:revoke"))).toBe(true);
    });
  });

  it("marks an app whose owner is no longer active", async () => {
    renderApp("/apps/app-1?tab=sharing", { routes: { ...ROUTES, "GET /api/v1/apps/app-1/shares": { ...SHARES, owner_active: false } } });
    expect(await screen.findByText("Owner no longer active")).toBeInTheDocument();
  });

  it("shares with a directory group in three steps and says that review comes first", async () => {
    const user = userEvent.setup();
    const { calls } = renderApp("/apps/app-1?tab=sharing", {
      routes: {
        ...ROUTES,
        "POST /api/v1/apps/app-1/shares": () => json({ id: "s-new", audience_kind: "idp_group", principal: VERTRIEB, label: { de: "Vertrieb", en: "Sales" }, role: "viewer", state: "pending_review", created_at: "2026-11-23T10:00:00Z", revoked_at: null }, 201),
      },
    });
    await user.click(await screen.findByRole("button", { name: "Share" }));
    const dialog = await screen.findByRole("dialog", { name: "Share app" });
    const audience = within(dialog).getByRole("group", { name: "Who may use the app?" });
    for (const name of ["Only me", "Named people", "Groups from the directory", "Everyone in the company"]) {
      expect(within(audience).getByRole("radio", { name })).toBeInTheDocument();
    }
    await user.click(within(audience).getByRole("radio", { name: "Groups from the directory" }));
    const groups = within(dialog).getByRole("group", { name: "Groups" });
    const boxes = within(groups).getAllByRole("checkbox");
    // Own groups first.
    expect(boxes.map((b) => b.getAttribute("aria-labelledby") === null ? "" : document.getElementById(b.getAttribute("aria-labelledby") ?? "")?.textContent)).toEqual(["Accounting", "Sales"]);
    expect(within(dialog).getByText("Every person sees in this app only the data they may see in Archive themselves. Their data is not passed on.")).toBeInTheDocument();
    expect(within(dialog).getByText("Table ‘notes’: read: owners of the app, Accounting, Sales · write: Accounting")).toBeInTheDocument();
    await user.click(within(groups).getByRole("checkbox", { name: "Sales" }));
    await user.click(within(dialog).getByRole("button", { name: "Submit" }));
    await waitFor(() => {
      const posted = calls.find((c) => c.method === "POST" && c.url.endsWith("/api/v1/apps/app-1/shares"));
      expect(posted?.body).toEqual({ audience_kind: "idp_group", principal: VERTRIEB, role: "viewer" });
    });
    expect(await screen.findByText(/takes effect once the next version of the app has been reviewed/u)).toBeInTheDocument();
  });

  it("says how many people a group reaches and shows names on demand (usability review)", async () => {
    const user = userEvent.setup();
    renderApp("/apps/app-1?tab=sharing", {
      routes: {
        ...ROUTES,
        "GET /api/v1/apps/app-1/audience-estimate": (call: { url: string }) =>
          json(call.url.includes("names=true") ? { count: 3, names: ["Ali Adler", "Bea Berger"], names_state: "shown" } : { count: 3, names: [], names_state: "not_requested" }),
      },
    });
    await user.click(await screen.findByRole("button", { name: "Share" }));
    const dialog = await screen.findByRole("dialog", { name: "Share app" });
    await user.click(within(dialog).getByRole("radio", { name: "Groups from the directory" }));
    await user.click(within(within(dialog).getByRole("group", { name: "Groups" })).getByRole("checkbox", { name: "Sales" }));
    expect(await within(dialog).findByText(/“Sales” reaches about 3 people\./u)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Show names" }));
    expect(await within(dialog).findByText("Ali Adler, Bea Berger and 1 more")).toBeInTheDocument();
  });

  it("explains that groups are unavailable when the directory is missing", async () => {
    const user = userEvent.setup();
    renderApp("/apps/app-1?tab=sharing", { routes: { ...ROUTES, "GET /api/v1/apps/app-1/share-options": { ...OPTIONS, directory: "absent", groups: [] } } });
    await user.click(await screen.findByRole("button", { name: "Share" }));
    const dialog = await screen.findByRole("dialog", { name: "Share app" });
    await user.click(within(dialog).getByRole("radio", { name: "Groups from the directory" }));
    expect(within(dialog).getByText(/The group directory is not available yet/u)).toBeInTheDocument();
  });
});

describe("sharing before the first share", () => {
  const TEAM_REACH = { owner_active: true, shares: [], list_decides: false, from_release: [{ audience_kind: "idp_group", principal: "controlling", label: null }] };

  it("names who opens the app through the audience of the version, and ends that at once", async () => {
    const { container, calls } = renderApp("/apps/app-1?tab=sharing", { routes: { ...ROUTES, "GET /api/v1/apps/app-1/shares": TEAM_REACH, "POST /api/v1/apps/app-1/shares": { ...SHARES.shares[0], audience_kind: "only_me", principal: null } } });
    expect(await screen.findByText("controlling")).toBeInTheDocument();
    expect(screen.queryByText(/not shared with anybody/u)).toBeNull();
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(screen.getByRole("button", { name: "End access" }));
    const dialog = await screen.findByRole("dialog", { name: "End access for everyone?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "End access" }));
    await waitFor(() => {
      expect(calls.find((c) => c.method === "POST")?.body).toEqual({ audience_kind: "only_me", principal: null, role: "viewer" });
    });
  });

  it("names whom the version in review will open the app to, instead of nobody (GF-5)", async () => {
    const { container } = renderApp("/apps/app-1?tab=sharing", { routes: { ...ROUTES, "GET /api/v1/apps/app-1/shares": { ...TEAM_REACH, from_release: [], after_review: [{ audience_kind: "idp_group", principal: "g-1", label: { de: "Controlling", en: "Controlling" } }] } } });
    expect(await screen.findByText(/waiting for review\. Once it is approved, the app is used by/u)).toBeInTheDocument();
    expect(screen.getByText("Controlling")).toBeInTheDocument();
    expect(screen.getByText("Waiting for review")).toBeInTheDocument();
    expect(screen.queryByText(/not shared with anybody/u)).toBeNull();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("says that nobody else opens the app only when that is so", async () => {
    renderApp("/apps/app-1?tab=sharing", { routes: { ...ROUTES, "GET /api/v1/apps/app-1/shares": { ...TEAM_REACH, from_release: [] } } });
    expect(await screen.findByText(/not shared with anybody/u)).toBeInTheDocument();
  });
});

describe("a version on its way to release", () => {
  const RELEASE = { id: "r-1", app_id: "app-1", number: 1, commit_sha: "c", digest: "d", status: "pending_review", tier: "K", data_class: "employee", reviewed: false, sampled: false, approved_scopes: [], risk: {}, diff: [], promoted_at: null, created_at: "2026-11-20T10:00:00Z", restored_from_release_id: null, works_council: null };
  const REVIEW = { status: "open", required_roles: ["data_owner", "iso"], due_at: "2026-11-27T10:00:00Z", decisions: [{ role: "data_owner", decision: "approve", created_at: "2026-11-21T10:00:00Z", reason: null }] };
  const releases = (over: Record<string, unknown>) => ({ ...ROUTES, "GET /api/v1/apps/app-1/releases": page([{ ...RELEASE, review: REVIEW, ...over }]) });

  it("tells the author which approval is missing, which is there and until when", async () => {
    renderApp("/apps/app-1?tab=releases", { routes: releases({}) });
    expect(await screen.findByText(/Still needed: Information security · Approved: Data owner · Target: .*2026/u)).toBeInTheDocument();
  });

  it("shows the reason of a refusal", async () => {
    const review = { ...REVIEW, status: "rejected", decisions: [{ role: "iso", decision: "reject", created_at: "2026-11-21T10:00:00Z", reason: "The target is not allowed." }] };
    renderApp("/apps/app-1?tab=releases", { routes: releases({ status: "rejected", review }) });
    expect(await screen.findByText("Rejected (Information security): The target is not allowed.")).toBeInTheDocument();
  });

  it("does not offer a version the works council holds, and says why it is held", async () => {
    const review = { ...REVIEW, status: "approved" };
    renderApp("/apps/app-1?tab=releases", { routes: releases({ status: "approved", review, works_council: { status: "objected", objection_deadline: null, holds: true, reasons: ["Groups of three are too small."] } }) });
    expect(await screen.findByText("Reason of the works council: Groups of three are too small.")).toBeInTheDocument();
    expect(screen.getByText("Approved, on hold")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Activate/u })).toBeNull();
  });
});

