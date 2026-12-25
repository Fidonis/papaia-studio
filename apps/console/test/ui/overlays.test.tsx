/** Dialogs, confirmation with typed phrase, drawers, toasts. */
import { act, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "../../src/api/http";
import { ConfirmDialog, Dialog, Drawer } from "../../src/components/Dialog";
import { useToast } from "../../src/components/Toasts";
import { axe } from "../utils";
import { mount } from "./helpers";

function Opener({ kind }: { readonly kind: "dialog" | "drawer" }): React.ReactNode {
  const [open, setOpen] = useState(false);
  const Comp = kind === "dialog" ? Dialog : Drawer;
  return (
    <>
      <button type="button" onClick={() => { setOpen(true); }}>
        Open
      </button>
      <Comp open={open} title="Details" description="About this app" onClose={() => { setOpen(false); }} footer={<button type="button">Save</button>}>
        <p>Body</p>
      </Comp>
    </>
  );
}

describe("Dialog and Drawer", () => {
  it.each(["dialog", "drawer"] as const)("%s: focuses the title, closes on Escape and returns focus", async (kind) => {
    const { container } = mount(<Opener kind={kind} />);
    const open = await screen.findByRole("button", { name: "Open" });
    await userEvent.click(open);
    const dialog = screen.getByRole("dialog", { name: "Details" });
    expect(dialog).toHaveAccessibleDescription("About this app");
    expect(screen.getByRole("heading", { name: "Details" })).toHaveFocus();
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByText("Body")).toBeNull();
    expect(open).toHaveFocus();
  });

  it("closes from the header button and the footer close button", async () => {
    mount(<Opener kind="dialog" />);
    await userEvent.click(await screen.findByRole("button", { name: "Open" }));
    await userEvent.click(screen.getByRole("button", { name: "Close dialog" }));
    expect(screen.queryByText("Body")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Open" }));
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByText("Body")).toBeNull();
  });

  it("stays open when a file input inside closes its picker (bubbling cancel)", async () => {
    mount(<Opener kind="dialog" />);
    await userEvent.click(await screen.findByRole("button", { name: "Open" }));
    const input = document.createElement("input");
    input.type = "file";
    screen.getByText("Body").append(input);
    act(() => {
      input.dispatchEvent(new Event("cancel", { bubbles: true, cancelable: true }));
    });
    expect(screen.getByText("Body")).toBeVisible();
  });
});

describe("ConfirmDialog", () => {
  function Kill({ onConfirm }: { readonly onConfirm: () => void }): React.ReactNode {
    const [open, setOpen] = useState(true);
    return (
      <>
        <button type="button" onClick={() => { setOpen(true); }}>Again</button>
        <ConfirmDialog
          open={open}
          title="Switch off purchase-requests?"
          description="All users lose access."
          confirmLabel="Switch off now"
          confirmPhrase="purchase-requests"
          onConfirm={onConfirm}
          onCancel={() => { setOpen(false); }}
        >
          <p>112 users affected.</p>
        </ConfirmDialog>
      </>
    );
  }

  it("requires the exact phrase before the dangerous action is enabled", async () => {
    const onConfirm = vi.fn();
    const { container } = mount(<Kill onConfirm={onConfirm} />);
    const confirm = await screen.findByRole("button", { name: "Switch off now" });
    expect(confirm).toBeDisabled();
    const input = screen.getByRole("textbox", { name: "Type “purchase-requests” to confirm" });
    expect(input).toHaveFocus();
    await userEvent.type(input, "purchase");
    expect(screen.getByText("The text does not match yet.")).toBeInTheDocument();
    await userEvent.keyboard("{Enter}");
    expect(onConfirm).not.toHaveBeenCalled();
    await userEvent.type(input, "-requests");
    expect(confirm).toBeEnabled();
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.keyboard("{Enter}");
    expect(onConfirm).toHaveBeenCalledOnce();
  });

  it("offers the fresh sign-in as a button when the action asks for one", async () => {
    const failure = new ApiError(401, { code: "step_up_required", step_up_url: "/gw/v1/auth/login?step_up=1" });
    mount(<ConfirmDialog open title="Approve “orders”?" confirmLabel="Approve" failure={failure} onConfirm={vi.fn()} onCancel={vi.fn()} />);
    const again = await screen.findByRole("link", { name: "Sign in again" });
    expect(again).toHaveAttribute("href", expect.stringMatching(/^\/gw\/v1\/auth\/login\?step_up=1&return_to=/u));
  });

  it("is the kit's destructive dialog: focus on Cancel, so Enter deletes nothing (pattern 5, PLT-62-A4)", async () => {
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    mount(
      <ConfirmDialog open title="Delete “Monthly figures”?" description="“Monthly figures” is deleted for good." confirmLabel="Delete" onConfirm={onConfirm} onCancel={onCancel} />,
    );
    const dialog = await screen.findByRole("dialog", { name: "Delete “Monthly figures”?" });
    expect(dialog).toHaveClass("pk-dialog");
    expect(dialog).toHaveAccessibleDescription("“Monthly figures” is deleted for good.");
    const cancel = screen.getByRole("button", { name: "Cancel" });
    expect(cancel).toHaveFocus();
    expect(cancel.closest(".pk-dialog-actions")).not.toBeNull();
    expect(screen.getByRole("button", { name: "Delete" }).closest(".pk-dialog-actions")).toBe(cancel.closest(".pk-dialog-actions"));
    await userEvent.keyboard("{Enter}");
    expect(onConfirm).not.toHaveBeenCalled();
    expect(onCancel).toHaveBeenCalledOnce();
  });

  it("forgets the typed phrase when closed", async () => {
    mount(<Kill onConfirm={() => undefined} />);
    await userEvent.type(await screen.findByRole("textbox"), "purchase-requests");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await userEvent.click(screen.getByRole("button", { name: "Again" }));
    expect(screen.getByRole("textbox")).toHaveValue("");
    expect(screen.getByRole("button", { name: "Switch off now" })).toBeDisabled();
  });
});

describe("Toasts", () => {
  function Trigger(): React.ReactNode {
    const toast = useToast();
    return (
      <>
        <button type="button" onClick={() => { toast.show("Saved.", "success"); }}>ok</button>
        <button type="button" onClick={() => { toast.show("Sync failed.", "danger", { title: "Connector", action: { label: "Retry", onClick: retry } }); }}>fail</button>
      </>
    );
  }
  const retry = vi.fn();

  it("shows polite and assertive toasts; errors stay until dismissed", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      mount(<Trigger />);
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime.bind(vi) });
      await user.click(await screen.findByRole("button", { name: "ok" }));
      await user.click(screen.getByRole("button", { name: "fail" }));
      expect(screen.getByRole("list", { name: "Notifications" })).toHaveTextContent("Saved.");
      expect(screen.getByRole("list", { name: "Alerts" })).toHaveTextContent("Sync failed.");
      act(() => {
        vi.advanceTimersByTime(9000);
      });
      expect(screen.queryByText("Saved.")).toBeNull();
      expect(screen.getByText("Sync failed.")).toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: "Retry" }));
      expect(retry).toHaveBeenCalledOnce();
      expect(screen.queryByText("Sync failed.")).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });
});
