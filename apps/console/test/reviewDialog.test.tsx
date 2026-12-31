import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { ReviewDetail } from "../src/api/types";
import { ReviewDecisionDialog } from "../src/features/reviews/ReviewDecisionDialog";
import { myOpenRoles, openRoles, ReviewDetailView, riskView } from "../src/features/reviews/ReviewDetailPage";
import { axe, json, renderWithProviders } from "./utils";

const REVIEW: ReviewDetail = {
  review: {
    id: "rv-1",
    app_id: "app-123",
    app_name: "Purchase requests",
    app_slug: "purchase-requests",
    release_id: "rel-8",
    tier: "H",
    kind: "pre",
    status: "open",
    required_roles: ["team_reviewer", "data_owner"],
    entries: [
      { key: "team_reviewer", origin: "preset", because: null, alternatives: [{ kind: "role", role: "team_reviewer", label: null }] },
      { key: "data_owner", origin: "preset", because: null, alternatives: [{ kind: "role", role: "data_owner", label: null }] },
    ],
    decisions: [{ role: "team_reviewer", decision: "approve", created_at: "2026-11-11T09:00:00Z", decided_by_name: "Rolf Second" }],
    claimed_by: null,
    claimed_by_me: false,
    created_at: "2026-11-10T09:00:00Z",
    due_at: "2099-11-17T09:00:00Z",
    closed_at: null,
    my_roles: ["data_owner"],
    release_number: 8,
    team: "purchasing",
    data_class: "personal",
    requested_by_name: "Sam Special",
    purpose: "Approve purchase requests",
    reach: "team",
  },
  diff: {
    review_id: "rv-1",
    release_id: "rel-8",
    previous_release_id: "rel-7",
    tier: "H",
    risk: {},
    approved_scopes: [],
    company_memory_models: [],
    changes: [
      { kind: "permission", op: "added", subject: "tool:erp/update_order:write", tier: "H", before: null, after: null },
      { kind: "visibility", op: "changed", subject: "reach", tier: "T", before: "team", after: "department" },
    ],
    blocked: false,
    counts: { info: 1, warn: 1, block: 0 },
    findings: [
      { severity: "warn", code: "js.window_open", file: "app.js", line: 3, message_key: "check.js.window_open", detail: null },
      { severity: "info", code: "deps.vendored", file: "vendor/lib.js", line: null, message_key: "check.js.window_open", detail: null },
    ],
  },
};

/** Every change since the last version a review approved. */
const CODE_DIFF = {
  release_number: 8,
  base_release_number: 5,
  files: [
    { path: "vendor/runtime.js", status: "modified", binary: true, hunks: [] },
    { path: "index.html", status: "modified", binary: false, hunks: [{ header: "@@ -1 +1 @@", lines: [{ op: "-", text: "<h1>Old</h1>" }, { op: "+", text: "<h1>New</h1>" }] }] },
  ],
};
const CODE_ROUTES = { "GET /api/v1/reviews/rv-1/code-diff": CODE_DIFF };

