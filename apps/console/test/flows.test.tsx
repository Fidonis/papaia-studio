/**
 * Further end-to-end flows through the route table: review claim, data subject
 * requests, audit filters and the builder preview.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ROLES } from "../src/api/types";
import { DRAFT, REVIEWS, SUBJECT_REQUESTS, TRAIL } from "./fixtures";
import { json, present, renderApp, sessionWith } from "./utils";

const ALL_ROLES = sessionWith(Object.values(ROLES), 4);

const REVIEW = present(REVIEWS[0]);
const DIFF = {
  review_id: "rv-1",
  release_id: "r2",
  previous_release_id: null,
  tier: "H",
  risk: {},
  approved_scopes: [],
  company_memory_models: [],
  changes: [],
  blocked: false,
  counts: { info: 0, warn: 0, block: 0 },
  findings: [],
};
const WITH_ISO = { ...REVIEW, required_roles: ["iso", "data_owner"], decisions: [{ role: "iso", decision: "approve", created_at: "2026-11-11T10:00:00Z" }], my_roles: ["data_owner"] };

describe("review detail route", () => {
  it("loads, claims and shows approvals so far", async () => {
    const { calls } = renderApp("/reviews/rv-1", {
      routes: {
        "GET /api/v1/reviews/rv-1": WITH_ISO,
        "GET /api/v1/reviews/rv-1/diff": DIFF,
        "GET /api/v1/apps/app-1/releases/r2": { id: "r2", commit_sha: "c2" },
        "GET /api/v1/apps/app-1/commits/c2/diff": { commit_id: "c2", base_commit_id: null, files: [] },
        "POST /api/v1/reviews/rv-1:claim": { ...WITH_ISO, claimed_by: "u-me", claimed_by_me: true },
      },
      session: ALL_ROLES,
    });
    expect(await screen.findByRole("heading", { level: 1, name: "Decision on Purchase requests" })).toBeInTheDocument();
    expect(screen.getByText(/Information security: approved/u)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /^Claim review ?\(as Data owner\)$/u }));
    await waitFor(() => {
      expect(calls.find((c) => c.url.endsWith("rv-1:claim") && c.method === "POST")?.body).toEqual({ role: "data_owner" });
    });
  });

  it("shows a plain error for an unknown review", async () => {
    renderApp("/reviews/missing", { routes: { "GET /api/v1/reviews/missing": json({ code: "not_found" }, 404) }, session: ALL_ROLES });
    // Not found or not permitted: the kit text, and no retry, which cannot succeed.
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveAttribute("data-pk-class", "forbidden_or_not_found");
    expect(alert).toHaveTextContent(/does not exist/u);
    expect(screen.queryByRole("button", { name: /Retry|Try again/u })).toBeNull();
  });
});

describe("data subject requests", () => {
  it("validates and starts a search", async () => {
    const { calls } = renderApp("/compliance/privacy", {
      routes: {
        "GET /api/v1/subjects/requests": [],
        "POST /api/v1/subjects/search": { id: "s-2", kind: "access", reference: "REQ-17", status: "awaiting_second_person", created_at: "2026-11-13T11:00:00Z", completed_at: null, results: [] },
      },
      session: ALL_ROLES,
    });
    expect(await screen.findByText("No open requests.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Start search" }));
    expect(screen.getByText("Please enter an identifier.")).toBeInTheDocument();
    expect(screen.getByText("Please state the occasion.")).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Kind of request" }), "erasure");
    await userEvent.type(screen.getByRole("textbox", { name: /Identifier of the data subject/u }), "max@example.test");
    await userEvent.type(screen.getByRole("textbox", { name: /Occasion/u }), "REQ-17");
    await userEvent.click(screen.getByRole("button", { name: "Start search" }));
    expect(await screen.findByText("Search started.")).toBeInTheDocument();
    expect(calls.find((c) => c.url.endsWith("subjects/search"))?.body).toEqual({ identifiers: ["max@example.test"], kind: "erasure", reference: "REQ-17" });
  });

  it("erases only after an explicit confirmation by a second person", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
    const { calls } = renderApp("/compliance/privacy", {
      routes: {
        "GET /api/v1/subjects/requests": [{ ...SUBJECT_REQUESTS[0], is_own: false }],
        "GET /api/v1/subjects/requests/s-1": { ...SUBJECT_REQUESTS[0], is_own: false, results: [], own_lists: [] },
        "POST /api/v1/subjects/requests/s-1:approve": { ...SUBJECT_REQUESTS[0], state: "completed" },
      },
      session: ALL_ROLES,
    });
    const button = await screen.findByRole("button", { name: "Confirm erasure" });
    // Open once the numbers of the request are there.
    await waitFor(() => {
      expect(button).toBeEnabled();
    });
    await userEvent.click(button);
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    await userEvent.click(button);
    expect(confirm).toHaveBeenCalledTimes(2);
    expect(calls.some((c) => c.method === "POST" && c.url.endsWith("s-1:approve"))).toBe(true);
  });

  it("rejects a request and offers a finished disclosure for download", async () => {
    const { calls } = renderApp("/compliance/privacy", {
      routes: {
        "GET /api/v1/subjects/requests": [SUBJECT_REQUESTS[1], { ...SUBJECT_REQUESTS[1], id: "s-3", state: "completed" }],
        "GET /api/v1/subjects/requests/s-3/export": [],
        "POST /api/v1/subjects/requests/s-2:reject": { ...SUBJECT_REQUESTS[1], state: "rejected" },
      },
      session: ALL_ROLES,
    });
    // The disclosure is fetched with the session (no bare link that could be shared).
    expect(await screen.findByRole("button", { name: "Download disclosure" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Reject with a reason" }));
    await userEvent.type(screen.getByRole("textbox", { name: /Reason for the rejection/u }), "Asked twice.");
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    const sent = calls.find((c) => c.url.endsWith("s-2:reject"));
    expect(sent?.body).toMatchObject({ reason: "Asked twice." });
  });
});

describe("audit trail filters", () => {
  it("filters by type and period and exports the same filter", async () => {
    const { calls } = renderApp("/compliance/audit", {
      routes: {
        "GET /api/v1/trail": { items: TRAIL, next_after_seq: null },
        "GET /api/v1/trail/verify": { ok: true, checked: 2, first_invalid_seq: null, anchor_day: null, last_seq: 2, last_hash: "b".repeat(64) },
      },
      session: ALL_ROLES,
    });
    await screen.findByText("p:3f2a");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Event" }), "release.promoted");
    await userEvent.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() => {
      expect(calls.some((c) => c.url.startsWith("/api/v1/trail?") && c.url.includes("event_type=release.promoted"))).toBe(true);
    });
    expect(screen.getByRole("link", { name: "Export (JSON Lines)" })).toHaveAttribute("href", "/api/v1/trail/export");
    expect(screen.getByText(/last anchor: none yet/u)).toBeInTheDocument();
  });
});

describe("builder preview", () => {
  it("starts a preview against demo data and opens the publish dialog", async () => {
    const { calls } = renderApp("/build/app-1", {
      routes: {
        "GET /api/v1/apps/app-1/drafts/current": DRAFT,
        "GET /api/v1/apps/app-1/drafts/d-1/files": { path: "index.html", content: "<h1>Hello</h1>", head_commit_id: "c2" },
        "POST /api/v1/apps/app-1/drafts/d-1/preview": { bundle_path: "/a/default/sha256-draft-d-1/index.html", release_id: "preview-1" },
        "GET /api/v1/apps/app-1/drafts/d-1/publish-preview": json({ code: "invalid" }, 422),
      },
      session: ALL_ROLES,
    });
    await screen.findByRole("textbox", { name: "Code of index.html" });
    await userEvent.click(screen.getByRole("button", { name: "Preview with demo data" }));
    const frame = await screen.findByTitle("Preview: Purchase requests");
    expect(frame.getAttribute("src")).toBe("https://usercontent.example-apps.test/a/default/sha256-draft-d-1/index.html");
    expect(frame.getAttribute("sandbox")).toBe("allow-scripts allow-forms allow-modals");
    expect(calls.some((c) => c.url.endsWith("/preview") && c.method === "POST")).toBe(true);
    await userEvent.click(screen.getByRole("button", { name: "Submit the app" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("heading", { level: 2 })).toBeInTheDocument();
  });

  it("switches files from the tree", async () => {
    const { calls } = renderApp("/build/app-1", {
      routes: {
        "GET /api/v1/apps/app-1/drafts/current": DRAFT,
        "GET /api/v1/apps/app-1/drafts/d-1/files": (req: { url: string }) =>
          json({ path: req.url.includes("papaia-studio.yaml") ? "papaia-studio.yaml" : "index.html", content: "name: x", head_commit_id: "c2" }),
      },
      session: ALL_ROLES,
    });
    await screen.findByRole("textbox", { name: "Code of index.html" });
    await userEvent.click(screen.getByRole("button", { name: "papaia-studio.yaml" }));
    expect(await screen.findByRole("textbox", { name: "Code of papaia-studio.yaml" })).toBeInTheDocument();
    expect(calls.some((c) => c.url.includes("path=papaia-studio.yaml"))).toBe(true);
    expect(present(screen.getByRole("button", { name: "papaia-studio.yaml" }))).toHaveAttribute("aria-current", "true");
  });
});
