/**
 * Manifest form, document layer: YAML round trip (comments, order and
 * untouched lines survive), each permission kind, client-side schema
 * checks and the mapping of server findings to fields.
 */
import { describe, expect, it } from "vitest";

import { lineDiff } from "../../src/features/builder/manifest/lineDiff";
import { locateFindings } from "../../src/features/builder/manifest/ManifestSettings";
import { schemaEnum, validateManifest } from "../../src/features/builder/manifest/schema";
import { grantTable, renameTable, revokeTable } from "../../src/features/builder/manifest/StorageSection";
import { newPermission } from "../../src/features/builder/manifest/PermissionsSection";
import { editManifest, manifestData, openManifest, pathAtLine, type ManifestEditor } from "../../src/features/builder/manifest/yamlDoc";
import { loadTemplate, TEMPLATE_IDS } from "../../src/features/builder/templates";

const MANIFEST = `# Purchase requests: who may order what.
apiVersion: papaia-studio/v1
kind: App
metadata:
  slug: purchase-requests
  name: Purchase requests # shown in the catalog
  team: purchasing
  purpose: Approve purchases
  criticality: low
  labels: [purchasing, forms]
spec:
  # Start small.
  visibility:
    reach: private
  permissions:
    - kind: store
      tables: [requests] # own table
  store:
    tables:
      - name: requests
        class: internal
        columns:
          - {name: title, type: text}
          - {name: amount, type: decimal}
`;

function edit(text: string, mutate: (e: ManifestEditor) => void): string {
  const out = editManifest(text, mutate);
  if (out === undefined) throw new Error("not editable");
  return out.text;
}

/** Lines removed and added between two texts. */
function changes(before: string, after: string): { removed: string[]; added: string[] } {
  const diff = lineDiff("papaia-studio.yaml", before, after, 0);
  const lines = diff.hunks.flatMap((h) => h.lines);
  return { removed: lines.filter((l) => l.op === "-").map((l) => l.text), added: lines.filter((l) => l.op === "+").map((l) => l.text) };
}

describe("manifest YAML round trip", () => {
  it.each(TEMPLATE_IDS)("reads and writes the %s template without changing a byte", async (id) => {
    const text = (await loadTemplate(id)).get("papaia-studio.yaml") ?? "";
    const manifest = openManifest(text);
    expect(manifest.problems).toEqual([]);
    expect(manifest.reformats).toBe(false);
    expect(edit(text, () => undefined)).toBe(text);
  });

  it.each(TEMPLATE_IDS)("the %s template passes the client schema check", async (id) => {
    const text = (await loadTemplate(id)).get("papaia-studio.yaml") ?? "";
    expect(validateManifest(manifestData(openManifest(text)))).toEqual([]);
  });

  it("changes only the touched line and keeps its comment", () => {
    const out = edit(MANIFEST, (e) => {
      e.set(["metadata", "name"], "Orders");
    });
    expect(changes(MANIFEST, out)).toEqual({
      removed: ["  name: Purchase requests # shown in the catalog"],
      added: ["  name: Orders # shown in the catalog"],
    });
    expect(out).toContain("# Purchase requests: who may order what.");
    expect(out).toContain("  # Start small.");
  });

  it("adds a new key without touching existing lines", () => {
    const out = edit(MANIFEST, (e) => {
      e.set(["metadata", "retention_days"], 365);
    });
    expect(changes(MANIFEST, out)).toEqual({ removed: [], added: ["  retention_days: 365"] });
  });

  it("deletes a key and only its line", () => {
    const out = edit(MANIFEST, (e) => {
      e.set(["metadata", "purpose"], undefined);
    });
    expect(changes(MANIFEST, out)).toEqual({ removed: ["  purpose: Approve purchases"], added: [] });
  });

  it("reconciles a flow list in place", () => {
    const out = edit(MANIFEST, (e) => {
      e.set(["metadata", "labels"], ["purchasing", "forms", "finance"]);
    });
    expect(changes(MANIFEST, out)).toEqual({ removed: ["  labels: [purchasing, forms]"], added: ["  labels: [purchasing, forms, finance]"] });
  });

  it("writes text that would read as another type quoted", () => {
    const out = edit(MANIFEST, (e) => {
      e.set(["metadata", "name"], "true");
      e.set(["metadata", "purpose"], "a: b # c");
    });
    const data = manifestData(openManifest(out)) as { metadata: { name: unknown; purpose: unknown } };
    expect(data.metadata.name).toBe("true");
    expect(data.metadata.purpose).toBe("a: b # c");
  });

  it("keeps CRLF line endings", () => {
    const crlf = MANIFEST.replaceAll("\n", "\r\n");
    const out = edit(crlf, (e) => {
      e.set(["metadata", "criticality"], "high");
    });
    expect(out).toContain("  criticality: high\r\n");
    expect(out.replaceAll("\r\n", "")).not.toContain("\n");
  });

  it("refuses to rewrite a file with a syntax error and reports its line", () => {
    const broken = "metadata:\n  name: [a\nspec: {}\n";
    expect(editManifest(broken, () => undefined)).toBeUndefined();
    expect(openManifest(broken).problems[0]?.line).toBeGreaterThan(0);
  });

  it("flags a file it cannot reproduce exactly", () => {
    const odd = "metadata:\n    slug:    odd-spacing\n";
    expect(openManifest(odd).reformats).toBe(true);
  });
});