describe("ReviewDecisionDialog", () => {
  it("requires a reason to reject and does not call the API without one", async () => {
    const { calls } = renderWithProviders(<ReviewDecisionDialog reviewId="rv-1" appName="Purchase requests" approverRole="data_owner" decision="reject" onClose={() => undefined} />);
    const dialog = await screen.findByRole("dialog", { name: "Reject Purchase requests" });
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    expect(await screen.findByText("Please give a reason for the rejection.")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: /Reason/u })).toHaveAttribute("aria-invalid", "true");
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    expect(dialog).toHaveAttribute("open");
  });

  it("posts the rejection with reason, CSRF and idempotency key, then closes", async () => {
    const onClose = vi.fn();
    const { calls } = renderWithProviders(<ReviewDecisionDialog reviewId="rv-1" appName="Purchase requests" approverRole="data_owner" decision="reject" onClose={onClose} />, {
      routes: { "POST /api/v1/reviews/rv-1:reject": { id: "rv-1" } },
    });
    await userEvent.type(await screen.findByRole("textbox", { name: /Reason/u }), "Purpose is unclear");
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    expect(await screen.findByText("Rejection saved.")).toBeInTheDocument();
    const call = calls.find((c) => c.url.endsWith(":reject"));
    expect(call?.body).toEqual({ role: "data_owner", reason: "Purpose is unclear" });
    expect(call?.headers["x-papaia-studio-csrf"]).toBe("csrf-from-session");
    expect(call?.headers["idempotency-key"]).toMatch(/^[0-9a-f-]{36}$/u);
    expect(onClose).toHaveBeenCalled();
  });

  it("asks for the reason in the words of its own introduction (N4)", async () => {
    renderWithProviders(<ReviewDecisionDialog reviewId="rv-1" appName="Purchase requests" approverRole="data_owner" decision="approve" onClose={() => undefined} />);
    const dialog = await screen.findByRole("dialog", { name: "Approve Purchase requests" });
    expect(within(dialog).getByText(/purpose, data access and code changes are appropriate\./u)).toBeInTheDocument();
    expect(within(dialog).getByText(/Why are purpose, data access and code changes appropriate\?/u)).toBeInTheDocument();
    expect(within(dialog).queryByText(/display appropriate/u)).toBeNull();
  });

  it("says that an approved version waits for the app's owners when another one runs by now", async () => {
    renderWithProviders(<ReviewDecisionDialog reviewId="rv-1" appName="Purchase requests" approverRole="data_owner" decision="approve" onClose={() => undefined} />, {
      routes: { "POST /api/v1/reviews/rv-1:approve": { id: "rv-1", waits_for_owner: true } },
    });
    await userEvent.type(await screen.findByRole("textbox", { name: /Reason/u }), "Purpose and fields are fine");
    await userEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(await screen.findByText(/The version does not run yet/u)).toBeInTheDocument();
  });

  it("requires a written reason for an approval too", async () => {
    const { calls } = renderWithProviders(<ReviewDecisionDialog reviewId="rv-1" appName="Purchase requests" approverRole="data_owner" decision="approve" onClose={() => undefined} />, {
      routes: { "POST /api/v1/reviews/rv-1:approve": { id: "rv-1" } },
    });
    await userEvent.click(await screen.findByRole("button", { name: "Approve" }));
    expect(await screen.findByText("Please give a reason for the approval (at least 10 characters).")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    await userEvent.type(screen.getByRole("textbox", { name: /Reason/u }), "Purpose and fields are fine");
    await userEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(await screen.findByText("Approval saved.")).toBeInTheDocument();
    expect(calls.find((c) => c.url.endsWith(":approve"))?.body).toEqual({ role: "data_owner", comment: "Purpose and fields are fine" });
  });

  it("shows the separation-of-duties refusal in plain language", async () => {
    renderWithProviders(<ReviewDecisionDialog reviewId="rv-1" appName="Purchase requests" approverRole="data_owner" decision="approve" onClose={() => undefined} />, {
      routes: {
        "POST /api/v1/reviews/rv-1:approve": json({ title: "Forbidden", code: "separation_of_duties", message_key: "policy.separation_of_duties" }, 403),
      },
    });
    await userEvent.type(await screen.findByRole("textbox", { name: /Reason/u }), "Looks correct to me");
    await userEvent.click(screen.getByRole("button", { name: "Approve" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toMatch(/approve/iu);
    expect(alert.textContent).not.toContain("policy.");
  });

  it("closes on Escape through onClose", async () => {
    const onClose = vi.fn();
    renderWithProviders(<ReviewDecisionDialog reviewId="rv-1" appName="Purchase requests" approverRole="data_owner" decision="approve" onClose={onClose} />);
    await screen.findByRole("dialog");
    await userEvent.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalled();
  });

  it("moves focus to the dialog title", async () => {
    renderWithProviders(<ReviewDecisionDialog reviewId="rv-1" appName="Purchase requests" approverRole="data_owner" decision="approve" onClose={() => undefined} />);
    expect(await screen.findByRole("heading", { name: "Approve Purchase requests" })).toHaveFocus();
  });

  it("has no axe violations", async () => {
    const { container } = renderWithProviders(<ReviewDecisionDialog reviewId="rv-1" appName="Purchase requests" approverRole="data_owner" decision="reject" onClose={() => undefined} />);
    await screen.findByRole("dialog");
    expect(await axe(container)).toHaveNoViolations();
  });
});

describe("ReviewDetailView", () => {
  it("explains the change in plain language, with ampel, decisions and code diff", async () => {
    renderWithProviders(<ReviewDetailView detail={REVIEW} />, { routes: CODE_ROUTES });
    expect(await screen.findByRole("heading", { level: 1, name: "Decision on Purchase requests" })).toBeInTheDocument();
    expect(screen.getByText("tool:erp/update_order:write")).toBeInTheDocument();
    expect(screen.getByText("(before: Team, after: Department)")).toBeInTheDocument();
    // permissions in words, the code stays visible
    expect(screen.getByText(/update order \(erp\)/u)).toBeInTheDocument();
    expect(screen.getAllByText("Yellow – warnings: 1").length).toBeGreaterThan(0);
    expect(screen.getByText(/Supervisor or champion: approved/u)).toBeInTheDocument();
    // Only the role that has not decided yet is offered.
    expect(screen.getByText(/Data owner/u, { selector: "p" })).toBeInTheDocument();
    expect(await screen.findByText("<h1>New</h1>")).toBeInTheDocument();
    expect(screen.getByText("All changes since version 5, the last version that a review approved.")).toBeInTheDocument();
    // What the author wrote comes before the vetted runtime.
    expect(screen.getAllByRole("region", { name: /index\.html|runtime\.js/u }).map((r) => r.querySelector(".diff__path")?.textContent)).toEqual(["index.html", "vendor/runtime.js"]);
  });

  it("names the models that get what the company keeps, and says nothing when none does", async () => {
    const memory = { ...REVIEW, diff: { ...REVIEW.diff, company_memory_models: ["chat-large", "chat-small"] } };
    const { unmount } = renderWithProviders(<ReviewDetailView detail={memory} />, { routes: CODE_ROUTES });
    expect(await screen.findByText("Yes, for the models chat-large, chat-small, up to the data class of the request")).toBeInTheDocument();
    unmount();
    renderWithProviders(<ReviewDetailView detail={REVIEW} />, { routes: CODE_ROUTES });
    expect(await screen.findByRole("heading", { level: 1, name: "Decision on Purchase requests" })).toBeInTheDocument();
    expect(screen.queryByText("What the company keeps")).not.toBeInTheDocument();
  });

  it("says that a first version is shown as a whole, and why somebody decided as they did", async () => {
    const refused = { ...REVIEW, review: { ...REVIEW.review, decisions: [{ role: "team_reviewer", decision: "reject", created_at: "2026-11-12T09:00:00Z", decided_by_name: "Rolf Second", reason: "Purpose and data do not match." }] } };
    renderWithProviders(<ReviewDetailView detail={refused} />, { routes: { "GET /api/v1/reviews/rv-1/code-diff": { ...CODE_DIFF, base_release_number: null } } });
    expect(await screen.findByText(/No version of this app has been approved in a review yet/u)).toBeInTheDocument();
    expect(screen.getByText("Purpose and data do not match.")).toBeInTheDocument();
  });

  it("opens the decision dialog from the decision buttons", async () => {
    renderWithProviders(<ReviewDetailView detail={REVIEW} />, { routes: CODE_ROUTES });
    await userEvent.click(await screen.findByRole("button", { name: "Reject" }));
    expect(await screen.findByRole("dialog", { name: "Reject Purchase requests" })).toBeInTheDocument();
  });

  it("blocks approval while a check blocks", async () => {
    renderWithProviders(<ReviewDetailView detail={{ ...REVIEW, diff: { ...REVIEW.diff, blocked: true, counts: { info: 0, warn: 0, block: 1 } } }} />, { routes: CODE_ROUTES });
    expect(await screen.findByRole("button", { name: "Approve" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Reject" })).toBeEnabled();
  });

  it("offers no decision when every required role has decided", async () => {
    const done = { ...REVIEW, review: { ...REVIEW.review, decisions: [...REVIEW.review.decisions, { role: "data_owner", decision: "approve", created_at: "2026-11-12T09:00:00Z" }] } };
    renderWithProviders(<ReviewDetailView detail={done} />, { routes: CODE_ROUTES });
    expect(await screen.findByText("All required roles have decided.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
  });

  it("claims under the open role", async () => {
    const { calls } = renderWithProviders(<ReviewDetailView detail={REVIEW} />, {
      routes: { ...CODE_ROUTES, "POST /api/v1/reviews/rv-1:claim": { ...REVIEW.review, claimed_by_me: true } },
    });
    await userEvent.click(await screen.findByRole("button", { name: /^Claim review ?\(as Data owner\)$/u }));
    await waitFor(() => {
      expect(calls.find((c) => c.url.endsWith(":claim"))?.body).toEqual({ role: "data_owner" });
    });
  });

  it("offers only roles the caller holds and explains who still decides", async () => {
    const k = { ...REVIEW, review: { ...REVIEW.review, required_roles: ["data_owner", "dpo", "works_council"], decisions: [], my_roles: ["data_owner"] } };
    renderWithProviders(<ReviewDetailView detail={k} />, { routes: CODE_ROUTES });
    expect(await screen.findByRole("button", { name: /^Claim review ?\(as Data owner\)$/u })).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: /I decide as/u })).toBeNull();
    const none = { ...k, review: { ...k.review, my_roles: [] } };
    renderWithProviders(<ReviewDetailView detail={none} />, { routes: CODE_ROUTES });
    expect(await screen.findByText(/still waiting for: Data owner, .*You hold none/u)).toBeInTheDocument();
  });

  it("summarises requester, purpose, data and reach and names earlier deciders", async () => {
    renderWithProviders(<ReviewDetailView detail={REVIEW} />, { routes: CODE_ROUTES });
    const card = await screen.findByRole("region", { name: "What this is about" });
    expect(within(card).getByText("Sam Special")).toBeInTheDocument();
    expect(within(card).getByText("Approve purchase requests")).toBeInTheDocument();
    expect(within(card).getByText("Personal data")).toBeInTheDocument();
    expect(within(card).getByText(/preview with sample data further down/u)).toBeInTheDocument();
    expect(screen.getByText(/Supervisor or champion: approved by Rolf Second/u)).toBeInTheDocument();
    // informational findings are folded away, warnings stay visible
    expect(screen.getByText("Show 1 note")).toBeInTheDocument();
  });

  it("says where an approved version stands instead of promising a preview (N4)", async () => {
    const approved = { ...REVIEW, review: { ...REVIEW.review, status: "approved" as const, waits_for_owner: true } };
    const { unmount } = renderWithProviders(<ReviewDetailView detail={approved} />, { routes: CODE_ROUTES });
    let card = await screen.findByRole("region", { name: "What this is about" });
    expect(within(card).getByText("This version is approved. It runs once the app's owners switch it on.")).toBeInTheDocument();
    expect(within(card).queryByText(/preview with sample data further down/u)).toBeNull();
    unmount();
    renderWithProviders(<ReviewDetailView detail={{ ...approved, review: { ...approved.review, waits_for_owner: false } }} />, { routes: CODE_ROUTES });
    card = await screen.findByRole("region", { name: "What this is about" });
    expect(within(card).getByText(/This version is approved and running\./u)).toBeInTheDocument();
  });

  it("shows the author's declarations that data is not personal on the data sheet (N1)", async () => {
    const sheet = {
      ...REVIEW,
      diff: {
        ...REVIEW.diff,
        data_sheet: {
          retention_days: 30,
          tables: [
            {
              name: "visits",
              data_class: "internal" as const,
              columns: 2,
              personal_columns: [],
              not_personal: [
                { column: null, reason: "Only rooms and floors" },
                { column: "name", reason: "Name of the meeting room" },
              ],
              grants: [],
            },
          ],
        },
      },
    };
    const { container } = renderWithProviders(<ReviewDetailView detail={sheet} />, { routes: CODE_ROUTES });
    const card = await screen.findByRole("region", { name: "Data sheet" });
    expect(within(card).getByText("Declared not personal, with reason")).toBeInTheDocument();
    expect(within(card).getByText("Whole table: Only rooms and floors")).toBeInTheDocument();
    expect(within(card).getByText("Column “name”: Name of the meeting room")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("links the live app for a post-release review and offers no request for changes there", async () => {
    const live = { ...REVIEW, review: { ...REVIEW.review, kind: "sample" } };
    renderWithProviders(<ReviewDetailView detail={live} />, { routes: CODE_ROUTES });
    expect(await screen.findByRole("link", { name: "Open the app" })).toHaveAttribute("href", "/a/purchase-requests");
    expect(screen.queryByRole("button", { name: "Request changes" })).toBeNull();
  });

  it("sends the release back with a comment", async () => {
    const { calls } = renderWithProviders(<ReviewDetailView detail={REVIEW} />, {
      routes: { ...CODE_ROUTES, "POST /api/v1/reviews/rv-1:request-changes": { ...REVIEW.review, status: "returned" } },
    });
    await userEvent.click(await screen.findByRole("button", { name: "Request changes" }));
    const dialog = await screen.findByRole("dialog", { name: "Request changes: Purchase requests" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Request changes" }));
    expect(await within(dialog).findByText("Please describe what should change.")).toBeInTheDocument();
    await userEvent.type(within(dialog).getByRole("textbox"), "Name the purpose more precisely");
    await userEvent.click(within(dialog).getByRole("button", { name: "Request changes" }));
    await waitFor(() => {
      expect(calls.find((c) => c.url.endsWith(":request-changes"))?.body).toEqual({ role: "data_owner", comment: "Name the purpose more precisely" });
    });
  });

  it("shows a block app on sample data above the code (usability review)", async () => {
    const screens = { version: 1, screens: [{ id: "start", title: "Requests", blocks: [{ id: "h", type: "heading", text: "Purchase requests" }] }] };
    renderWithProviders(<ReviewDetailView detail={REVIEW} />, {
      routes: { ...CODE_ROUTES, "GET /api/v1/reviews/rv-1/preview": { kind: "blocks", screens } },
    });
    const card = await screen.findByRole("region", { name: "Preview with sample data" });
    expect(within(card).getByText(/made-up sample data instead of real entries/u)).toBeInTheDocument();
    await userEvent.click(within(card).getByRole("button", { name: "Show preview" }));
    expect(await within(card).findByRole("group", { name: "Device of the preview" })).toBeInTheDocument();
    // Above the code, which stays folded away.
    const code = screen.getByRole("region", { name: "Code changes" });
    expect(card.compareDocumentPosition(code) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("says that an app with its own code is not run on the review page", async () => {
    renderWithProviders(<ReviewDetailView detail={REVIEW} />, {
      routes: { ...CODE_ROUTES, "GET /api/v1/reviews/rv-1/preview": { kind: "code", screens: null } },
    });
    const card = await screen.findByRole("region", { name: "Preview with sample data" });
    expect(within(card).getByText(/brings its own code/u)).toBeInTheDocument();
    expect(within(card).queryByRole("button", { name: "Show preview" })).toBeNull();
  });

  it("explains a code diff the caller may not read instead of a generic error", async () => {
    renderWithProviders(<ReviewDetailView detail={REVIEW} />, {
      routes: { ...CODE_ROUTES, "GET /api/v1/reviews/rv-1/code-diff": json({ code: "not_found" }, 404) },
    });
    expect(await screen.findByText(/code changes are not available to you/u)).toBeInTheDocument();
  });

  it("has no axe violations", async () => {
    const { container } = renderWithProviders(<ReviewDetailView detail={REVIEW} />, { routes: CODE_ROUTES });
    await screen.findByText("<h1>New</h1>");
    expect(await axe(container)).toHaveNoViolations();
  });
});

describe("riskView", () => {
  it("reads the stored assessment and skips malformed entries", () => {
    const view = riskView({ triggers: [{ tier: "H", code: "class_personal", detail: null }, { nope: 1 }, "x"], sla_working_days: 5, works_council: "info", audience_size: 40 });
    expect(view.triggers).toEqual([{ tier: "H", code: "class_personal", detail: null }]);
    expect(view.slaDays).toBe(5);
    expect(view.worksCouncil).toBe("info");
    expect(view.audience).toBe(40);
    expect(riskView({}).triggers).toEqual([]);
  });

  it("is shown with the separation-of-duties notice on the detail page", async () => {
    renderWithProviders(<ReviewDetailView detail={{ ...REVIEW, diff: { ...REVIEW.diff, risk: { triggers: [{ tier: "H", code: "class_personal", detail: null }], works_council: "info" } } }} />, { routes: CODE_ROUTES });
    expect(await screen.findByRole("heading", { name: "Why this tier" })).toBeInTheDocument();
    expect(screen.getAllByText("Personal data")[0]).toBeInTheDocument();
    expect(screen.getByText("Information with objection period")).toBeInTheDocument();
    expect(screen.getByText("Four-eyes principle")).toBeInTheDocument();
  });
});

describe("openRoles", () => {
  it("lists required roles without a decision and ignores unknown roles", () => {
    expect(openRoles(REVIEW)).toEqual(["data_owner"]);
    expect(myOpenRoles({ ...REVIEW, review: { ...REVIEW.review, my_roles: [] } })).toEqual([]);
    const older = { ...REVIEW.review };
    delete older.my_roles;
    expect(myOpenRoles({ ...REVIEW, review: older })).toEqual([]);
    expect(myOpenRoles(REVIEW)).toEqual(["data_owner"]);
    expect(openRoles({ ...REVIEW, review: { ...REVIEW.review, required_roles: ["entry-1f", "iso"], decisions: [] } })).toEqual(["entry-1f", "iso"]);
    // A colleague decides as `peer` (profiles for small organisations).
    expect(myOpenRoles({ ...REVIEW, review: { ...REVIEW.review, required_roles: ["peer"], my_roles: ["peer"], decisions: [] } })).toEqual(["peer"]);
  });
});

describe("ReviewDetailView for the information security review (usability review)", () => {
  const detail: ReviewDetail = {
    ...REVIEW,
    review: { ...REVIEW.review, reach: "private" },
    diff: {
      ...REVIEW.diff,
      changes: [
        { kind: "permission", op: "added", subject: "llm:vision", tier: "G", before: null, after: null },
        { kind: "permission", op: "added", subject: "llm:vision:data", tier: "H", before: null, after: null },
        { kind: "store_schema", op: "added", subject: "orders", tier: "T", before: null, after: "internal" },
      ],
      models: [
        { alias: "vision", with_data: true, locations: ["local", "eu"], hosts: ["llm.internal", "llm.eu.example"], max_class: "confidential" },
        { alias: "gone", with_data: false, locations: [], hosts: [], max_class: null },
        { alias: "nohost", with_data: false, locations: ["local"], hosts: [""], max_class: "internal" },
      ],
    },
  };

  it("names where each model runs, once per model, with classes in words", async () => {
    const { container } = renderWithProviders(<ReviewDetailView detail={detail} />, { routes: CODE_ROUTES });
    expect(await screen.findByText(/vision: Local at llm\.internal \/ EU at llm\.eu\.example, at most Confidential/u)).toBeInTheDocument();
    expect(screen.getByText("(receives company data)")).toBeInTheDocument();
    expect(screen.getByText("gone: not in the model catalog")).toBeInTheDocument();
    expect(screen.getByText(/nohost: Local, at most Internal/u)).toBeInTheDocument();
    // One row for the model, the one that sends data.
    expect(screen.queryByText("llm:vision")).toBeNull();
    expect(screen.getByText("llm:vision:data")).toBeInTheDocument();
    expect(screen.getByText(/after: Internal/u)).toBeInTheDocument();
    expect(screen.getByText("Only the person who built the app")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });
});

describe("ReviewDetailView order on a small screen (usability review)", () => {
  it("puts the decision before the code, keeps the code closed and asks only for what the page shows", async () => {
    const { container } = renderWithProviders(<ReviewDetailView detail={REVIEW} />, { routes: CODE_ROUTES });
    const decide = await screen.findByRole("heading", { level: 2, name: "Decision" });
    const code = screen.getByRole("heading", { level: 2, name: "Code changes" });
    expect(decide.compareDocumentPosition(code) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    const details = screen.getByText("Show the code").closest("details");
    expect(details).not.toHaveAttribute("open");
    await userEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(await screen.findByText("By approving you confirm that purpose, data access and code changes are appropriate.")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });
});

describe("ReviewDetailView data sheet (usability review)", () => {
  it("reads the tables in words", async () => {
    const detail: ReviewDetail = {
      ...REVIEW,
      diff: {
        ...REVIEW.diff,
        data_sheet: {
          retention_days: 90,
          tables: [
            {
              name: "entries",
              data_class: "personal",
              columns: 3,
              personal_columns: ["driver"],
              grants: [
                { who: "owner", group: null, label: null, operations: ["read", "insert"], rows: "all", assign: false },
                { who: "group", group: "purchasing", label: "Purchasing", operations: ["read"], rows: "all", assign: false },
              ],
            },
          ],
        },
      },
    };
    const { container } = renderWithProviders(<ReviewDetailView detail={detail} />, { routes: CODE_ROUTES });
    const sheet = await screen.findByRole("region", { name: "Data sheet" });
    expect(within(sheet).getByText("90 days")).toBeInTheDocument();
    expect(within(sheet).getByRole("heading", { level: 3, name: /Table “entries” Personal data, 3 columns/u })).toBeInTheDocument();
    expect(within(sheet).getByText("driver")).toBeInTheDocument();
    expect(within(sheet).getByText(/^Purchasing: /u)).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });
});
