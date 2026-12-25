/**
 * The shell's confirmation of a write into a connection (STU-03-A3, PLT-72,
 * PLT-59-A1/A2): names connection, function and object, focus on "Cancel",
 * and every way of cancelling sends nothing.
 */
import type { WriteConfirmRequest } from "@papaia-studio/sdk/bridge";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { WriteConfirmDialog } from "../../src/features/runner/WriteConfirmDialog";
import { axe, renderWithProviders } from "../utils";

const TAG: WriteConfirmRequest = { connection: "paperless", function: "Set tag", object: "Invoice 1001", writeClass: "reversible", affects: [] };
const DELETE: WriteConfirmRequest = { ...TAG, function: "Delete document", writeClass: "final" };
const ENTRY: WriteConfirmRequest = { connection: "qdrant", function: "Add entry", object: "finanzen", writeClass: "affects_others", affects: ["Team Finance", "Monthly report"] };

function open(request: WriteConfirmRequest, locale: "de" | "en" = "en") {
  vi.spyOn(navigator, "languages", "get").mockReturnValue([locale]);
  const onDone = vi.fn();
  const view = renderWithProviders(<WriteConfirmDialog request={request} appName="Belege" onDone={onDone} />);
  return { onDone, ...view };
}

describe("WriteConfirmDialog", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("names connection, function and object and starts on Cancel (pattern 4)", async () => {
    open(TAG);
    const dialog = await screen.findByRole("dialog", { name: "Confirm change in paperless" });
    expect(dialog.querySelector('[data-pk-confirm="integration"]')).toHaveTextContent("paperless");
    expect(dialog.querySelector('[data-pk-confirm="function"]')).toHaveTextContent("Set tag");
    expect(dialog.querySelector('[data-pk-confirm="object"]')).toHaveTextContent("Invoice 1001");
    expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();
  });

  it("carries out only on the explicit button", async () => {
    const { onDone } = open(TAG);
    await screen.findByRole("dialog");
    await userEvent.click(screen.getByRole("button", { name: "Carry out" }));
    expect(onDone).toHaveBeenCalledExactlyOnceWith(true);
  });

  it.each([
    ["the Cancel button", async () => userEvent.click(screen.getByRole("button", { name: "Cancel" }))],
    ["Escape", async () => userEvent.keyboard("{Escape}")],
    ["Enter on the focused default", async () => userEvent.keyboard("{Enter}")],
    ["a click beside the dialog", async () => userEvent.click(screen.getByRole("dialog"))],
  ])("sends nothing after %s (PLT-59-A2)", async (_how, act) => {
    const { onDone } = open(TAG);
    await screen.findByRole("dialog");
    await act();
    expect(onDone).toHaveBeenCalledWith(false);
    expect(onDone).not.toHaveBeenCalledWith(true);
  });

  it("names the object and says it is deleted for good for a final action (pattern 5)", async () => {
    open(DELETE);
    const dialog = await screen.findByRole("dialog", { name: "Delete “Invoice 1001”?" });
    expect(dialog).toHaveTextContent("“Invoice 1001” will be deleted permanently.");
    expect(screen.getByRole("button", { name: "Delete" })).toHaveClass("btn--danger");
    expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();
  });

  it("names who else the change reaches", async () => {
    open(ENTRY);
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("Affected: Team Finance and Monthly report.");
  });

  const FLOW: WriteConfirmRequest = {
    connection: "papaia Flow",
    function: "flow.submit",
    object: "driver-orders",
    writeClass: "affects_others",
    affects: [],
    operation: "flow.submit",
    details: [{ name: "customer", value: "Example Ltd" }, { name: "goods", value: "<b>Paint</b>" }],
    detailsMore: 2,
    objectMore: 3,
    connectionMore: 1,
  };

  it("shows after a model answer what is sent where, as text (ADR-0104)", async () => {
    const { onDone, container } = open(FLOW);
    const dialog = await screen.findByRole("dialog", { name: "Please confirm: Start a workflow" });
    expect(dialog).toHaveTextContent("The app Belege has used an answer of a model.");
    expect(dialog.querySelector('[data-pk-confirm="integration"]')).toHaveTextContent("papaia Flow and one more recipient not shown here");
    expect(dialog.querySelector('[data-pk-confirm="object"]')).toHaveTextContent("driver-orders and 3 more conditions not shown here");
    expect(dialog).toHaveTextContent("Example Ltd");
    expect(dialog).toHaveTextContent("<b>Paint</b>");
    expect(dialog).toHaveTextContent("2 more fields are not shown here.");
    expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(screen.getByRole("button", { name: "Carry out" }));
    expect(onDone).toHaveBeenCalledExactlyOnceWith(true);
  });

  it.each([
    ["egress.mail", "Send an email"],
    ["egress.workflow", "Send data to a webhook"],
    ["egress.flow", "Start a workflow"],
    ["task.complete", "Complete a task"],
    ["store.update/orders", "Change entries"],
    ["store.delete/orders", "Delete entries"],
    ["store.assign/orders", "Assign an entry to a person"],
    ["toString", "Carry out an action"],
  ])("names %s in words", async (operation, action) => {
    open({ ...FLOW, operation });
    expect(await screen.findByRole("dialog", { name: `Please confirm: ${action}` })).toBeInTheDocument();
  });

  const TITLES = {
    de: { assign: "Bitte bestätigen: Einen Eintrag einer Person zuweisen", flow: "Bitte bestätigen: Ablauf starten" },
    en: { assign: "Please confirm: Assign an entry to a person", flow: "Please confirm: Start a workflow" },
  } as const;
  const ASSIGN: WriteConfirmRequest = {
    connection: "Fahraufträge",
    function: "store.assign/orders",
    object: "4db71e26-0000-4000-8000-000000000000",
    objectTitle: "Musterbau · Lager Nord",
    writeClass: "affects_others",
    affects: [],
    operation: "store.assign/orders",
    details: [{ name: "assignee", value: "Dora", kind: "assignee" }],
    detailsMore: 0,
  };

  it.each([
    ["de", "Zugewiesen an", "Niemand (Zuweisung aufheben)"],
    ["en", "Assigned to", "Nobody (take the entry back)"],
  ] as const)("says in %s which entry goes to whom", async (locale, label, nobody) => {
    const { container, unmount } = open(ASSIGN, locale);
    const dialog = await screen.findByRole("dialog", { name: TITLES[locale].assign });
    const object = dialog.querySelector('[data-pk-confirm="object"]');
    expect(object?.querySelector("bdi")).toHaveTextContent("Musterbau · Lager Nord");
    expect(object?.querySelector(".write-confirm__name")).toHaveTextContent("4db71e26-0000-4000-8000-000000000000");
    expect(dialog).toHaveTextContent(label);
    expect(dialog).toHaveTextContent("Dora");
    expect(dialog).not.toHaveTextContent("assignee");
    expect(await axe(container)).toHaveNoViolations();
    unmount();
    open({ ...ASSIGN, details: [{ name: "assignee", value: "", kind: "unassigned" }] }, locale);
    expect(await screen.findByRole("dialog", { name: TITLES[locale].assign })).toHaveTextContent(nobody);
  });

  it.each([
    ["de", ["Ja", "04.01.2027", "Link zum Eintrag", "Foto"]],
    ["en", ["Yes", "2027", "Link to the entry", "Photo"]],
  ] as const)("shows a hand-over in %s with labels and keeps the names of the process", async (locale, words) => {
    const { container } = open(
      {
        ...FLOW,
        details: [
          { name: "dg", value: "true", label: "Gefahrgut dabei?", kind: "yes" },
          { name: "due_on", value: "2027-01-04", label: "Termin", kind: "date" },
          { name: "result", value: "found", label: "Prüfung", text: "Hinweise gefunden" },
          { name: "url", value: "https://example.com/a", kind: "link" },
          { name: "page", value: "p-1", label: "Seite", kind: "photo" },
        ],
      },
      locale,
    );
    const dialog = await screen.findByRole("dialog", { name: TITLES[locale].flow });
    for (const word of [...words, "Gefahrgut dabei?", "Hinweise gefunden"]) expect(dialog).toHaveTextContent(word);
    const small = [...dialog.querySelectorAll(".write-confirm__name")].map((e) => e.textContent);
    expect(small).toEqual(["dg", "due_on", "result", "found", "url", "page", "p-1"]);
    expect(await axe(container)).toHaveNoViolations();
  });

  it.each([
    ["de", "Ihrer Eingabe"],
    ["en", "what you entered"],
  ] as const)("says in %s that the entry has changed since, and names no model", async (locale, words) => {
    open({ ...FLOW, reason: "changed" }, locale);
    const dialog = await screen.findByRole("dialog", { name: TITLES[locale].flow });
    expect(dialog).toHaveTextContent(words);
    expect(dialog).not.toHaveTextContent(/model/iu);
  });

  it("shows the names below the labels of an entry, so that a label cannot mislead", async () => {
    const { container } = open({
      ...ASSIGN,
      connection: "Notes",
      function: "store.update/orders",
      operation: "store.update/orders",
      details: [
        { name: "accepted_at", value: "2027-01-04T07:00:00Z", label: "Refused on", kind: "datetime" },
        { name: "done_at", value: "2027-01-04T08:00:00Z", label: "Refused on", kind: "datetime" },
        { name: "pallets", value: "3" },
      ],
    });
    const dialog = await screen.findByRole("dialog");
    const small = [...dialog.querySelectorAll(".write-confirm__name")].map((e) => e.textContent);
    expect(small).toEqual(["orders", "4db71e26-0000-4000-8000-000000000000", "accepted_at", "done_at"]);
    expect(await axe(container)).toHaveNoViolations();
  });

  it.each([
    ["de", "101 weitere Zeichen werden hier nicht gezeigt", "2 weitere Felder werden hier nicht gezeigt"],
    ["en", "101 more characters are not shown here", "2 more fields are not shown here"],
  ] as const)("shows in %s what a connection gets and says what is left out", async (locale, characters, fields) => {
    const details = [{ name: "amount", value: "12" }, { name: "note", value: "yyy…", more: 101 }];
    open({ ...ENTRY, details, detailsMore: 2 }, locale);
    const dialog = await screen.findByRole("dialog");
    for (const words of ["amount", "12", "note", "yyy…", characters, fields]) expect(dialog).toHaveTextContent(words);
  });

  it("has no axe violations", async () => {
    const { container } = open(DELETE);
    await screen.findByRole("dialog");
    expect(await axe(container)).toHaveNoViolations();
  });
});
