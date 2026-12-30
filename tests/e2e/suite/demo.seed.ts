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
 *
 * Not a test: `make suite-test` leaves this file out (it ends in `.seed.ts`).
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { test } from "@playwright/test";

import { Api, putCatalog, REPO_ROOT, requireStack, signIn, USERS } from "../full-stack/stack.ts";
import { enableWorkflow, stepApp } from "./suite.ts";

/** The targets of the templates "Driver orders" and "Check a delivery note" (docs/guides/examples). */
const WORKFLOWS = ["driver-orders", "driver-order-done", "delivery-note", "suite-order"];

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
