/** The shell's file dialog (ADR-0117): the person chooses and uploads, a refusal says why, the frame gets nothing else. */
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { fileNameHeader } from "../../src/api/endpoints";
import { ApiError } from "../../src/api/http";
import { acceptAttribute, FileDialog, type FileDialogProps, sizeText } from "../../src/features/runner/FileDialog";
import { fileRejection } from "../../src/features/runner/RunnerPage";
import { axe, renderWithProviders } from "../utils";

function open(props: Partial<FileDialogProps> = {}) {
  const onUpload = vi.fn<FileDialogProps["onUpload"]>(() => Promise.resolve({ status: "stored" }));
  const onCancel = vi.fn();
  renderWithProviders(<FileDialog request={{ accept: [] }} appName="Contracts" className="Confidential" onUpload={onUpload} onCancel={onCancel} {...props} />);
  return { onUpload, onCancel };
}

const pdf = (name = "Vertrag.pdf"): File => new File(["%PDF-1.7 test"], name, { type: "application/pdf" });

describe("file dialog", () => {
  it("names the app and the class, shows the chosen file and uploads it", async () => {
    const { onUpload } = open();
    const dialog = await screen.findByRole("dialog", { name: "File for Contracts" });
    expect(dialog).toHaveTextContent("Confidential");
    expect(screen.getByRole("button", { name: "Upload" })).toBeDisabled();
    await userEvent.upload(screen.getByTestId("file-input"), pdf());
    expect(await screen.findByRole("status")).toHaveTextContent("Vertrag.pdf, 13 B");
    expect(await axe(document.body)).toHaveNoViolations();
    await userEvent.click(screen.getByRole("button", { name: "Upload" }));
    expect(onUpload).toHaveBeenCalledTimes(1);
    expect(onUpload.mock.calls[0]?.[0].name).toBe("Vertrag.pdf");
  });

  it("offers one cancel action, not a second close button beside it (usability review)", async () => {
    const { onCancel } = open();
    await screen.findByRole("dialog");
    expect(screen.queryByRole("button", { name: /^Close$/u })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onCancel).toHaveBeenCalledTimes(1);
  });

  it("shows the gateway's reason for a refused file and lets the person choose another", async () => {
    open({ onUpload: vi.fn<FileDialogProps["onUpload"]>(() => Promise.resolve({ status: "rejected", messageKey: "gateway.no_such_key_for_test" })) });
    await screen.findByRole("dialog");
    await userEvent.upload(screen.getByTestId("file-input"), pdf("macro.docm"));
    await userEvent.click(screen.getByRole("button", { name: "Upload" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Upload" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Choose file" })).toBeEnabled();
  });

  it("keeps the file for a retry after network trouble", async () => {
    open({ onUpload: vi.fn<FileDialogProps["onUpload"]>(() => Promise.reject(new Error("offline"))) });
    await screen.findByRole("dialog");
    await userEvent.upload(screen.getByTestId("file-input"), pdf());
    await userEvent.click(screen.getByRole("button", { name: "Upload" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The file could not be stored.");
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Upload" })).toBeEnabled();
    });
  });

  it("cancels", async () => {
    const { onCancel } = open();
    await userEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    expect(onCancel).toHaveBeenCalled();
  });

  it("narrows the chooser to the asked kinds as a convenience only", () => {
    expect(acceptAttribute(["pdf"])).toBe(".pdf,application/pdf");
    expect(acceptAttribute([])).toContain(".docx");
    expect(acceptAttribute([])).not.toContain("svg");
  });

  it("formats sizes", () => {
    expect(sizeText(900, "en")).toBe("900 B");
    expect(sizeText(2_048, "en")).toBe("2 KB");
    expect(sizeText(1_572_864, "de")).toBe("1,5 MB");
  });
});

describe("file upload helpers", () => {
  it("sends only the last part of the name, encoded and capped", () => {
    expect(fileNameHeader("C:\\Users\\x\\Plan März.pdf")).toBe("Plan%20M%C3%A4rz.pdf");
    expect(fileNameHeader("../../etc/passwd")).toBe("passwd");
    expect(decodeURIComponent(fileNameHeader("a".repeat(400)))).toHaveLength(255);
  });

  it("keeps the gateway's refusals of the file in the dialog and passes everything else on", () => {
    const refusal = (key: string): ApiError => new ApiError(400, { code: "invalid_params", message_key: key });
    expect(fileRejection(refusal("gateway.file_unsafe"))).toBe("gateway.file_unsafe");
    expect(fileRejection(refusal("gateway.storage_quota_exceeded"))).toBe("gateway.storage_quota_exceeded");
    expect(fileRejection(refusal("policy.undeclared"))).toBeUndefined();
    expect(fileRejection(new Error("offline"))).toBeUndefined();
  });
});
