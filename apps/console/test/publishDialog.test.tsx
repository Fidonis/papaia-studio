import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "../src/api/http";
import type { PublishPreview } from "../src/api/types";
import { manifestChanges, PublishDialog, validatePublishForm } from "../src/features/builder/PublishDialog";
import { resumedSubmit } from "../src/features/builder/submitResume";
import { axe, json, renderWithProviders } from "./utils";

const PREVIEW: PublishPreview = {
  capability_diff: [{ kind: "store_column", op: "added", subject: "requests.requester", tier: "H", before: null, after: null }],
  tier: "H",
  approvers: ["data_owner", "iso"],
  approval: {
    when: "before_use",
    reason: "required",
    days: 5,
    distinct_people: true,
    rules_version: 0,
    entries: [
      { key: "data_owner", origin: "preset", because: null, alternatives: [{ kind: "role", role: "data_owner", label: null }] },
      { key: "iso", origin: "egress", because: null, alternatives: [{ kind: "role", role: "iso", label: null }] },
    ],
  },
  sla_working_days: 5,
  data_sheet: {
    purpose: null,
    retention_days: null,
    data_classes: ["personal"],
    personal_data: true,
    reach: "team",
    audience_size: 12,
    llm_with_data: false,
    export_formats: [],
    egress_targets: [],
    sources: [],
  },
  check_report: { blocked: false, counts: { info: 0, warn: 0, block: 0 }, findings: [] },
  purpose_required: true,
  retention_required: true,
  forbidden_purpose: false,
  commit_id: "c-9",
  review_required: true,
  outcome: "review",
  works_council: "not_required",
  owners: { required: true, accountable_missing: false, deputy_missing: false, deputy: "Erika Muster", emergency_contact_missing: false, may_choose_deputy: true },
  team_change: null,
  authorization: { allowed: true, reason_code: "granted", message_key: "policy.granted", required_level: null },
  triggers: [],
};

const ROUTE = "GET /api/v1/apps/app-1/drafts/d-1/publish-preview";

function open(preview: PublishPreview = PREVIEW, extra: Record<string, unknown> = {}, props: Partial<Parameters<typeof PublishDialog>[0]> = {}) {
  return renderWithProviders(
    <PublishDialog open appId="app-1" draftId="d-1" headCommitId="c-9" onClose={() => undefined} {...props} />,
    { routes: { [ROUTE]: preview, ...extra } },
  );
}

const NO_DEPUTY: PublishPreview = {
  ...PREVIEW,
  purpose_required: false,
  retention_required: false,
  owners: { ...PREVIEW.owners, deputy_missing: true, deputy: null },
  authorization: { allowed: false, reason_code: "owners_required", message_key: "policy.owners_required", required_level: null },
};

const CANDIDATES = {
  team: "purchasing",
  team_display_name: "Purchasing",
  current: null,
  truncated: false,
  items: [{ handle: "a".repeat(22), display_name: "Dora Deputy", current: false }],
};

describe("validatePublishForm", () => {
  const msgs = { purpose: "P", retention: "R" };
  it("requires purpose and a sane retention when the preset says so", () => {
    expect(validatePublishForm(PREVIEW, "", "", msgs)).toEqual({ purpose: "P", retention: "R" });
    expect(validatePublishForm(PREVIEW, "x", "0", msgs)).toEqual({ retention: "R" });
    expect(validatePublishForm(PREVIEW, "x", "1.5", msgs)).toEqual({ retention: "R" });
    expect(validatePublishForm(PREVIEW, "x", "36501", msgs)).toEqual({ retention: "R" });
    expect(validatePublishForm(PREVIEW, "x", "365", msgs)).toEqual({});
    expect(validatePublishForm({ purpose_required: false, retention_required: false }, "", "", msgs)).toEqual({});
  });
});

const next = async (): Promise<void> => {
  await userEvent.click(screen.getByRole("button", { name: "Next" }));
};