describe("each permission kind", () => {
  const cases: [string, (e: ManifestEditor) => void, Record<string, unknown>][] = [
    ["view", (e) => { e.append(["spec", "permissions"], { ...newPermission("view", "open-orders"), params: { department: { from_claim: "department" } } }); }, { kind: "view", view: "open-orders", params: { department: { from_claim: "department" } } }],
    [
      "tool",
      (e) => { e.append(["spec", "permissions"], { ...newPermission("tool", "crm"), tools: ["get_contact"], constraints: { region: { in: ["north", "south"] }, limit: { max_rows: 50 } } }); },
      { kind: "tool", connector: "crm", tools: ["get_contact"], access: "read", constraints: { region: { in: ["north", "south"] }, limit: { max_rows: 50 } } },
    ],
    ["export", (e) => { e.append(["spec", "permissions"], { kind: "export", formats: ["xlsx", "pdf"] }); }, { kind: "export", formats: ["xlsx", "pdf"] }],
    ["egress", (e) => { e.append(["spec", "permissions"], { ...newPermission("egress", "mail"), targets: ["purchasing-inbox"] }); }, { kind: "egress", channel: "mail", targets: ["purchasing-inbox"] }],
    ["llm", (e) => { e.append(["spec", "permissions"], { kind: "llm", models: ["local"], with_data: true }); }, { kind: "llm", models: ["local"], with_data: true }],
    ["media", (e) => { e.append(["spec", "permissions"], { kind: "media", capture: ["photo"], class: "internal" }); }, { kind: "media", capture: ["photo"], class: "internal" }],
  ];

  it.each(cases)("adds a %s permission below the others, nothing else changes", (_kind, mutate, expected) => {
    const out = edit(MANIFEST, mutate);
    const { removed, added } = changes(MANIFEST, out);
    expect(removed).toEqual([]);
    expect(added.length).toBeGreaterThan(0);
    const data = manifestData(openManifest(out)) as { spec: { permissions: unknown[] } };
    expect(data.spec.permissions).toHaveLength(2);
    expect(data.spec.permissions[1]).toEqual(expected);
    expect(validateManifest(data)).toEqual([]);
  });

  it("covers every kind of the schema", () => {
    const kinds = new Set([...cases.map(([k]) => k), "store"]);
    const schemaKinds = ["view", "tool", "export", "egress", "llm", "store", "media"];
    expect([...kinds].sort()).toEqual(schemaKinds.sort());
  });

  it("removes a permission and only its lines", () => {
    const withView = edit(MANIFEST, (e) => { e.append(["spec", "permissions"], { kind: "view", view: "open-orders" }); });
    const out = edit(withView, (e) => { e.removeAt(["spec", "permissions"], 1); });
    expect(out).toBe(MANIFEST);
  });

  it("keeps a store permission, its table and the offline list in step", () => {
    const granted = edit(MANIFEST, (e) => {
      e.append(["spec", "store", "tables"], { name: "notes", class: "internal", columns: [] });
      grantTable(e, manifestData(openManifest(MANIFEST)), "notes");
    });
    expect(granted).toContain("      tables: [requests, notes] # own table");
    const offline = edit(granted, (e) => { e.set(["spec", "offline", "tables"], ["notes"]); });
    const renamed = edit(offline, (e) => { renameTable(e, manifestData(openManifest(offline)), 1, "notes", "memos"); });
    const data = manifestData(openManifest(renamed)) as { spec: { offline: { tables: string[] }; permissions: { tables: string[] }[] } };
    expect(data.spec.offline.tables).toEqual(["memos"]);
    expect(data.spec.permissions[0]?.tables).toEqual(["requests", "memos"]);
    const revoked = edit(renamed, (e) => { revokeTable(e, manifestData(openManifest(renamed)), "memos"); });
    expect(revoked).not.toContain("offline:");
    expect(revoked).toContain("tables: [requests] # own table");
  });
});

