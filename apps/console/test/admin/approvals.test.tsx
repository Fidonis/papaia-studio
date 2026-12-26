/**
 * "Approvals" (ADR-0109): who has to agree before others use an app. Read by
 * people who never saw Studio, so the words are part of what is tested.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { ApprovalRuleOptions, ApprovalRules, RuleEntry, RuleRow } from "../../src/api/types";
import { balanced, changes, documentOf, isComplete, readDocument, sameDocument, simple, stateOf, withMode } from "../../src/features/admin/approvals/model";
import { PLATFORM_ROLES } from "../../src/features/admin/permissions";
import { createTranslator } from "../../src/i18n";
import { axe, present, renderApp, sessionWith } from "../utils";

const ADMIN = sessionWith([PLATFORM_ROLES.platformAdmin], 1);
const role = (id: string, origin: RuleEntry["origin"] = "preset"): RuleEntry => ({ key: id, origin, because: null, reachable: true, only_one: false, alternatives: [{ kind: "role", id, label: null, problem: null }] });
const row = (tier: RuleRow["tier"], choices: RuleRow["choices"], mode: RuleRow["mode"], entries: RuleEntry[] = []): RuleRow => ({ tier, choices, configured: false, mode, days: mode === "live_first" ? 14 : null, on_overdue: mode === "live_first" ? "revert_private" : null, entries });
const T = row("T", ["none", "live_first", "before_use"], "before_use", [role("team_reviewer")]);
const H = row("H", ["live_first", "before_use"], "before_use", [role("data_owner")]);
const RULES: ApprovalRules = {
  version: 0,
  updated_at: null,
  updated_by_name: null,
  document: null,
  four_eyes: "off",
  preset_name: "midsize",
  rows: [row("G", ["none"], "none"), T, H, row("K", ["before_use"], "before_use", [role("data_owner"), role("dpo")])],
  profile_rows: [T, H],
  additional: [],
  pending_change: null,
  pending_document: null,
  live_below: [],
};
const OPTIONS: ApprovalRuleOptions = {
  roles: ["data_owner", "dpo", "iso", "peer", "team_reviewer"],
  directory: "ok",
  groups: [{ id: "g-1", label: { de: "Qualität", en: "Quality" } }],
  connections: [{ id: "erp", label: { de: "erp", en: "erp" } }],
  data_sources: [],
  targets: [],
  teams: [],
};
const PIA = { sub: "u-pia", display_name: "Pia Person", department: "Sales", account_type: "personal", active: true, roles: [], groups: [], last_seen_at: null };
const ROBOT = { ...PIA, sub: "u-bot", display_name: "Pia Robot", account_type: "service" };
const PUT = "PUT /api/v1/config/approval-rules/default";
const applied = { collection: "approval-rules", name: "default", status: "applied", changed: true, diff: "", change_id: null };

function open(rules: Partial<ApprovalRules> = {}, extra: Record<string, unknown> = {}, session = ADMIN) {
  return renderApp("/admin/approvals", {
    routes: {
      "GET /api/v1/approval-rules": { ...RULES, ...rules },
      "GET /api/v1/approval-rules/options": OPTIONS,
      "GET /api/v1/admin/users": { items: [PIA, ROBOT], next_page_token: null },
      ...extra,
    },
    session,
  });
}

const team = async (): Promise<HTMLElement> => screen.findByRole("region", { name: "For a team" });
const sensitive = async (): Promise<HTMLElement> => screen.findByRole("region", { name: /^Personal or confidential data/u });

describe("the form behind the page", () => {
  it("stores nothing for a row that follows the profile", () => {
    expect(documentOf(stateOf(RULES))).toEqual({ tiers: {}, additional: [] });
    expect(sameDocument(documentOf(stateOf(RULES)), readDocument(null))).toBe(true);
  });

  it("fills the rows from the two templates and never invents a name", () => {
    const easy = simple(stateOf(RULES));
    expect(documentOf(easy).tiers.T).toEqual({ mode: "none", entries: [] });
    expect(easy.H.entries).toEqual([[]]);
    expect(isComplete(easy)).toBe(false);
    expect(balanced(stateOf(RULES)).T).toMatchObject({ mode: "before_use", entries: [[]], configured: true });
  });

  it("says in sentences what changes", () => {
    const tr = createTranslator("de");
    const now = withMode(stateOf(RULES).T, "none");
    const list = changes(tr, readDocument(null), documentOf({ ...stateOf(RULES), T: now }), { T: "Es gilt das Profil.", H: "Es gilt das Profil." });
    expect(list.map((c) => [c.title, c.before, c.after])).toEqual([["Für ein Team", "Es gilt das Profil.", "Sofort nutzbar, niemand muss zustimmen."]]);
  });
});

describe("approvals page", () => {
  it("explains what applies now without jargon and passes axe", async () => {
    const { container } = open();
    expect(await screen.findByText("Here you decide who has to agree before other people use an app.")).toBeInTheDocument();
    expect(await screen.findByText("The profile “Mid-sized” applies at the moment")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Only for me, or harmless" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Specially protected" })).toBeInTheDocument();
    expect(screen.getByText("Fixed: a mistake here would harm people. This rule cannot be relaxed.")).toBeInTheDocument();
    expect(screen.getByText(/The operator sets this in the platform, not here/u)).toBeInTheDocument();
    // Neither the letters of the tiers nor an unexplained term.
    const text = container.textContent;
    expect(text).not.toMatch(/\btier\b|data class|\bT\b|\bK\b/iu);
    expect(screen.getByRole("button", { name: "Look at the change and save" })).toBeDisabled();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("saves the simple template with a person found by name, after a plain summary", async () => {
    const { calls, container } = open({}, { [PUT]: applied });
    await userEvent.click(await screen.findByRole("button", { name: "Simple" }));
    expect(screen.getByText(/Template “Simple” filled in/u)).toBeInTheDocument();
    expect(calls.some((c) => c.method === "PUT")).toBe(false);
    // Nobody is named yet: the page says so at the field and goes there.
    await userEvent.click(screen.getByRole("button", { name: "Look at the change and save" }));
    const field = within(await sensitive()).getByRole("combobox", { name: "Search for a person, group or role" });
    await waitFor(() => { expect(field).toHaveFocus(); });
    expect(field).toHaveAccessibleDescription(/Add at least one person, group or role/u);
    await userEvent.type(field, "Pia");
    await userEvent.click(await screen.findByRole("option", { name: /Pia Person/u }));
    expect(screen.queryByRole("option", { name: /Robot/u })).not.toBeInTheDocument();
    await userEvent.type(field, "Qual");
    await userEvent.keyboard("{Enter}");
    expect(within(await sensitive()).getByRole("button", { name: "Remove Quality" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Look at the change and save" }));
    const dialog = await screen.findByRole("dialog", { name: "This is what changes" });
    expect(dialog).toHaveTextContent("Usable at once, nobody has to agree.");
    expect(dialog).toHaveTextContent("Usable only after somebody agreed: Pia Person or Quality.");
    expect(dialog).toHaveTextContent("Changes apply from the next version of an app.");
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => { expect(calls.some((c) => c.method === "PUT")).toBe(true); });
    const name = (n: string) => ({ de: n, en: n });
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({
      spec: {
        tiers: {
          T: { mode: "none", entries: [] },
          H: {
            mode: "before_use",
            entries: [{ alternatives: [{ kind: "person", id: "u-pia", label: name("Pia Person") }, { kind: "group", id: "g-1", label: { de: "Qualität", en: "Quality" } }] }],
          },
        },
        additional: [],
      },
    });
  });

  it("asks for a period only where apps are used at once, and for whole days", async () => {
    open();
    const card = within(await team());
    expect(card.queryByLabelText(/Working days to check/u)).not.toBeInTheDocument();
    await userEvent.click(card.getByRole("radio", { name: "Usable at once, checked afterwards" }));
    const days = card.getByLabelText(/Working days to check/u);
    await userEvent.clear(days);
    await userEvent.type(days, "200");
    await userEvent.click(screen.getByRole("button", { name: "Look at the change and save" }));
    expect(card.getByText("Enter a whole number from 1 to 90.")).toBeInTheDocument();
    await userEvent.click(card.getByRole("button", { name: "Follow the profile “Mid-sized” again" }));
    expect(card.getByRole("radio", { name: "Yes, before it is used" })).toBeChecked();
    expect(screen.getByRole("button", { name: "Look at the change and save" })).toBeDisabled();
  });

  it("offers no way around an approval for sensitive apps", async () => {
    open();
    const names = within(await sensitive()).getAllByRole("radio").map((r) => r.getAttribute("value"));
    expect(names).toEqual(["live_first", "before_use"]);
  });

  it("adds a second approval and an additional one", async () => {
    const { calls } = open({}, { [PUT]: applied });
    const card = within(await team());
    await userEvent.click(card.getByRole("button", { name: "Add a second approval" }));
    expect(card.queryByRole("button", { name: "Add a second approval" })).not.toBeInTheDocument();
    await userEvent.click(present(card.getAllByRole("combobox")[1]));
    await userEvent.click(await screen.findByRole("option", { name: /Quality/u }));
    await userEvent.click(screen.getByRole("button", { name: "Add an additional approval" }));
    const extra = within(screen.getByRole("region", { name: "Additional approvals" }));
    await userEvent.selectOptions(extra.getByLabelText(/Which integration/u), "erp");
    await userEvent.click(extra.getByRole("combobox", { name: "Search for a person, group or role" }));
    await userEvent.click(await extra.findByRole("option", { name: /Information security/u }));
    await userEvent.click(screen.getByRole("button", { name: "Look at the change and save" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("Supervisor or champion and Quality. Both approvals are needed.");
    expect(dialog).toHaveTextContent("App uses the integration “erp”: also has to agree: Information security.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => { expect(calls.some((c) => c.method === "PUT")).toBe(true); });
    const spec = (calls.find((c) => c.method === "PUT")?.body as { spec: { additional: unknown[] } }).spec;
    expect(spec.additional).toEqual([{ when: { kind: "connection", id: "erp" }, entry: { alternatives: [{ kind: "role", id: "iso" }] } }]);
  });

  it("warns about people and groups that cannot decide, and lists apps below the rule", async () => {
    const lost: RuleEntry = {
      key: "entry-1",
      origin: "rule",
      because: null,
      reachable: false,
      only_one: false,
      alternatives: [
        { kind: "group", id: "g-1", label: { de: "Qualität", en: "Quality" }, problem: "group_empty" },
        { kind: "person", id: "erased:ab", label: null, problem: "person_erased" },
      ],
    };
    const alone: RuleEntry = { ...lost, key: "entry-2", reachable: true, only_one: true, alternatives: [{ kind: "person", id: "u-pia", label: { de: "Pia", en: "Pia" }, problem: null }] };
    const { container } = open({
      version: 3,
      four_eyes: "on",
      rows: RULES.rows.map((r) => (r.tier === "T" ? { ...r, configured: true, entries: [lost] } : r.tier === "H" ? { ...r, configured: true, entries: [alone] } : r)),
      document: { tiers: {} },
      live_below: [{ app_id: "0d9c", app_name: "Packing list", app_slug: "packing-list", release_number: 4, tier: "T", needs: "before_use" }],
    });
    const warning = present((await screen.findByText("This needs your attention")).closest<HTMLElement>(".alert"));
    expect(warning).toHaveTextContent("For a team: Nobody can agree at the moment.");
    expect(warning).toHaveTextContent("Quality – Nobody of this group has signed in yet");
    expect(warning).toHaveTextContent("Person whose data were erased – Data erased at the person's request");
    expect(warning).toHaveTextContent(/Only a single person can agree/u);
    expect(screen.getByText("Packing list")).toBeInTheDocument();
    expect(screen.getByText(/today somebody would have to agree first/u)).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("shows a waiting change in words; the person who proposed it cannot confirm it", async () => {
    const pending = { id: "c-1", collection: "approval-rules", name: "default", diff: "", status: "pending", proposed_at: "2026-12-01T10:00:00Z", decided_at: null, is_own: false, waiting_for: [] };
    const waiting = { four_eyes: "on" as const, pending_change: pending, pending_document: { tiers: { T: { mode: "none", entries: [] } } } };
    const { calls, unmount } = open(waiting, { "POST /api/v1/config-changes/c-1:approve": { ...pending, status: "approved" } });
    expect(await screen.findByText("Usable at once, nobody has to agree.", { exact: false })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Confirm the change" }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Confirm the change" }));
    await waitFor(() => { expect(calls.some((c) => c.method === "POST" && c.url.includes(":approve"))).toBe(true); });
    unmount();
    open({ ...waiting, pending_change: { ...pending, is_own: true } });
    expect(await screen.findByText(/You proposed this change/u)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Confirm the change" })).not.toBeInTheDocument();
  });

  it("lets compliance roles read and nobody else in", async () => {
    const { calls, unmount } = open({}, {}, sessionWith([PLATFORM_ROLES.auditor], 1));
    expect(await screen.findByText("Usable only after somebody agreed: Data owner.")).toBeInTheDocument();
    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
    expect(calls.some((c) => c.url.includes("/options"))).toBe(false);
    unmount();
    open({}, {}, sessionWith([PLATFORM_ROLES.dataOwner], 4));
    await waitFor(() => { expect(document.querySelector("[data-pk-state]")).not.toBeNull(); });
    expect(screen.queryByText("Who agrees?")).not.toBeInTheDocument();
  });
});
