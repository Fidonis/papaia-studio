/**
 * Runner additions: app information panel, request access, and the
 * non-leaking launch failure screen.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { needsLlmNotice } from "../../src/features/runner/FrameBar";
import { AppInfoDrawer } from "../../src/features/runner/AppInfoDrawer";
import { usedClasses } from "../../src/features/runner/dataAccess";
import { axe, json, LAUNCH, present, renderApp, renderWithProviders } from "../utils";

const DENIED = { ...present(LAUNCH.data_access[1]), granted: false, outcome: "denied" as const, label: null, reason_code: "user_forbidden", message_key: "policy.user_forbidden" };

describe("runner helpers", () => {
  it("lists granted classes, most sensitive first", () => {
    expect(usedClasses([...LAUNCH.data_access, { ...DENIED, data_class: "special" as const }])).toEqual(["personal", "internal"]);
  });

  it("needs the LLM notice for llm permissions or the server flag", () => {
    expect(needsLlmNotice(LAUNCH)).toBe(false);
    expect(needsLlmNotice({ ...LAUNCH, llm_notice: true })).toBe(true);
  });
});

describe("AppInfoDrawer", () => {
  it("explains access, denied items with a why link, and the protections", async () => {
    const onRequest = vi.fn();
    const { baseElement } = renderWithProviders(
      <AppInfoDrawer open launch={{ ...LAUNCH, data_access: [...LAUNCH.data_access, DENIED] }} onClose={() => undefined} onRequestAccess={onRequest} onReportProblem={() => undefined} />,
    );
    const drawer = await screen.findByRole("dialog", { name: "About Purchase requests" });
    expect(within(drawer).getByText("Not allowed")).toBeInTheDocument();
    expect(within(drawer).getByRole("link", { name: "Why?" })).toHaveAttribute("href", "/help/why?code=user_forbidden");
    expect(within(drawer).getByText(/cannot send data to the internet directly/u)).toBeInTheDocument();
    expect(within(drawer).getByText("The app cannot open external links.")).toBeInTheDocument();
    await userEvent.click(within(drawer).getByRole("button", { name: "Request access" }));
    expect(onRequest).toHaveBeenCalledOnce();
    expect(await axe(baseElement)).toHaveNoViolations();
  });
});

describe("runner page", () => {
  it("requests access as a problem report with the access category", async () => {
    const { calls } = renderApp("/a/purchase-requests", {
      routes: {
        "GET /api/v1/apps/purchase-requests/launch": { ...LAUNCH, data_access: [...LAUNCH.data_access, DENIED] },
        "POST /api/v1/apps/app-123/problem-reports": { id: "p1", support_code: "TY-1", status: "open" },
      },
    });
    await userEvent.click(await screen.findByRole("button", { name: "App info (1 limited)" }));
    await userEvent.click(await screen.findByRole("button", { name: "Request access" }));
    const dialog = await screen.findByRole("dialog", { name: "Request access" });
    await userEvent.type(within(dialog).getByRole("textbox"), "I need the order data for invoicing.");
    await userEvent.click(within(dialog).getByRole("button", { name: /Send/u }));
    await waitFor(() => {
      expect((calls.find((c) => c.method === "POST")?.body as { category: string } | undefined)?.category).toBe("access");
    });
  });

  it("does not reveal why an app cannot be opened", async () => {
    renderApp("/a/secret-app", { routes: { "GET /api/v1/apps/secret-app/launch": json({ code: "not_found" }, 404) } });
    expect(await screen.findByRole("heading", { level: 1, name: "This app cannot be opened right now" })).toHaveFocus();
    expect(screen.getByText("The app is not shared with you.")).toBeInTheDocument();
    expect(screen.getByText("The app has been archived.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Why?" })).toHaveAttribute("href", "/help/why?code=app_unavailable");
  });
});
