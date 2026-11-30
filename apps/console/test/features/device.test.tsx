/**
 * CLI sign-ins: code normalisation, hand-over to the gateway page, revoke.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { formatUserCode, normalizeUserCode } from "../../src/features/auth/DevicePage";
import { axe, renderApp } from "../utils";

const GRANTS = {
  items: [{ id: "g-1", client_id: "papaia-studio-cli", client_name: "papaia Studio CLI", channel: "cli", class_ceiling: "internal", created_at: "2026-11-14T08:00:00Z", expires_at: "2026-11-21T08:00:00Z" }],
  next_page_token: null,
};

describe("user codes", () => {
  it("normalises like the gateway and rejects look-alikes", () => {
    expect(normalizeUserCode("bcdf-ghjk")).toBe("BCDFGHJK");
    expect(normalizeUserCode(" BCDF GHJK ")).toBe("BCDFGHJK");
    expect(normalizeUserCode("BCDF-GHJ")).toBeUndefined();
    expect(normalizeUserCode("ABCD-EFGH")).toBeUndefined();
    expect(normalizeUserCode("BCDF-GHJ0")).toBeUndefined();
    expect(formatUserCode("BCDFGHJK")).toBe("BCDF-GHJK");
  });
});

describe("device page", () => {
  it("requires a valid code and the own-sign-in confirmation before handing over", async () => {
    const assign = vi.fn();
    vi.stubGlobal("location", { href: window.location.href, origin: window.location.origin, assign });
    renderApp("/device", { routes: { "GET /gw/v1/oauth/grants": GRANTS } });
    await userEvent.type(await screen.findByRole("textbox", { name: /Code/u }), "nope");
    await userEvent.click(screen.getByRole("button", { name: "Continue to confirmation" }));
    expect(await screen.findByText("This is not a valid code. It consists of 8 letters.")).toBeInTheDocument();
    expect(screen.getByText("Please confirm that you started the sign-in yourself.")).toBeInTheDocument();
    expect(assign).not.toHaveBeenCalled();
    await userEvent.clear(screen.getByRole("textbox", { name: /Code/u }));
    await userEvent.type(screen.getByRole("textbox", { name: /Code/u }), "bcdf-ghjk");
    await userEvent.click(screen.getByRole("checkbox", { name: "I just started this sign-in myself." }));
    await userEvent.click(screen.getByRole("button", { name: "Continue to confirmation" }));
    expect(assign).toHaveBeenCalledWith(expect.stringContaining("/gw/v1/oauth/device?user_code=BCDFGHJK"));
  });

  it("lists active sign-ins and revokes one after confirmation", async () => {
    const { calls, container } = renderApp("/device", { routes: { "GET /gw/v1/oauth/grants": GRANTS, "DELETE /gw/v1/oauth/grants/g-1": null } });
    expect(await screen.findByText("papaia Studio CLI")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(screen.getByRole("button", { name: "End sign-in of papaia Studio CLI" }));
    const dialog = await screen.findByRole("dialog", { name: "End sign-in?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "End" }));
    await waitFor(() => {
      expect(calls.some((c) => c.method === "DELETE" && c.url.endsWith("/oauth/grants/g-1"))).toBe(true);
    });
  });
});
