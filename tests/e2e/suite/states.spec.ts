/**
 * A module that stops or disappears is a quiet state, without a restart of
 * Studio (ADR-0091). Last file of the run: it changes the platform catalog.
 */
import { expect, test } from "@playwright/test";

import { Api, requireStack, signIn, USERS } from "../full-stack/stack.ts";
import { pairWithFlow, setModuleState, stepApp } from "./suite.ts";

/** The gateway reads the catalog again after at most 30 seconds. */
const FOLLOWS = { timeout: 45_000, intervals: [2_000] };

test.beforeAll(async () => {
  requireStack();
  await pairWithFlow();
});

test.afterAll(() => {
  setModuleState("papaia-flow", "running");
});

test("a stopped Flow is named in one sentence, and everything else keeps working", async ({ browser }) => {
  const page = await signIn(browser, USERS.reviewer, { locale: "de-DE" });
  const appId = await stepApp(browser);
  const api = new Api(page);
  const state = async (): Promise<string> => (await api.json<{ state: string }>("GET", "/gw/v1/flow/processes")).state;
  await expect.poll(state, FOLLOWS).toBe("ready");

  setModuleState("papaia-flow", "stopped");
  await expect.poll(state, FOLLOWS).toBe("stopped");
  expect((await api.request("POST", "/gw/v1/flow/enable-requests", { workflow: "suite-travel" })).status()).toBe(503);
  const task = await api.request("GET", "/gw/v1/tasks/1");
  expect(task.status()).toBe(503);
  expect(await task.text()).toContain("flow_not_connected");

  // The overview stays whole and says who did not answer.
  await page.goto("/");
  const tasks = page.getByRole("region", { name: "Meine Aufgaben" });
  await expect(tasks).toContainText("Flow");
  await expect(page.getByRole("alert").filter({ hasText: /\S/u })).toHaveCount(0);
  // Nobody is sent back into a module that does not run.
  const wayBack = async (): Promise<number> => {
    await page.goto(`/run/${appId}?from=flow:run:12`);
    return page.locator('meta[name="papaia-way-back"]').count();
  };
  await expect.poll(wayBack, FOLLOWS).toBe(0);

  setModuleState("papaia-flow", "running");
  await expect.poll(state, FOLLOWS).toBe("ready");
  await page.context().close();
});
