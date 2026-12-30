/**
 * "Start workflow" and "My requests" in the block builder (ADR-0095): add a
 * process without code, take over its fields, request enabling, follow a
 * changed process, and stay quiet when papaia Flow is not there.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { starterScreens, validateScreens } from "@papaia-studio/blocks";
import { describe, expect, it, vi } from "vitest";

import type { FlowProcess } from "../../src/api/gateway";
import type { Draft } from "../../src/api/types";
import { fieldsOf, firstStart, hasChanged, isUnfilled, mapFields, processOf, startOf, targetName } from "../../src/features/builder/processes/api";
import { REQUIRED_TEMPLATE_FILES } from "../../src/features/builder/simple/bundle";
import { addBlock, type DefaultTexts, type FormBlock, fromRuntime, paletteFor, processTargets, type Screens, SCREENS_PATH, serialiseScreens, toRuntime, usages, withoutColumn } from "../../src/features/builder/simple/model";
import { APP } from "../fixtures";
import { axe, json, present, type Recorded, renderApp, type Rendered } from "../utils";

const TEMPLATE_KEY = "../../../../../../templates/block-app/";
vi.mock("../../src/features/builder/templateBundles/block-app", async (importOriginal) => {
  const real = (await importOriginal<{ default: Record<string, string> }>()).default;
  const vendored = Object.fromEntries(REQUIRED_TEMPLATE_FILES.filter((p) => p.startsWith("vendor/")).map((p) => [`${TEMPLATE_KEY}${p}`, `// ${p}\n`]));
  return { default: { ...vendored, ...real } };
});

const LEAVE: FlowProcess = {
  workflow: "leave.Request",
  title: { de: "Urlaub beantragen", en: "Request leave" },
  description: null,
  target: "leave-request",
  requested: false,
  fields: [
    { name: "kind", type: "choice", label: "Kind of leave", required: true, options: ["Holiday", "Unpaid"] },
    { name: "days", type: "number", label: "Days", required: true, options: [] },
    { name: "half", type: "boolean", label: "Half a day", required: false, options: [] },
  ],
  unsupported: [],
};
const EXPENSES: FlowProcess = { ...LEAVE, workflow: "Expenses", title: { de: "Spesen", en: "Expenses" }, target: null, fields: [{ name: "amount", type: "number", label: "Amount", required: true, options: [] }] };
const CONTRACT: FlowProcess = { ...LEAVE, workflow: "contract", title: { de: "Vertrag", en: "Contract check" }, target: null, unsupported: ["file", "parties"], fields: [] };

const EMPTY: Screens = { version: 1, screens: [{ id: "main", title: "Overview", blocks: [{ id: "h1", type: "heading", text: "Leave", level: 1 }] }] };
const WITH: Screens = {
  version: 1,
  screens: [{ id: "main", title: "Overview", blocks: [{ id: "workflow", type: "workflow", ...startOf(LEAVE, "en") }, { id: "requests", type: "requests", target: "leave-request" }] }],
};
const MANIFEST = "apiVersion: papaia-studio/v1\nkind: App\nmetadata:\n  slug: leave\n  name: Leave\n  team: hr\nspec:\n  visibility:\n    reach: private\n  permissions: []\n";
const DRAFT: Draft = {
  id: "d-1", app_id: "app-1", app_name: "Leave", app_slug: "leave", commit_id: "c2", head_commit_id: "c2", console_url: null, updated_at: "2026-11-02T10:00:00Z",
  files: [{ path: "papaia-studio.yaml", size: 1, sha256: "a".repeat(64) }, { path: SCREENS_PATH, size: 1, sha256: "b".repeat(64) }, { path: "index.html", size: 1, sha256: "c".repeat(64) }],
};
const OPTIONS = { author: { level: "Q2", state: "active", attribute_names: [] }, teams: [{ name: "hr", display_name: "HR" }], views: [], connectors: [], llm_models: [], export_formats: [], egress_targets: [], preset: { name: "default", testgroup_max: 5, reach_review_threshold: 50, offline_max_class: "internal", egress_max_class: "internal", works_council_enabled: false, purpose_categories: { allowed: [], case_by_case: [], forbidden: [] }, export_rules: {}, review: [] } };

function routes(screens: Screens, flow: unknown): Record<string, unknown> {
  return {
    "GET /api/v1/apps/app-1/drafts/current": DRAFT,
    "GET /api/v1/apps/app-1/drafts/d-1/files": (req: Recorded) => {
      const path = new URL(req.url, "http://x").searchParams.get("path");
      return json({ path, content: path === SCREENS_PATH ? serialiseScreens(screens) : MANIFEST, head_commit_id: "c2" });
    },
    "GET /api/v1/builder/manifest-options": OPTIONS,
    "POST /api/v1/apps/app-1/drafts/d-1/commits": (req: Recorded) => json({ sha: `${(req.body as { parent: string }).parent}x`, created_at: "2026-11-17T10:00:00Z", message: "m", via: "ui", draft: "main", parent_sha: "c2" }, 201),
    ...(flow === undefined ? {} : { "GET /gw/v1/flow/processes": flow }),
  };
}

function open(screens: Screens, flow: unknown, more: Record<string, unknown> = {}): Rendered {
  return renderApp("/build/app-1", { routes: { ...routes(screens, flow), ...more } });
}

const decode = (b64: string): string => new TextDecoder().decode(Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)));

/** The last saved screens and manifest. */
async function saved(calls: readonly Recorded[], check: (screens: Screens, manifest: string) => void): Promise<void> {
  await waitFor(() => {
    const commit = calls.filter((c) => c.method === "POST" && c.url.endsWith("/commits")).at(-1)?.body as { changes: { path: string; content_b64: string }[] } | undefined;
    const files = new Map((commit?.changes ?? []).map((c) => [c.path, decode(c.content_b64)]));
    check(JSON.parse(files.get(SCREENS_PATH) ?? "{}") as Screens, files.get("papaia-studio.yaml") ?? "");
  }, { timeout: 5000 });
}