describe("client schema checks", () => {
  const data = (text: string): unknown => manifestData(openManifest(text));

  it("reads enums from the schema", () => {
    expect(schemaEnum("Reach")).toEqual(["private", "testgroup", "team", "department", "org"]);
    expect(schemaEnum("ColumnType")).toContain("attachment");
  });

  it("reports pattern, enum, required and unknown keys at their path", () => {
    const text = edit(MANIFEST, (e) => {
      e.set(["metadata", "slug"], "Not A Slug");
      e.set(["spec", "visibility", "reach"], "everyone");
      e.set(["metadata", "team"], undefined);
      e.set(["metadata", "colour"], "red");
    });
    const issues = validateManifest(data(text)).map((i) => `${i.path.join(".")}:${i.code}`);
    expect(issues).toEqual(expect.arrayContaining(["metadata.slug:pattern", "spec.visibility.reach:enum", "metadata.team:required", "metadata.colour:unknownKey"]));
  });

  it("checks the rules between fields", () => {
    const text = edit(MANIFEST, (e) => {
      e.set(["spec", "visibility", "users"], ["erika"]);
      e.append(["spec", "permissions"], { kind: "tool", connector: "crm", tools: ["get"], access: "read", constraints: { region: { in: ["a"], eq: "a" }, other: {} } });
      e.append(["spec", "permissions"], { kind: "view", view: "v", params: { p: { from_claim: "x", value: "y" } } });
      e.set(["spec", "offline", "tables"], ["unknown"]);
      e.set(["spec", "store", "tables", 0, "columns", 0, "max_bytes"], 2048);
    });
    const codes = validateManifest(data(text)).map((i) => i.code);
    expect(codes).toEqual(expect.arrayContaining(["usersOnlyTestgroup", "constraintInAndEq", "constraintEmpty", "bindingExactlyOne", "undeclaredTable", "maxBytesOnlyAttachment"]));
  });
});

describe("server findings next to fields", () => {
  it("maps a finding's line to the field on that line", () => {
    const manifest = openManifest(MANIFEST);
    expect(pathAtLine(manifest, 6)).toEqual(["metadata", "name"]);
    expect(pathAtLine(manifest, 14)).toEqual(["spec", "visibility", "reach"]);
    const located = locateFindings(
      [
        { severity: "warn", code: "x", file: "papaia-studio.yaml", line: 16, message_key: "check.x", detail: null },
        { severity: "warn", code: "y", file: "index.html", line: 2, message_key: "check.y", detail: null },
        { severity: "block", code: "z", file: "papaia-studio.yaml", line: null, message_key: "check.z", detail: null },
      ],
      MANIFEST,
      (f) => f.code,
    );
    expect(located).toEqual([
      { path: ["spec", "permissions", 0], message: "x", server: true },
      { path: undefined, message: "z", server: true },
    ]);
  });

  it("points a missing retention or purpose at its field instead of the file (SK-8)", () => {
    const missing = (code: string) => ({ severity: "block" as const, code, file: "papaia-studio.yaml", line: null, message_key: `check.${code}`, detail: null });
    const located = locateFindings([missing("manifest.retention_missing"), missing("manifest.purpose_missing")], MANIFEST, (f) => f.code);
    expect(located.map((l) => l.path)).toEqual([["metadata", "retention_days"], ["metadata", "purpose"]]);
  });
});
