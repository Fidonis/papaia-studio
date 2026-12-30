/**
 * Seed of the suite demo overlay (`make suite-demo-seed`, deploy/compose/README.md):
 * what the stand-ins need before people click through the templates, done the
 * way administrators would do it, with four eyes. Running it again changes nothing.
 *
 * - The tool `answer_question` of the connector `wiki` (suite-double/wiki.py) is
 *   pinned with class `internal`, so the template "Help at the terminal" finds it.
 * - The workflows the templates hand over to are enabled for apps: the examples
 *   of the guide that the stand-in for Flow offers under their own names.
 * - The app `suite-approval` that decides Flow's tasks is published.
 * - A clearance level lets every synthetic user see `personal` data: each of them is in
 *   one of the department groups below (deploy/compose/keycloak). Without one, the
 *   gateway derives everybody's clearance from the catalog (`internal` here), and the
 *   template "Voice notes", whose table and model are `personal`, refuses to save.
 *
 * Not a test: `make suite-test` leaves this file out (it ends in `.seed.ts`).
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { expect, test } from "@playwright/test";

import { Api, putCatalog, REPO_ROOT, requireStack, signIn, USERS } from "../full-stack/stack.ts";
import { enableWorkflow, stepApp } from "./suite.ts";

/** The clearance level of the demo: who may see `personal` data in apps (ADR-0020, ADR-0104). */
const CLEARANCE = {
  name: "demo-personal",
  spec: { groups: ["purchasing", "production", "sales", "finance", "hr", "it", "privacy-office", "works-council"], max_class: "personal" },
} as const;

/** The targets of the templates "Driver orders" and "Check a delivery note" (docs/guides/examples). */
const WORKFLOWS = ["driver-orders", "driver-order-done", "delivery-note"];

interface WireTool {
  readonly name: string;
  readonly description: string;
  readonly inputSchema: unknown;
  readonly outputSchema: unknown;
}

test.describe.configure({ mode: "serial" });

test("the wiki's tool is pinned", async ({ browser }) => {
  requireStack();
  const tools = JSON.parse(readFileSync(join(REPO_ROOT, "deploy", "compose", "suite-double", "wiki-tools.json"), "utf8")) as WireTool[];
  const page = await signIn(browser, USERS.admin);
  try {
    await putCatalog(new Api(page), "/api/v1/connectors/wiki/tools", {
      tools: tools.map((tool) => ({
        name: tool.name,
        data_class: "internal",
        access: "read",
        description: tool.description,
        input_schema: tool.inputSchema,
        output_schema: tool.outputSchema,
        required_groups: [],
      })),
    });
  } finally {
    await page.context().close();
  }
});

test("the workflows of the templates are enabled for apps", async ({ browser }) => {
  for (const workflow of WORKFLOWS) await enableWorkflow(browser, workflow);
});

test("the app that decides Flow's tasks is published", async ({ browser }) => {
  await stepApp(browser);
});

test("a clearance level lets the demo users see personal data", async ({ browser }) => {
  requireStack();
  // Proposed by one administrator and approved by a second one, as every clearance level.
  const first = await signIn(browser, USERS.admin);
  const proposed = await new Api(first).request("PUT", `/api/v1/config/clearances/${CLEARANCE.name}`, { spec: CLEARANCE.spec });
  expect(proposed.status(), await proposed.text()).toBeLessThan(300);
  const change = ((await proposed.json()) as { change_id?: string | null }).change_id;
  await first.context().close();
  // Unchanged since an earlier run: nothing to approve.
  if (typeof change !== "string") return;
  const second = await signIn(browser, USERS.admin2);
  const approved = await new Api(second).request("POST", `/api/v1/config-changes/${change}:approve`);
  expect([200, 409], await approved.text()).toContain(approved.status());
  await second.context().close();
});