const palette = async (name: string): Promise<HTMLElement> => screen.findByRole("button", { name: `Add ${name}` }, { timeout: 5000 });

describe("workflow helpers", () => {
  it("suggest a valid target name and find the workflow behind a target", () => {
    expect(targetName("leave.Request")).toBe("leave.request");
    expect(targetName("Urlaub für alle")).toMatch(/^[a-z0-9][a-z0-9:_.-]*$/u);
    expect(processOf([LEAVE, EXPENSES], "leave-request")).toBe(LEAVE);
    // Enabled later under another name: the suggested name still finds it.
    expect(processOf([{ ...EXPENSES, target: "money" }], "expenses")?.target).toBe("money");
    expect(processOf([LEAVE], "other")).toBeUndefined();
  });

  it("take over fields, keep the author's labels and notice changes", () => {
    const own = fieldsOf(LEAVE).map((f) => (f.name === "days" ? { ...f, label: "How long?" } : f));
    expect(hasChanged(LEAVE, own)).toBe(false);
    expect(hasChanged(LEAVE, [...own].reverse())).toBe(false);
    const next: FlowProcess = { ...LEAVE, fields: [...LEAVE.fields.slice(0, 2), { name: "note", type: "longtext", label: "Note", required: false, options: [] }] };
    expect(hasChanged(next, own)).toBe(true);
    expect(fieldsOf(next, own).map((f) => f.label)).toEqual(["Kind of leave", "How long?", "Note"]);
    expect(hasChanged({ ...LEAVE, fields: LEAVE.fields.map((f) => (f.type === "choice" ? { ...f, options: ["Holiday"] } : f)) }, own)).toBe(true);
  });

  it("add valid blocks, prefer an enabled workflow and leave a display alone", () => {
    const texts = {} as DefaultTexts;
    expect(firstStart([CONTRACT, EXPENSES, LEAVE], "de")).toMatchObject({ target: "leave-request", title: "Urlaub beantragen" });
    expect(firstStart([CONTRACT, EXPENSES], "en")?.target).toBe("expenses");
    expect(firstStart([CONTRACT], "en")).toBeUndefined();
    const one = addBlock(EMPTY, "main", "workflow", texts, undefined, startOf(LEAVE, "en"));
    const two = addBlock(one.screens, "main", "requests", texts);
    expect(validateScreens(toRuntime(two.screens))).toMatchObject({ ok: true });
    expect(two.screens.screens[0]?.blocks.at(-1)).toEqual({ id: "requests", type: "requests", target: "leave-request" });
    expect(addBlock(EMPTY, "main", "workflow", texts)).toEqual({ screens: EMPTY, id: undefined });
    expect(paletteFor({ ...EMPTY, display: {} })).not.toContain("workflow");
    expect(paletteFor({ ...EMPTY, display: {} })).not.toContain("requests");
  });
});

