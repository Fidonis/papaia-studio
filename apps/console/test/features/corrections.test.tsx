/** Corrections (Art. 16): asked for under "My data", closed on the privacy page, never a deletion. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { PLATFORM_ROLES } from "../../src/features/admin/permissions";
import { axe, json, renderApp, sessionWith } from "../utils";

const REQUEST = {
  id: "s-1",
  reference: "self-abc",
  kind: "rectification",
  status: "rectification_open",
  state: "open",
  created_at: "2026-11-01T08:00:00Z",
  completed_at: null,
  due_at: "2099-12-01T08:00:00Z",
  is_own: false,
  matches: [],
};
const DETAIL = { ...REQUEST, results: [], note: "My name is Meier, not Meyer.", person_name: "Anna Meier" };
const LIST = "GET /api/v1/subjects/requests";
const ONE = "GET /api/v1/subjects/requests/s-1";
const CLOSE = "POST /api/v1/subjects/requests/s-1:close";
const COORDINATOR = sessionWith([PLATFORM_ROLES.privacyCoordinator], 1);

describe("corrections on the privacy page", () => {
  it("shows whose entry, what is wrong and until when, and closes it as done", async () => {
    const { calls, container } = renderApp("/compliance/privacy", { routes: { [LIST]: [REQUEST], [ONE]: DETAIL, [CLOSE]: { ...DETAIL, status: "rectified" } }, session: COORDINATOR });
    expect(await screen.findByText("My name is Meier, not Meyer.")).toBeInTheDocument();
    expect(screen.getByText("Concerns: Anna Meier")).toBeInTheDocument();
    expect(screen.getByText(/^Answer by /u)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /export|erasure|Approve/iu })).toBeNull();
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(screen.getByRole("button", { name: "Close as done" }));
    await waitFor(() => {
      expect(calls.find((c) => c.method === "POST")?.body).toEqual({ outcome: "done" });
    });
    // The list is read again, so the closed request does not stay open on the page.
    await waitFor(() => {
      expect(calls.filter((c) => c.method === "GET" && c.url.endsWith("/subjects/requests"))).toHaveLength(2);
    });
  });

  it("rejects only with a reason", async () => {
    const { calls } = renderApp("/compliance/privacy", { routes: { [LIST]: [REQUEST], [ONE]: DETAIL, [CLOSE]: DETAIL }, session: COORDINATOR });
    const ask = await screen.findByRole("button", { name: "Reject with a reason" });
    ask.focus();
    await userEvent.keyboard("{Enter}");
    // Said before it is written: the person reads this text.
    expect(screen.getByText(/they read this text under “My data”/u)).toBeInTheDocument();
    // The focus goes to the reason, not to "Cancel", and back when it is cancelled.
    expect(screen.getByRole("textbox", { name: /Reason for the rejection/u })).toHaveFocus();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByRole("button", { name: "Reject with a reason" })).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    expect(await screen.findByText("Give the reason.")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    await userEvent.type(screen.getByRole("textbox", { name: /Reason for the rejection/u }), "The name is right.");
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    await waitFor(() => {
      expect(calls.find((c) => c.method === "POST")?.body).toEqual({ outcome: "rejected", reason: "The name is right." });
    });
  });

  it("does not offer closing one's own request", async () => {
    renderApp("/compliance/privacy", { routes: { [LIST]: [{ ...REQUEST, is_own: true }], [ONE]: DETAIL }, session: COORDINATOR });
    expect(await screen.findByRole("button", { name: "Close as done" })).toBeDisabled();
  });

  it("offers closing one's own request while four eyes are off", async () => {
    renderApp("/compliance/privacy", { routes: { "GET /api/v1/me": { four_eyes: "off" }, [LIST]: [{ ...REQUEST, is_own: true }], [ONE]: DETAIL }, session: COORDINATOR });
    const close = await screen.findByRole("button", { name: "Close as done" });
    await waitFor(() => {
      expect(close).toBeEnabled();
    });
    expect(screen.getByRole("button", { name: "Reject with a reason" })).toBeEnabled();
    expect(screen.queryByText(/A second person has to confirm/u)).toBeNull();
  });
});

describe("copies and erasures on the privacy page", () => {
  const WAITING = { ...REQUEST, id: "s-9", kind: "erasure", status: "erasure_pending", state: "awaiting_second_person" };
  const LISTED = {
    ...WAITING,
    results: [],
    own_lists: [
      { table: "flow_run_starts", entries: 3 },
      { table: "flow_enable_requests", entries: 1 },
      { table: "personal_apps", entries: 12 },
    ],
  };
  const DETAIL_9 = "GET /api/v1/subjects/requests/s-9";
  const REJECT = "POST /api/v1/subjects/requests/s-9:reject";

  it("shows how many entries of the platform's own lists an erasure covers", async () => {
    const { container } = renderApp("/compliance/privacy", { routes: { [LIST]: [WAITING], [DETAIL_9]: LISTED }, session: COORDINATOR });
    expect(await screen.findByText("Started workflows: 3")).toBeInTheDocument();
    expect(screen.getByText("Requests to enable a workflow: 1")).toBeInTheDocument();
    expect(screen.getByText("Favourites and recently used apps: 12")).toBeInTheDocument();
    expect(screen.getByText(/The workflow runs themselves stay in Flow/u)).toBeInTheDocument();
    expect(screen.queryByText("No data about this person was found.")).toBeNull();
    expect(screen.getByRole("button", { name: "Confirm erasure" })).toBeEnabled();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("says that nobody was recognised instead of that nothing was found", async () => {
    const { container } = renderApp("/compliance/privacy", { routes: { [LIST]: [WAITING], [DETAIL_9]: { ...LISTED, own_lists: [], matched_accounts: 0 } }, session: COORDINATOR });
    expect(await screen.findByText("Person not recognised")).toBeInTheDocument();
    expect(screen.getByText(/favourites and recently used apps of the person are therefore not covered/u)).toBeInTheDocument();
    expect(screen.getByText("No entries were found in apps.")).toBeInTheDocument();
    expect(screen.queryByText("No data about this person was found.")).toBeNull();
    expect(screen.getByRole("textbox", { name: /Identifier/u })).toHaveAccessibleDescription(/\(sub\)/u);
    expect(await axe(container)).toHaveNoViolations();
  });

  it("says that there is nothing when the account is known and has no entries", async () => {
    renderApp("/compliance/privacy", { routes: { [LIST]: [WAITING], [DETAIL_9]: { ...LISTED, own_lists: [], matched_accounts: 1 } }, session: COORDINATOR });
    expect(await screen.findByText("No data about this person was found.")).toBeInTheDocument();
    expect(screen.queryByText("Person not recognised")).toBeNull();
  });

  it.each([["completed", "Confirm erasure"], ["rejected", "Reject with a reason"]] as const)("a request that is %s no longer names the entries as stored", async (state, button) => {
    let current: typeof WAITING = WAITING;
    const decide = (): Response => {
      current = { ...WAITING, state };
      return json(current);
    };
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderApp("/compliance/privacy", { routes: { [LIST]: () => json([current]), [DETAIL_9]: LISTED, [REJECT]: decide, "POST /api/v1/subjects/requests/s-9:approve": decide }, session: COORDINATOR });
    expect(await screen.findByText("Started workflows: 3")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: button }));
    if (state === "rejected") {
      await userEvent.type(screen.getByRole("textbox", { name: /Reason for the rejection/u }), "Kept for the audit.");
      await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    }
    await waitFor(() => {
      expect(screen.queryByText("The platform itself also stores about this person:")).toBeNull();
    });
    expect(screen.queryByText(/Confirming deletes these entries/u)).toBeNull();
    expect(screen.queryByText("No data about this person was found.")).toBeNull();
  });

  it("a finished erasure is a record: what was deleted, when, and who confirmed it", async () => {
    const done = { ...WAITING, reference: "self-1f2e", state: "completed", status: "erased", completed_at: "2026-12-02T10:00:00Z", matches: [{ app_id: "a", app: "loans", table: "people", rows: 2, data_class: "personal", written: false }, { app_id: "a", app: "loans", table: "notes", rows: 4, data_class: "internal", written: true }] };
    const { container } = renderApp("/compliance/privacy", { routes: { [LIST]: [done], [DETAIL_9]: { ...LISTED, person_name: "Anna Meier", approved_by_name: "Petra Privacy", note: "I leave in June" } }, session: COORDINATOR });
    expect(await screen.findByText(/Completed on .*2026.*Confirmed by Petra Privacy\./u)).toBeInTheDocument();
    expect(screen.getByText("2 entries deleted in 1 apps:")).toBeInTheDocument();
    expect(screen.getByText("Also deleted from the platform's own lists:")).toBeInTheDocument();
    expect(screen.getByText("Started workflows: 3")).toBeInTheDocument();
    // What the person only wrote stays in the app, and the page says so.
    expect(screen.getByText("loans / notes: 4 entries the person wrote or that are or were assigned to them, without being named in them")).toBeInTheDocument();
    expect(screen.getByText(/The erasure leaves them in place/u)).toBeInTheDocument();
    expect(screen.queryByText("No entries were found in apps.")).toBeNull();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("names the person who asked, and shows their note", async () => {
    renderApp("/compliance/privacy", { routes: { [LIST]: [{ ...WAITING, reference: "self-1f2e" }], [DETAIL_9]: { ...LISTED, person_name: "Anna Meier", note: "I leave in June" } }, session: COORDINATOR });
    expect(await screen.findByText("Requested by Anna Meier through “My data”.")).toBeInTheDocument();
    expect(screen.getByText("I leave in June")).toBeInTheDocument();
  });

  it("gives the data protection officer the records of processing", async () => {
    renderApp("/compliance/privacy", { routes: { [LIST]: [] }, session: sessionWith([PLATFORM_ROLES.dpo]) });
    expect(await screen.findByRole("link", { name: "Export CSV" })).toHaveAttribute("href", expect.stringContaining("/exports/vvt"));
  });

  it("does not let anybody approve before the numbers are there", async () => {
    renderApp("/compliance/privacy", { routes: { [LIST]: [WAITING], [DETAIL_9]: () => json({ status: 503 }, 503) }, session: COORDINATOR });
    expect(await screen.findByRole("button", { name: "Confirm erasure" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Reject with a reason" })).toBeEnabled();
  });

  it("rejects with the reason the person reads", async () => {
    const { calls } = renderApp("/compliance/privacy", { routes: { [LIST]: [WAITING], [DETAIL_9]: LISTED, [REJECT]: { ...WAITING, state: "rejected" } }, session: COORDINATOR });
    await userEvent.click(await screen.findByRole("button", { name: "Reject with a reason" }));
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    await userEvent.type(screen.getByRole("textbox", { name: /Reason for the rejection/u }), "Kept for the audit.");
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    await waitFor(() => {
      expect(calls.find((c) => c.method === "POST")?.body).toEqual({ reason: "Kept for the audit." });
    });
  });
});

describe("corrections in my data", () => {
  const MY_DATA = {
    profile: { display_name: "Anna Meier", department: "", groups_count: 0, roles: [] },
    qualifications: [],
    apps_owned: [],
    legacy_tools_owned: 0,
    store_rows: [],
    requests: [REQUEST, { ...REQUEST, id: "s-2", status: "rectified" }],
    not_held: [],
  };

  it("sends a description and shows the open request with its date", async () => {
    const { calls } = renderApp("/me/data", { routes: { "GET /api/v1/me/data": MY_DATA, "POST /api/v1/me/data/requests": REQUEST } });
    expect(await screen.findAllByText(/^Answer by /u)).toHaveLength(1);
    expect(screen.getByText("In progress")).toBeInTheDocument();
    expect(screen.getByText("Done")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Request a correction" }));
    const dialog = await screen.findByRole("dialog", { name: "Request a correction of your data" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Send request" }));
    expect(await within(dialog).findByText("Describe what is wrong.")).toBeInTheDocument();
    const note = within(dialog).getByRole("textbox");
    expect(note).toHaveAttribute("maxlength", "2000");
    await userEvent.type(note, "Wrong name");
    await userEvent.click(within(dialog).getByRole("button", { name: "Send request" }));
    await waitFor(() => {
      expect(calls.find((c) => c.method === "POST")?.body).toEqual({ kind: "rectification", note: "Wrong name" });
    });
  });

  it("shows the reason of a decision, and nothing where there is none", async () => {
    const requests = [
      { ...REQUEST, id: "a", status: "rectification_rejected", answer: "The name is right." },
      { ...REQUEST, id: "b", kind: "erasure", status: "rejected", answer: null },
      { ...REQUEST, id: "c", kind: "access", status: "rejected" },
    ];
    const { container } = renderApp("/me/data", { routes: { "GET /api/v1/me/data": { ...MY_DATA, requests } } });
    expect(await screen.findByText("The name is right.")).toBeInTheDocument();
    expect(screen.getAllByText("Reason given by the privacy coordination:")).toHaveLength(1);
    expect(screen.getAllByText("Rejected")).toHaveLength(3);
    expect(await axe(container)).toHaveNoViolations();
  });
});