describe("manifestChanges", () => {
  it("returns only answers that differ from the manifest", () => {
    expect(manifestChanges(PREVIEW, "Approve purchases", "365")).toEqual({ purpose: "Approve purchases", retention_days: 365 });
    expect(manifestChanges({ data_sheet: { ...PREVIEW.data_sheet, purpose: "Same", retention_days: 30 } }, "Same", "30")).toEqual({});
    expect(manifestChanges(PREVIEW, "  ", "")).toEqual({});
  });
});

describe("PublishDialog", () => {
  it("walks through checks, the capability diff with tier, approvers and SLA, and the data sheet", async () => {
    open();
    expect(await screen.findByText("Green – no blockers or warnings")).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Steps of the request" })).toBeInTheDocument();
    await next();
    expect(screen.getByText("requests.requester")).toBeInTheDocument();
    expect(screen.getByText("Table column")).toBeInTheDocument();
    expect(screen.getByText(/must be approved by: Data owner and Information security\. Target: within 5 working days\./u)).toBeInTheDocument();
    await next();
    expect(screen.getByText("Personal data", { selector: "dd" })).toBeInTheDocument();
  });

  it("asks for purpose and retention, writes them into the manifest and sends the new commit", async () => {
    const manifest = "apiVersion: papaia-studio.dev/v1\nkind: App\nmetadata:\n  name: purchase-requests\nspec:\n  visibility:\n    reach: team\n";
    const { calls } = open(PREVIEW, {
      "GET /api/v1/apps/app-1/drafts/d-1/files": { path: "papaia-studio.yaml", content: manifest, head_commit_id: "c-9" },
      "PUT /api/v1/apps/app-1/drafts/d-1/files": { sha: "c-10", parent_sha: "c-9", draft: "d-1", message: "m", via: "ui", created_at: "2026-11-14T10:00:00Z" },
      "POST /api/v1/apps/app-1/releases": { id: "r", status: "in_review", promoted_at: null, sampled: false },
    });
    await screen.findByText("Green – no blockers or warnings");
    await next();
    await next();
    await next();
    expect(screen.getByText("A purpose is required for this reach.")).toBeInTheDocument();
    expect(calls.some((c) => c.method !== "GET")).toBe(false);

    await userEvent.type(screen.getByRole("textbox", { name: /Purpose of the app/u }), "Approve purchases");
    await userEvent.type(screen.getByRole("spinbutton", { name: /Retention in days/u }), "365");
    await next();
    await userEvent.click(await screen.findByRole("button", { name: "Submit" }));
    expect(await screen.findByText("Submitted for review")).toBeInTheDocument();
    const saved = calls.find((c) => c.method === "PUT")?.body as { content: string; base_commit_id: string };
    expect(saved.base_commit_id).toBe("c-9");
    expect(calls.find((c) => c.method === "PUT")?.url).toContain("path=papaia-studio.yaml");
    expect(saved.content).toContain('purpose: "Approve purchases"');
    expect(saved.content).toContain("retention_days: 365");
    // The release pins the commit that carries the answers.
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ draft: "d-1", commit: "c-10", promote_on_approval: true });
  });

  it("stops at the checks while a check blocks and links to the finding", async () => {
    open({
      ...PREVIEW,
      purpose_required: false,
      retention_required: false,
      check_report: {
        ...PREVIEW.check_report,
        blocked: true,
        counts: { info: 0, warn: 0, block: 1 },
        findings: [{ severity: "block", code: "js.eval", file: "app.js", line: 1, message_key: "check.js.eval", detail: null }],
      },
    });
    expect(await screen.findByText("Red – blocking findings: 1")).toBeInTheDocument();
    expect(screen.getByText("app.js:1")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  });

  it("leads on to the data sheet while only its answers are missing, as the server reports them", async () => {
    const missing = (code: string) => ({ code, severity: "block" as const, message_key: `check.${code}`, detail: null, file: null, line: null });
    const report = { blocked: true, counts: { info: 0, warn: 0, block: 2 }, findings: [missing("manifest.purpose_missing"), missing("manifest.retention_missing")] };
    const { unmount } = open({ ...PREVIEW, check_report: report }, {}, { simple: true });
    await userEvent.click(await screen.findByRole("button", { name: "Next" })); // the audience
    expect(await screen.findByText(/Say what the app is for/u)).toBeInTheDocument();
    expect(screen.getByText(/Set how long entries are kept/u)).toBeInTheDocument();
    expect(screen.queryByText(/blocks publication/iu)).toBeNull();
    await next();
    await next();
    expect(screen.getByRole("textbox", { name: /Purpose/u })).toBeInTheDocument();
    unmount();
    // Anything else that blocks still ends the way here.
    open({ ...PREVIEW, check_report: { ...report, findings: [...report.findings, missing("js.network_api")] } }, {}, { simple: true });
    await userEvent.click(await screen.findByRole("button", { name: "Next" }));
    expect(await screen.findByRole("button", { name: "Next" })).toBeDisabled();
  });

  it("cannot be sent when the purpose is forbidden", async () => {
    open({ ...PREVIEW, purpose_required: false, retention_required: false, forbidden_purpose: true });
    await screen.findByText("Green – no blockers or warnings");
    await next();
    await next();
    expect(screen.getByText("This purpose is not allowed")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  });

  it("goes on at the last step after the fresh sign-in the platform asked for", async () => {
    window.localStorage.removeItem("papaia-studio.submit.resume");
    const SENT = { ...PREVIEW, capability_diff: [], approvers: [], approval: { when: "none", reason: "unchanged", entries: [], days: 0, distinct_people: true, rules_version: 0 }, tier: "G", purpose_required: false, retention_required: false, review_required: false, outcome: "auto_promote" } as PublishPreview;
    const first = open(SENT, { "POST /api/v1/apps/app-1/releases": json({ code: "step_up_required", step_up_url: "/gw/v1/auth/login?step_up=1" }, 401) });
    await screen.findByText("Green – no blockers or warnings");
    await next();
    await next();
    await next();
    await userEvent.click(screen.getByRole("button", { name: "Submit" }));
    await waitFor(() => {
      expect(window.localStorage.getItem("papaia-studio.submit.resume")).toContain('"step":"send"');
    });
    first.unmount();
    // Back from the sign-in: the same draft opens at the step it left.
    open(SENT, { "POST /api/v1/apps/app-1/releases": { id: "r", status: "approved", promoted_at: "2026-11-14T10:00:00Z", sampled: false } });
    expect(await screen.findByRole("button", { name: "Submit" })).toBeInTheDocument();
    expect(window.localStorage.getItem("papaia-studio.submit.resume")).toBeNull();
    expect(resumedSubmit("d-1")).toBeUndefined();
  });

  it("keeps its place when choosing the deputy asks for a fresh sign-in (GF-9)", async () => {
    window.localStorage.removeItem("papaia-studio.submit.resume");
    const first = open(NO_DEPUTY, {
      "GET /api/v1/apps/app-1/deputy-candidates": CANDIDATES,
      "PUT /api/v1/apps/app-1/deputy": json({ code: "step_up_required", step_up_url: "/gw/v1/auth/login?step_up=1" }, 401),
    });
    await screen.findByText("Still needed before you send");
    await next();
    await next();
    await next();
    const section = await screen.findByRole("region", { name: "Deputy" });
    await userEvent.click(await within(section).findByRole("radio", { name: "Dora Deputy" }));
    await userEvent.click(within(section).getByRole("button", { name: "Make deputy" }));
    // The refusal offers the sign-in, and the place is kept for the way back.
    expect(await within(section).findByRole("link", { name: /Sign in again/u })).toBeInTheDocument();
    await waitFor(() => {
      expect(window.localStorage.getItem("papaia-studio.submit.resume")).toContain('"step":"send"');
    });
    first.unmount();
    open(NO_DEPUTY, { "GET /api/v1/apps/app-1/deputy-candidates": CANDIDATES });
    expect(await screen.findByRole("region", { name: "Deputy" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Submit" })).toBeInTheDocument();
  });

  it("reports auto-promotion with sampling", async () => {
    open(
      { ...PREVIEW, capability_diff: [], approvers: [], approval: { when: "none", reason: "unchanged", entries: [], days: 0, distinct_people: true, rules_version: 0 }, tier: "G", purpose_required: false, retention_required: false, review_required: false, outcome: "auto_promote" },
      { "POST /api/v1/apps/app-1/releases": { id: "r", status: "approved", promoted_at: "2026-11-14T10:00:00Z", sampled: true } },
    );
    await screen.findByText("Green – no blockers or warnings");
    await next();
    expect(screen.getByText("No changes to permissions.")).toBeInTheDocument();
    await next();
    await next();
    expect(screen.getByText(/Nobody has to approve it/u)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Submit" }));
    expect(await screen.findByText("Released, sample review follows")).toBeInTheDocument();
  });

  it("says up front that a deputy is missing and lets the author choose one right before sending", async () => {
    let chosen = false;
    const { calls, container } = open(NO_DEPUTY, {
      [ROUTE]: () => json(chosen ? { ...NO_DEPUTY, owners: { ...NO_DEPUTY.owners, deputy_missing: false, deputy: "Dora Deputy" }, authorization: PREVIEW.authorization } : NO_DEPUTY),
      "GET /api/v1/apps/app-1/deputy-candidates": CANDIDATES,
      "PUT /api/v1/apps/app-1/deputy": () => {
        chosen = true;
        return json({ deputy: "Dora Deputy" });
      },
      "POST /api/v1/apps/app-1/releases": { id: "r", status: "in_review", promoted_at: null, sampled: false },
    });
    expect(await screen.findByText("Still needed before you send")).toBeInTheDocument();
    expect(screen.getByText(/Choose a deputy – you can do this right here/u)).toBeInTheDocument();
    await next();
    await next();
    await next();
    // Plain reason, no qualification link: a deputy is not a qualification problem.
    expect(screen.getByText("A shared app needs a deputy. Choose a person from your team below.")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /qualification/iu })).toBeNull();
    expect(screen.getByRole("button", { name: "Submit" })).toBeDisabled();
    const section = await screen.findByRole("region", { name: "Deputy" });
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(await within(section).findByRole("radio", { name: "Dora Deputy" }));
    await userEvent.click(within(section).getByRole("button", { name: "Make deputy" }));
    expect(await screen.findByText(/Current deputy: Dora Deputy/u)).toBeInTheDocument();
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ handle: "a".repeat(22) });
    const send = await screen.findByRole("button", { name: "Submit" });
    expect(send).toBeEnabled();
    await userEvent.click(send);
    expect(await screen.findByText("Submitted for review")).toBeInTheDocument();
  });

  it.each([
    ["team_membership_required", null, "You can only share with a team you belong to. Choose your team in the settings.", "Go to settings"],
    ["qualification_required", "Q3", "This needs qualification level Q3. The qualification page shows how to reach it.", "Go to qualification"],
    ["emergency_contact_required", null, "Apps that matter a lot to operations need an emergency contact. Add one in the app management or lower the importance in the settings.", "Go to app management"],
  ])("names the next step for %s", async (code, level, text, action) => {
    const onOpenSettings = vi.fn();
    open(
      { ...PREVIEW, purpose_required: false, retention_required: false, authorization: { allowed: false, reason_code: code, message_key: `policy.${code}`, required_level: level } },
      {},
      { onOpenSettings },
    );
    await screen.findByText("Green – no blockers or warnings");
    await next();
    await next();
    await next();
    expect(screen.getByText(text)).toBeInTheDocument();
    const target = screen.getByRole(action === "Go to settings" ? "button" : "link", { name: action });
    if (action === "Go to settings") {
      await userEvent.click(target);
      expect(onOpenSettings).toHaveBeenCalledOnce();
    }
  });

  it("shows plain sentences for block apps and keeps the technical lines behind details", async () => {
    open(
      {
        ...PREVIEW,
        capability_diff: [
          { kind: "permission", op: "added", subject: "store:defects", tier: "H", before: null, after: null },
          { kind: "store_table", op: "added", subject: "defects", tier: "H", before: null, after: null },
          { kind: "permission", op: "added", subject: "media:photo", tier: "G", before: null, after: null },
          { kind: "visibility", op: "changed", subject: "team", tier: "H", before: "sales", after: "purchasing" },
        ],
        team_change: { before: "sales", after: "purchasing" },
        check_report: {
          blocked: false,
          counts: { info: 2, warn: 2, block: 0 },
          findings: [
            { severity: "info", code: "diff", file: null, line: null, message_key: "check.diff.changed", detail: null },
            { severity: "info", code: "diff", file: null, line: null, message_key: "check.diff.changed", detail: null },
            { severity: "warn", code: "a11y", file: "a.js", line: 1, message_key: "check.js.eval", detail: null },
            { severity: "warn", code: "a11y", file: "a.js", line: 2, message_key: "check.js.eval", detail: null },
          ],
        },
      },
      {},
      { simple: true, labels: { tables: { defects: "Defect reports" } } },
    );
    // Block apps start with the audience; keeping it unchanged writes nothing.
    expect(await screen.findByRole("group", { name: "Who may use the app?" })).toBeInTheDocument();
    await next();
    expect(await screen.findByText("Please note:")).toBeInTheDocument();
    expect(screen.getByText("(2 times)")).toBeInTheDocument();
    expect(screen.getAllByText("Technical details")[0]?.closest("details")).not.toHaveAttribute("open");
    await next();
    expect(screen.getByText("The app stores entries in the table “Defect reports”.")).toBeInTheDocument();
    expect(screen.queryByText("New table “Defect reports”.")).toBeNull();
    expect(screen.getByText("The app may take photos.")).toBeInTheDocument();
    expect(screen.getByText("The app will belong to the team purchasing.")).toBeInTheDocument();
  });

  it("has no axe violations", async () => {
    const { container } = open();
    await screen.findByText("Green – no blockers or warnings");
    expect(await axe(container)).toHaveNoViolations();
    await next();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("asks who should use the app first and writes the choice through the workspace's save", async () => {
    const OPTIONS = { author: { level: "Q2", state: "valid", attribute_names: [] }, teams: [], views: [], connectors: [], llm_models: [], export_formats: [], egress_targets: [] };
    const edits: string[] = [];
    const writeManifest = vi.fn((_label: string, edit: (text: string) => string | undefined) => {
      const out = edit("apiVersion: papaia-studio/v1\nkind: App\nmetadata:\n  slug: loans\n  team: purchasing\nspec:\n  visibility:\n    reach: private\n");
      if (out !== undefined) edits.push(out);
      return Promise.resolve("c-10");
    });
    const { calls } = open(PREVIEW, { "GET /api/v1/builder/manifest-options": OPTIONS }, { simple: true, reach: "private", writeManifest, teamLabel: "Purchasing" });
    const group = await screen.findByRole("group", { name: "Who may use the app?" });
    expect(screen.getByRole("dialog", { name: "Submit the app" })).toBeInTheDocument();
    expect(within(group).getByRole("radio", { name: "Only me" })).toBeChecked();
    // A reach above the author's level is shown with the reason, not hidden.
    const org = within(group).getByRole("radio", { name: "Everyone in the company" });
    await vi.waitFor(() => {
      expect(org).toBeDisabled();
    });
    // The level by its name, what levels are, and where to get one (GF-4).
    expect(org).toHaveAccessibleDescription(/This needs the level “Q3 – /u);
    expect(within(group).getByText(/Your level shows which apps you may build/u)).toBeInTheDocument();
    expect(within(group).getByRole("link", { name: "Open my qualification" })).toHaveAttribute("href", "/qualification");
    await userEvent.click(within(group).getByRole("radio", { name: "My team (Purchasing)" }));
    await next();
    expect(writeManifest).toHaveBeenCalledTimes(1);
    expect(writeManifest.mock.calls[0]?.[0]).toBe("Audience: Team");
    expect(edits[0]).toContain("reach: team");
    expect(edits[0]).toMatch(/groups:\s*\[purchasing\]/u);
    expect(await screen.findByText("Automatic checks")).toBeInTheDocument();
    // The dialog never commits the manifest itself when the workspace saves it.
    expect(calls.some((c) => c.method === "PUT")).toBe(false);
  });

  it("tells on the first step whether only-me still needs an approval (CT-7)", async () => {
    const OPTIONS = { author: { level: "Q3", state: "valid", attribute_names: [] }, teams: [], views: [], connectors: [], llm_models: [], export_formats: [], egress_targets: [] };
    const privatePreview: PublishPreview = { ...PREVIEW, data_sheet: { ...PREVIEW.data_sheet, reach: "private" } };
    const shown = open(privatePreview, { "GET /api/v1/builder/manifest-options": OPTIONS }, { simple: true, reach: "private", writeManifest: vi.fn(), teamLabel: "Purchasing" });
    const group = await screen.findByRole("group", { name: "Who may use the app?" });
    const only = within(group).getByRole("radio", { name: "Only me" });
    expect(only).toHaveAccessibleDescription(/^Nobody else sees the app\. .*5 working days/u);
    expect(only).not.toHaveAccessibleDescription(/No review needed/u);
    shown.unmount();

    open({ ...privatePreview, review_required: false, approval: null, outcome: "auto_promote" }, { "GET /api/v1/builder/manifest-options": OPTIONS }, { simple: true, reach: "private", writeManifest: vi.fn(), teamLabel: "Purchasing" });
    const again = await screen.findByRole("group", { name: "Who may use the app?" });
    expect(within(again).getByRole("radio", { name: "Only me" })).toHaveAccessibleDescription("Nobody else sees the app. No review needed.");
  });

  it("says on the first step that the qualification is missing (SK-3)", async () => {
    const OPTIONS = { author: { level: "Q2", state: "valid", attribute_names: [] }, teams: [], views: [], connectors: [], llm_models: [], export_formats: [], egress_targets: [] };
    const refused: PublishPreview = { ...PREVIEW, authorization: { allowed: false, reason_code: "qualification_required", message_key: "policy.qualification_required", required_level: "Q3" } };
    const { container } = open(refused, { "GET /api/v1/builder/manifest-options": OPTIONS }, { simple: true, reach: "private", writeManifest: vi.fn(), teamLabel: "Purchasing" });
    await screen.findByRole("group", { name: "Who may use the app?" });
    expect(await screen.findByText(/Q3/u, { selector: "p" })).toBeInTheDocument();
    for (const link of screen.getAllByRole("link", { name: /qualification/iu })) expect(link).toHaveAttribute("href", "/qualification");
    expect(await axe(container)).toHaveNoViolations();
  });

  it("moves focus to the new step's heading after Next and Back (CT-18)", async () => {
    open();
    await screen.findByText("Green – no blockers or warnings");
    await next();
    expect(await screen.findByRole("heading", { name: "What changes in the permissions" })).toHaveFocus();
    await userEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(await screen.findByRole("heading", { name: "Automatic checks" })).toHaveFocus();
  });

  it("says why the audience could not be saved when the platform names a reason", async () => {
    const OPTIONS = { author: { level: "Q3", state: "valid", attribute_names: [] }, teams: [], views: [], connectors: [], llm_models: [], export_formats: [], egress_targets: [] };
    const refused = new ApiError(403, { status: 403, code: "attribute_required", message_key: "policy.attribute_required" });
    const writeManifest = vi.fn(() => Promise.reject(refused));
    open(PREVIEW, { "GET /api/v1/builder/manifest-options": OPTIONS }, { simple: true, reach: "private", writeManifest, teamLabel: "Purchasing" });
    const group = await screen.findByRole("group", { name: "Who may use the app?" });
    await userEvent.click(within(group).getByRole("radio", { name: "My team (Purchasing)" }));
    await next();
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/could not be saved/u);
    expect(alert).toHaveTextContent(/needs an additional authorisation/u);
  });

  describe("rights to the entries (ADR-0093)", () => {
    const OPTIONS = { author: { level: "Q3", state: "valid", attribute_names: [] }, teams: [], views: [], connectors: [], llm_models: [], export_formats: [], egress_targets: [] };
    const manifestOf = (reach: string, grants = ""): string => `metadata:
  slug: loans
  team: purchasing
spec:
  visibility: {reach: ${reach}}
  permissions:
    - {kind: store, tables: [requests, checks]}
  store:
    tables:
      - {name: requests, class: internal, columns: [{name: item, type: text}]${grants}}
      - {name: checks, class: personal, columns: [{name: person, type: text, personal: true}]}
`;
    const SCREENS = JSON.stringify({ screens: [{ blocks: [{ type: "form", table: "requests" }, { type: "checklist", table: "checks" }] }] });
    const file = (content: string) => ({ path: "x", content, encoding: "utf-8", head_commit_id: "c-9" });

    function share(manifest: string, reach: "private" | "team", preview: PublishPreview = PREVIEW) {
      const saved: string[] = [];
      const writeManifest = vi.fn((_label: string, edit: (text: string) => string | undefined) => {
        const out = edit(manifest);
        if (out !== undefined) saved.push(out);
        return Promise.resolve("c-10");
      });
      open(
        preview,
        {
          "GET /api/v1/builder/manifest-options": OPTIONS,
          "GET /api/v1/apps/app-1/drafts/d-1/files?path=papaia-studio.yaml": file(manifest),
          "GET /api/v1/apps/app-1/drafts/d-1/files?path=app.screens.json": file(SCREENS),
        },
        { simple: true, reach, writeManifest, teamLabel: "Purchasing", labels: { tables: { requests: "Loan requests", checks: "Checks" } } },
      );
      return { saved, writeManifest };
    }

    it("suggests own entries for a form, asks for a checklist, and saves once with the audience", async () => {
      const { saved, writeManifest } = share(manifestOf("private"), "private");
      await screen.findByRole("group", { name: "Who may use the app?" });
      // Only me: nobody else needs a right.
      expect(screen.queryByRole("group", { name: /Entries in/u })).toBeNull();
      await userEvent.click(screen.getByRole("radio", { name: "My team (Purchasing)" }));
      const requests = screen.getByRole("group", { name: "Entries in “Loan requests”" });
      expect(within(requests).getByRole("radio", { name: "Everyone adds entries and sees only their own (suggested)" })).toBeChecked();
      const checks = screen.getByRole("group", { name: "Entries in “Checks”" });
      for (const radio of within(checks).getAllByRole("radio")) expect(radio).not.toBeChecked();

      await next();
      expect(writeManifest).not.toHaveBeenCalled();
      expect(within(checks).getByText("Choose who may see and edit these entries.")).toBeInTheDocument();
      await userEvent.click(within(checks).getByRole("radio", { name: "Everyone sees and edits all entries" }));
      await next();
      // Personal data for everyone needs a separate yes.
      expect(writeManifest).not.toHaveBeenCalled();
      await userEvent.click(within(checks).getByRole("checkbox", { name: "Yes, everyone may see the personal data in these entries" }));
      await next();
      expect(await screen.findByText("Automatic checks")).toBeInTheDocument();
      expect(writeManifest).toHaveBeenCalledTimes(1);
      const text = saved[0] ?? "";
      expect(text).toContain("reach: team");
      expect(text.match(/kind: owner/gu)).toHaveLength(2);
      expect(text.match(/kind: group, id: purchasing, label: Purchasing/gu)).toHaveLength(2);
      expect(text.match(/rows: own/gu)).toHaveLength(1);
    });

    it("uses the audience for the whole company", async () => {
      const { saved } = share(manifestOf("private"), "private");
      await screen.findByRole("group", { name: "Who may use the app?" });
      await userEvent.click(screen.getByRole("radio", { name: "Everyone in the company" }));
      await userEvent.click(within(screen.getByRole("group", { name: "Entries in “Checks”" })).getByRole("radio", { name: "Only me" }));
      await next();
      expect(await screen.findByText("Automatic checks")).toBeInTheDocument();
      expect(saved[0]?.match(/kind: audience/gu)).toHaveLength(1);
      expect(saved[0]).not.toContain("kind: group");
    });

    it("keeps rights written by hand", async () => {
      const grants = ", grants: [{who: {kind: owner}, read: true}, {who: {kind: group, id: finance, label: Finance}, insert: true}]";
      const { saved } = share(manifestOf("team", grants), "team");
      const requests = await screen.findByRole("group", { name: "Entries in “Loan requests”" });
      expect(within(requests).getByRole("radio", { name: "Keep the rights already set" })).toBeChecked();
      expect(within(requests).getByText("Group Finance: add (all entries)")).toBeInTheDocument();
      await userEvent.click(within(screen.getByRole("group", { name: "Entries in “Checks”" })).getByRole("radio", { name: "Everyone adds entries and sees only their own" }));
      await next();
      expect(await screen.findByText("Automatic checks")).toBeInTheDocument();
      expect(saved[0]).toContain("id: finance");
      expect(saved[0]).toContain("reach: team");
    });

    it("leads from the warning about an unreachable table to the choice", async () => {
      const finding = { severity: "warn", code: "store.unreachable", file: "papaia-studio.yaml", line: null, message_key: "check.store.unreachable", detail: "requests" } as const;
      const warned = { ...PREVIEW, check_report: { blocked: false, counts: { info: 0, warn: 1, block: 0 }, findings: [finding] } } as unknown as PublishPreview;
      share(manifestOf("private"), "private", warned);
      await screen.findByRole("group", { name: "Who may use the app?" });
      await next();
      await userEvent.click(await screen.findByRole("button", { name: "Choose rights" }));
      expect(screen.getByRole("group", { name: "Who may use the app?" })).toBeInTheDocument();
    });
  });

  it("names the audience after submitting and offers the way to the app", async () => {
    const writeText = vi.fn(() => Promise.resolve());
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    const LIVE: PublishPreview = { ...PREVIEW, purpose_required: false, retention_required: false, review_required: false, outcome: "auto_promote" };
    open(
      LIVE,
      { "POST /api/v1/apps/app-1/releases": json({ id: "r", status: "approved", promoted_at: "2026-11-14T10:00:00Z", sampled: false }, 201) },
      { simple: true, reach: "team", appSlug: "loans", writeManifest: () => Promise.resolve("c-9") },
    );
    await screen.findByRole("group", { name: "Who may use the app?" });
    await next();
    await next();
    await next();
    await next();
    await userEvent.click(screen.getByRole("button", { name: "Submit" }));
    expect(await screen.findByText("Submitted and live")).toBeInTheDocument();
    expect(screen.getByText("The app can now be used by: your team.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open app" })).toHaveAttribute("href", "/a/loans");
    await userEvent.click(screen.getByRole("button", { name: "Copy link" }));
    expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/a/loans`);
    expect(await screen.findByText("Link copied.")).toBeInTheDocument();
  });
});

describe("an app with a sharing list of its own", () => {
  const SHARED = { "GET /api/v1/apps/app-1/shares": { owner_active: true, shares: [], list_decides: true, from_release: [] }, "GET /api/v1/builder/manifest-options": { author: { level: "Q2" } } };

  it("does not promise the audience access that the list refuses", async () => {
    open({ ...PREVIEW, purpose_required: false, retention_required: false, review_required: false, outcome: "auto_promote", approvers: [] }, { ...SHARED, "POST /api/v1/apps/app-1/releases": { id: "r", status: "approved", promoted_at: "2026-11-14T10:00:00Z", sampled: false } }, { simple: true, reach: "team", appSlug: "app" });
    expect(await screen.findByText(/Since then that list decides who may open the app/u)).toBeInTheDocument();
    for (let i = 0; i < 4; i += 1) await next();
    await userEvent.click(await screen.findByRole("button", { name: "Submit" }));
    expect(await screen.findByText(/still decided by the list under “Share”/u)).toBeInTheDocument();
    expect(screen.queryByText(/The app can now be used by/u)).toBeNull();
    expect(screen.getByRole("link", { name: "Go to “Share”" })).toHaveAttribute("href", "/apps/app-1?tab=sharing");
  });

  it("names the approvers before sending", async () => {
    open({ ...PREVIEW, purpose_required: false, retention_required: false });
    await screen.findByText("Green – no blockers or warnings");
    for (let i = 0; i < 3; i += 1) await next();
    expect(screen.getByText(/Data owner and Information security/u)).toBeInTheDocument();
  });
});