describe("a workflow without code", () => {
  it("is added from the palette with its fields; labels, button and My requests follow", async () => {
    const { calls, container } = open(EMPTY, { state: "ready", items: [EXPENSES, LEAVE] });
    const entry = await palette("Start workflow");
    await waitFor(() => { expect(entry).not.toHaveAttribute("aria-disabled"); });
    await userEvent.click(entry);
    // Two workflows to choose from: nothing is picked for the author, and a missing one is explained (SK-7).
    const ask = await screen.findByRole("dialog", { name: "Which workflow should the building block start?" });
    const which = within(ask).getByRole("combobox", { name: "Workflow" });
    expect(which).toHaveDisplayValue("Choose a workflow");
    expect(within(ask).getByText(/Your workflow is not in the list\? Then it does not exist yet/u)).toBeInTheDocument();
    expect(within(ask).getByRole("button", { name: "Add building block" })).toBeDisabled();
    expect(await axe(ask)).toHaveNoViolations();
    await userEvent.selectOptions(which, "Request leave");
    await userEvent.click(within(ask).getByRole("button", { name: "Add building block" }));
    const settings = await screen.findByRole("group", { name: "Settings of Start workflow: Request leave" });
    expect(within(settings).getByRole("combobox", { name: "Workflow" })).toHaveDisplayValue("Request leave");
    expect(within(settings).getByText(/Your workflow is not in the list\?/u)).toBeInTheDocument();
    expect(within(settings).getByText("Choice, required")).toBeInTheDocument();
    const days = within(settings).getByRole("textbox", { name: "Label of “days”" });
    await userEvent.clear(days);
    await userEvent.type(days, "How long?");
    await userEvent.type(within(settings).getByRole("textbox", { name: "Text of the button" }), "Send");
    await userEvent.click(within(settings).getByRole("button", { name: "Add “My requests”" }));
    expect(await axe(container)).toHaveNoViolations();
    await saved(calls, (screens, manifest) => {
      expect(screens.screens[0]?.blocks).toEqual([
        { id: "h1", type: "heading", text: "Leave", level: 1 },
        {
          id: "workflow", type: "workflow", target: "leave-request", title: "Request leave", label: "Send",
          fields: [
            { name: "kind", label: "Kind of leave", type: "choice", required: true, options: ["Holiday", "Unpaid"] },
            { name: "days", label: "How long?", type: "number", required: true },
            { name: "half", label: "Half a day", type: "boolean" },
          ],
        },
        { id: "requests", type: "requests", target: "leave-request" },
      ]);
      // The permission follows from the blocks; nobody writes a manifest.
      expect(manifest).toContain("leave-request");
      expect(manifest.match(/channel: flow/gu)).toHaveLength(1);
    });
  });

  it("can be requested when it is not enabled yet", async () => {
    let requested = false;
    const { calls } = open(EMPTY, () => json({ state: "ready", items: [{ ...EXPENSES, requested }] }), {
      "POST /gw/v1/flow/enable-requests": () => {
        requested = true;
        return json({ state: "requested" }, 202);
      },
    });
    const entry = await palette("Start workflow");
    await waitFor(() => { expect(entry).not.toHaveAttribute("aria-disabled"); });
    await userEvent.click(entry);
    // Even the only workflow is not taken for the author: it may be the wrong one.
    await chooseWorkflow("Expenses (not enabled yet)");
    expect(await screen.findByText(/Apps may not start this workflow yet/u)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Request enabling" }));
    expect(await screen.findByText("Enabling requested. The administration decides on it.")).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST" && c.url.endsWith("/enable-requests"))?.body).toEqual({ workflow: "Expenses" });
    expect(screen.queryByRole("button", { name: "Request enabling" })).toBeNull();
    // The block carries the name the administration is offered, so it works once enabled.
    await saved(calls, (screens) => { expect(screens.screens[0]?.blocks[1]).toMatchObject({ target: "expenses" }); });
  });

  it("shows the answer to a declined request, and a new request replaces it", async () => {
    const declined = { at: "2026-12-23T09:00:00Z", reason: "Use the leave app.", expired: false };
    const { unmount } = open(EMPTY, { state: "ready", items: [{ ...EXPENSES, declined }] }, { "POST /gw/v1/flow/enable-requests": json({ state: "requested" }, 202) });
    const add = async (): Promise<void> => {
      const entry = await palette("Start workflow");
      await waitFor(() => { expect(entry).not.toHaveAttribute("aria-disabled"); });
      await userEvent.click(entry);
      await chooseWorkflow("Expenses (not enabled yet)");
    };
    await add();
    expect(await screen.findByText(/^The administration declined your request on .*2026\. Reason: Use the leave app\.$/u)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Request enabling" }));
    expect(await screen.findByText("Enabling requested. The administration decides on it.")).toBeInTheDocument();
    expect(screen.queryByText(/declined your request/u)).toBeNull();
    unmount();
    open(EMPTY, { state: "ready", items: [{ ...EXPENSES, declined: { ...declined, reason: null, expired: true } }] });
    await add();
    expect(await screen.findByText(/because nobody answered it/u)).toBeInTheDocument();
  });

  it("names the details a block cannot ask for and does not offer the workflow", async () => {
    open(WITH, { state: "ready", items: [LEAVE, CONTRACT] });
    await userEvent.click(await screen.findByRole("button", { name: "Start workflow: Request leave" }, { timeout: 5000 }));
    expect(await screen.findByText(/“Contract check” cannot be used while the workflow asks for these details: file, parties\./u)).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Contract check (does not fit yet)" })).toBeDisabled();
  });

  it("says that the workflow has changed and takes it over again, with its requests", async () => {
    const changed: FlowProcess = { ...LEAVE, workflow: "leave-request", target: "absence", fields: [...LEAVE.fields, { name: "stand_in", type: "text", label: "Stand-in", required: true, options: [] }] };
    const { calls } = open(WITH, { state: "ready", items: [changed] });
    await userEvent.click(await screen.findByRole("button", { name: "Start workflow: Request leave" }, { timeout: 5000 }));
    expect(await screen.findByText(/The workflow has changed\. Its fields/u)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Take over again" }));
    await saved(calls, (screens) => {
      const [start, mine] = screens.screens[0]?.blocks ?? [];
      expect(start).toMatchObject({ target: "absence", fields: [{ name: "kind" }, { name: "days" }, { name: "half" }, { name: "stand_in", required: true }] });
      expect(mine).toMatchObject({ target: "absence" });
    });
    expect(screen.queryByText(/The workflow has changed\. Its fields/u)).toBeNull();
  });
});

describe("without papaia Flow", () => {
  it.each([
    ["absent", { state: "absent", items: [] }, "Workflows cannot be started here because papaia Flow is not set up."],
    ["stopped", { state: "stopped", items: [] }, "Workflows cannot be started right now because papaia Flow is stopped."],
    ["unavailable", { state: "unavailable", items: [] }, "Workflows cannot be started right now because papaia Flow does not answer."],
    ["an older gateway", undefined, "Workflows cannot be started right now because papaia Flow does not answer."],
    ["no workflow", { state: "ready", items: [] }, "There is no fitting workflow in papaia Flow yet that you may start. The administration of papaia Flow sets up new workflows; ask your contact person for one."],
  ])("%s: one sentence, saved blocks stay as they are", async (_, flow, reason) => {
    const { calls, container } = open(WITH, flow);
    const entry = await palette("Start workflow");
    await waitFor(() => { expect(entry).toHaveAccessibleDescription(reason); });
    expect(entry).toHaveAttribute("aria-disabled", "true");
    expect(screen.getAllByText(reason)).toHaveLength(1);
    await userEvent.click(entry);
    // My requests of the process the app starts already can still be added.
    expect(await palette("My requests")).not.toHaveAttribute("aria-disabled");
    await userEvent.click(screen.getByRole("button", { name: "Start workflow: Request leave" }));
    const settings = await screen.findByRole("group", { name: "Settings of Start workflow: Request leave" });
    expect(within(settings).getByRole("textbox", { name: "Label of “days”" })).toHaveValue("Days");
    expect(await axe(container)).toHaveNoViolations();
    expect(document.querySelector("[role=alert]")).toBeNull();
    expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/commits"))).toBe(false);
  });
});

describe("start tile", () => {
  const start = (flow: unknown): Rendered =>
    renderApp("/build/new", {
      routes: {
        "GET /api/v1/builder/manifest-options": OPTIONS,
        "GET /api/v1/me": { sub: "u", tenant: "default", roles: [], groups: ["HR"], qualification: { level: "Q2", maintenance_level: "Q2", state: "valid" } },
        "POST /api/v1/apps": json({ ...APP, id: "app-1", state: "draft" }, 201),
        ...routes(WITH, flow),
      },
    });

  it("is offered with a workflow apps may start and adds both blocks", async () => {
    const { calls, container } = start({ state: "ready", items: [LEAVE] });
    const tile = await screen.findByRole("button", { name: /^Request with approval/u });
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(tile);
    expect(await screen.findByText(/Your app starts as a Request with approval/u, {}, { timeout: 5000 })).toBeInTheDocument();
    const body = present(calls.find((c) => c.method === "POST" && c.url === "/api/v1/apps")).body as { files: { path: string; content_base64: string }[] };
    const files = new Map(body.files.map((f) => [f.path, decode(f.content_base64)]));
    const screens = JSON.parse(files.get(SCREENS_PATH) ?? "") as Screens;
    expect(validateScreens(toRuntime(screens))).toMatchObject({ ok: true });
    expect(screens.screens[0]?.blocks.map((b) => [b.type, "target" in b ? b.target : ""])).toEqual([["workflow", "leave-request"], ["requests", "leave-request"]]);
    expect(files.get("papaia-studio.yaml")).toContain("leave-request");
  });

  it.each([["not enabled", { state: "ready", items: [EXPENSES] }], ["absent", { state: "absent", items: [] }], ["an error", json({ title: "x" }, 503)]])("is not offered: %s", async (_, flow) => {
    const { calls } = start(flow);
    await screen.findByRole("button", { name: /^Checklist/u });
    await waitFor(() => { expect(calls.some((c) => c.url === "/gw/v1/flow/processes")).toBe(true); });
    expect(screen.queryByRole("button", { name: /^Request with approval/u })).toBeNull();
  });
});

const ORDER: FlowProcess = {
  ...LEAVE,
  workflow: "driver-order",
  title: { de: "Fahrauftrag", en: "Driver order" },
  target: "orders-live",
  fields: [
    { name: "customer", type: "text", label: "Customer", required: true, options: [] },
    { name: "due_on", type: "date", label: "Due", required: true, options: [] },
    { name: "pallets", type: "number", label: "Pallets", required: false, options: [] },
    { name: "driver", type: "text", label: "Driver", required: true, options: [] },
    { name: "order_link", type: "text", label: "Address of the order", required: false, options: [] },
  ],
};
const ORDERS: Screens = fromRuntime(starterScreens("orders", { locale: "en" }));
const formOf = (screens: Screens): FormBlock => {
  const form = screens.screens.flatMap((x) => x.blocks).find((b) => b.type === "form");
  if (form?.type !== "form") throw new Error("no form");
  return form;
};

/** Answers the question which workflow a new "Start workflow" block starts (SK-7). */
async function chooseWorkflow(title: string): Promise<void> {
  const ask = await screen.findByRole("dialog", { name: "Which workflow should the building block start?" });
  await userEvent.selectOptions(within(ask).getByRole("combobox", { name: "Workflow" }), title);
  await userEvent.click(within(ask).getByRole("button", { name: "Add building block" }));
}

describe("entries handed over to a workflow (ADR-0104)", () => {
  it("maps columns by name and type, keeps the author's choice and finds the field for the link", () => {
    const columns = ORDERS.tables?.[0]?.columns ?? [];
    const mapped = mapFields(ORDER, columns);
    expect(mapped).toEqual({ target: "orders-live", fields: [{ name: "customer", column: "customer" }, { name: "due_on", column: "due_on" }, { name: "pallets", column: "pallets" }], link: "order_link" });
    expect(ORDER.fields.filter((f) => isUnfilled(f, mapped)).map((f) => f.name)).toEqual(["driver"]);
    const own = mapFields(ORDER, columns, { target: "x", fields: [{ name: "driver", column: "goods" }, { name: "due_on", column: "photo" }] });
    expect(own.fields).toContainEqual({ name: "driver", column: "goods" });
    // A photo never fits: the link leads to it.
    expect(own.fields).toContainEqual({ name: "due_on", column: "due_on" });
  });

  it("knows the workflow of a form, and that a list of entries uses its table", () => {
    expect(processTargets(ORDERS)).toEqual(["driver-orders"]);
    expect(usages(ORDERS, { table: "orders" }).map((b) => b.type)).toContain("requests");
    const form = withoutColumn(formOf(ORDERS), "orders", "goods");
    expect(form).toMatchObject({ process: { fields: expect.not.arrayContaining([{ name: "goods", column: "goods" }]) as unknown } });
    expect(withoutColumn({ id: "l", type: "requests", target: "t", table: "orders", labelColumn: "goods", columns: ["goods"] }, "orders", "goods")).toEqual({ id: "l", type: "requests", target: "t", table: "orders" });
  });

  it("is set up without code: the workflow, its fields, the list and the device", async () => {
    const { calls, container } = open(ORDERS, { state: "ready", items: [EXPENSES, ORDER] });
    await userEvent.click(await screen.findByRole("button", { name: "Form: New order" }, { timeout: 5000 }));
    const settings = await screen.findByRole("group", { name: "Settings of Form: New order" });
    const after = within(settings).getByRole("group", { name: "After saving" });
    // The example names a workflow nobody has yet: the app works, and another can be chosen.
    expect(within(after).getByText(/The workflow behind “driver-orders” does not exist yet/u)).toBeInTheDocument();
    await userEvent.selectOptions(within(after).getByRole("combobox", { name: "Workflow" }), "Driver order");
    const driver = within(after).getByRole("combobox", { name: "Driver" });
    expect(within(after).getByText("The workflow needs this field.")).toBeInTheDocument();
    await userEvent.selectOptions(driver, "Pick-up");
    expect(within(after).queryByText("The workflow needs this field.")).toBeNull();
    expect(within(after).getByRole("combobox", { name: "Address of the order" })).toHaveDisplayValue("Link to the entry");
    expect(within(after).getByRole("switch", { name: "Record without a connection too" })).toBeChecked();
    expect(await axe(container)).toHaveNoViolations();
    await saved(calls, (screens, manifest) => {
      expect(formOf(screens).process).toMatchObject({ target: "orders-live", link: "order_link", fields: expect.arrayContaining([{ name: "driver", column: "pickup" }]) as unknown });
      // The list on the other page follows the form to its new workflow.
      expect(screens.screens[0]?.blocks.at(-1)).toMatchObject({ type: "requests", target: "orders-live", table: "orders" });
      expect(validateScreens(toRuntime(screens))).toMatchObject({ ok: true });
      expect(manifest).toContain("orders-live");
      expect(manifest).toMatch(/offline:\s*\n?\s*\{?\s*tables:/u);
    });
  });

  it("picks no workflow when the hand-over is switched on, and says what to do when it is missing (SK-7)", async () => {
    open(ORDERS, { state: "ready", items: [EXPENSES, ORDER] });
    await userEvent.click(await screen.findByRole("button", { name: "Form: New order" }, { timeout: 5000 }));
    const after = within(await screen.findByRole("group", { name: "Settings of Form: New order" })).getByRole("group", { name: "After saving" });
    const toggle = within(after).getByRole("switch", { name: "Hand over to a workflow" });
    await userEvent.click(toggle);
    expect(toggle).not.toBeChecked();
    await userEvent.click(toggle);
    expect(toggle).toBeChecked();
    expect(within(after).getByRole("combobox", { name: "Workflow" })).toHaveDisplayValue("Choose a workflow");
    expect(within(after).queryByRole("group", { name: "What the workflow gets" })).toBeNull();
    expect(within(after).getByText(/Your workflow is not in the list\?/u)).toBeInTheDocument();
    await userEvent.selectOptions(within(after).getByRole("combobox", { name: "Workflow" }), "Driver order");
    expect(await within(after).findByRole("group", { name: "What the workflow gets" })).toBeInTheDocument();
  });

  it("switches the hand-over and the device off again", async () => {
    const { calls } = open(ORDERS, { state: "absent", items: [] });
    await userEvent.click(await screen.findByRole("button", { name: "Form: New order" }, { timeout: 5000 }));
    const after = within(await screen.findByRole("group", { name: "Settings of Form: New order" })).getByRole("group", { name: "After saving" });
    await userEvent.click(within(after).getByRole("switch", { name: "Record without a connection too" }));
    await userEvent.click(within(after).getByRole("switch", { name: "Hand over to a workflow" }));
    // Without papaia Flow it cannot be switched on again, and the reason is there.
    expect(within(after).getByRole("switch", { name: "Hand over to a workflow" })).toBeDisabled();
    await saved(calls, (screens, manifest) => {
      expect(formOf(screens)).not.toHaveProperty("process");
      expect(formOf(screens).offline).toBe(false);
      expect(manifest).not.toContain("offline");
    });
  });
});
