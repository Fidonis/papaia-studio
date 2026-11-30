import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { Ajv2020 } from "ajv/dist/2020.js";

import type { ScreensV1 } from "../src/types.js";

export const PACKAGE_ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
export const REPO_ROOT = join(PACKAGE_ROOT, "..", "..");
export const CORE_SCHEMA_DIR = join(REPO_ROOT, "packages", "core", "src", "papaia_studio_core", "schema");

export function readJson(path: string): unknown {
  return JSON.parse(readFileSync(path, "utf8")) as unknown;
}

/** Reference validators (ajv, draft 2020-12) for the contract and the manifest. */
export function referenceValidators(): { screens: (value: unknown) => boolean; spec: (value: unknown) => unknown[]; media: (value: unknown) => unknown[] } {
  const ajv = new Ajv2020({ strict: false, allErrors: true });
  const screens = ajv.compile(readJson(join(CORE_SCHEMA_DIR, "screens.v1.json")) as object);
  ajv.addSchema(readJson(join(CORE_SCHEMA_DIR, "manifest.v1.json")) as object, "manifest");
  const spec = ajv.getSchema("manifest#/$defs/Spec");
  const media = ajv.getSchema("manifest#/$defs/MediaPermission");
  if (spec === undefined || media === undefined) throw new Error("manifest schema parts missing");
  const errors = (validate: typeof spec, value: unknown): unknown[] => (validate(value) === true ? [] : [...(validate.errors ?? [{ message: "invalid" }])]);
  return { screens: (v) => screens(v), spec: (v) => errors(spec, v), media: (v) => errors(media, v) };
}

/** Lets promises and Preact's batched renders settle. */
export async function flush(times = 6): Promise<void> {
  for (let i = 0; i < times; i += 1) {
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
}

/** An app with one block of every kind, on a table and on a view. */
export function everyBlock(): ScreensV1 {
  return {
    version: 1,
    sources: {
      orders: { kind: "table", table: "orders" },
      sales: { kind: "view", view: "sales-by-month", params: { department: { from_claim: "department" } } },
    },
    tables: [
      {
        name: "orders",
        label: "Orders",
        columns: [
          { name: "customer", label: "Customer", type: "text", required: true },
          { name: "region", label: "Region", type: "choice", options: ["North", "South", "East", "West", "Central"] },
          { name: "kind", label: "Kind", type: "choice", options: ["new", "repeat"] },
          { name: "amount", label: "Amount", type: "decimal" },
          { name: "pieces", label: "Pieces", type: "integer" },
          { name: "urgent", label: "Urgent", type: "boolean" },
          { name: "due", label: "Due", type: "date" },
          { name: "taken_at", label: "Taken at", type: "datetime" },
          { name: "notes", label: "Notes", type: "longtext" },
          { name: "contact", label: "Contact person", type: "text", personal: true },
          { name: "photo", label: "Photo", type: "photo" },
        ],
      },
      {
        name: "checks",
        columns: [
          { name: "item", type: "text" },
          { name: "done", type: "boolean" },
          { name: "period", type: "text" },
          { name: "note", type: "longtext" },
        ],
      },
    ],
    screens: [
      {
        id: "main",
        title: "Everything",
        blocks: [
          { id: "h", type: "heading", text: "Overview", level: 1 },
          { id: "t", type: "text", text: "First paragraph.\n\nSecond paragraph\nwith a line break." },
          { id: "k-count", type: "kpi", width: "quarter", source: "orders", label: "Orders" },
          { id: "k-sum", type: "kpi", width: "quarter", source: "orders", label: "Value", aggregate: "sum", field: "amount", format: "currency", unit: "EUR" },
          { id: "k-view", type: "kpi", width: "quarter", source: "sales", label: "Share", aggregate: "avg", field: "rate", format: "percent" },
          { id: "c", type: "chart", width: "half", source: "sales", title: "Revenue", chart: "line", x: "month", y: "revenue", aggregate: "sum" },
          { id: "tbl", type: "table", source: "orders", title: "All orders", editable: true, export: true, pageSize: 5 },
          {
            id: "f",
            type: "form",
            width: "half",
            table: "orders",
            title: "New order",
            fields: [
              { column: "customer", help: "Company name" },
              { column: "region" },
              { column: "kind" },
              { column: "amount" },
              { column: "pieces", default: 1 },
              { column: "urgent" },
              { column: "due" },
              { column: "taken_at" },
              { column: "notes" },
              { column: "photo" },
            ],
            successMessage: "Order saved.",
          },
          { id: "cl", type: "checklist", table: "checks", title: "Daily checks", items: ["Lights", "Doors"], period: "day" },
          { id: "x", type: "custom", module: "custom/hello.js", sources: ["sales"], tables: ["checks"] },
        ],
      },
      { id: "second", title: "Second", mode: "floor", blocks: [{ id: "h2", type: "heading", text: "Floor" }] },
    ],
  };
}
