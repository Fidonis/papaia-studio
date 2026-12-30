/**
 * The kiosk start page says why it is empty (usability review 0.4.0): the
 * device has no apps of its own, or it has some and none is shared with the
 * person who signed in.
 */
import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { axe, renderApp, SESSION } from "../utils";

const EMPTY = { "GET /api/v1/apps/catalog": { items: [], next_page_token: null } };

function kiosk(assigned?: number): typeof SESSION {
  return { ...SESSION, kiosk: { device_name: "Hall 3", idle_seconds: 300, max_session_minutes: 60, ...(assigned === undefined ? {} : { assigned_apps: assigned }) } };
}

describe("empty kiosk start page", () => {
  it("names the assigned apps a person may not open", async () => {
    const { container } = renderApp("/kiosk", { session: kiosk(2), routes: EMPTY });
    expect(await screen.findByText(/2 apps are assigned to this device, but none of them is released for you\./u)).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("uses the singular for one app", async () => {
    renderApp("/kiosk", { session: kiosk(1), routes: EMPTY });
    expect(await screen.findByText(/1 app is assigned to this device, but it is not released for you\./u)).toBeInTheDocument();
  });

  it("says so when no app is assigned", async () => {
    renderApp("/kiosk", { session: kiosk(0), routes: EMPTY });
    expect(await screen.findByText("No app is assigned to this device, and no app is released for you.")).toBeInTheDocument();
  });

  it("reads an older session without the count as no assignment", async () => {
    renderApp("/kiosk", { session: kiosk(), routes: EMPTY });
    expect(await screen.findByText(/^No app is assigned to this device/u)).toBeInTheDocument();
  });
});
