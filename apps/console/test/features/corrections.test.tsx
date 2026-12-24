/** Corrections (Art. 16): asked for under "My data", closed on the privacy page, never a deletion. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { PLATFORM_ROLES } from "../../src/features/admin/permissions";
import { axe, renderApp, sessionWith } from "../utils";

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
});
