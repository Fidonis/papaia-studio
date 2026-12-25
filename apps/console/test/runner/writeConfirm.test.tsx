/**
 * The shell's confirmation of a write into a connection (STU-03-A3, PLT-72,
 * PLT-59-A1/A2): names connection, function and object, focus on "Cancel",
 * and every way of cancelling sends nothing.
 */
import type { WriteConfirmRequest } from "@papaia-studio/sdk/bridge";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { WriteConfirmDialog } from "../../src/features/runner/WriteConfirmDialog";
import { axe, renderWithProviders } from "../utils";

const TAG: WriteConfirmRequest = { connection: "paperless", function: "Set tag", object: "Invoice 1001", writeClass: "reversible", affects: [] };
const DELETE: WriteConfirmRequest = { ...TAG, function: "Delete document", writeClass: "final" };
const ENTRY: WriteConfirmRequest = { connection: "qdrant", function: "Add entry", object: "finanzen", writeClass: "affects_others", affects: ["Team Finance", "Monthly report"] };

function open(request: WriteConfirmRequest) {
  const onDone = vi.fn();
  const view = renderWithProviders(<WriteConfirmDialog request={request} appName="Belege" onDone={onDone} />);
  return { onDone, ...view };
}

describe("WriteConfirmDialog", () => {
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

  it("has no axe violations", async () => {
    const { container } = open(DELETE);
    await screen.findByRole("dialog");
    expect(await axe(container)).toHaveNoViolations();
  });
});
