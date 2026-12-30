/** Plain-language sentence for a change of who may read or write an app table (STU-08-A4). */
import { describe, expect, it } from "vitest";

import { plainChanges } from "../../src/features/builder/shareText";
import { createTranslator } from "../../src/i18n";

describe("table grant changes in plain language", () => {
  it("names the table, never the group id", () => {
    const change = {
      kind: "store_grant",
      op: "changed",
      subject: "vermerke:group:vertrieb",
      tier: "T",
      before: null,
      after: null,
    } as const;
    expect(
      plainChanges(createTranslator("de"), [change], {
        tables: { vermerke: "Vermerke" },
      }),
    ).toEqual(["Wer „Vermerke“ lesen oder schreiben darf, ändert sich."]);
    expect(plainChanges(createTranslator("en"), [change])).toEqual([
      "Who may read or write “vermerke” changes.",
    ]);
  });
});

describe("rights in the change list (ADR-0093)", () => {
  const grant = (subject: string, op: "added" | "changed" | "removed", after: string | null, before: string | null = null) => ({ kind: "store_grant", op, subject, tier: "T", before, after }) as const;
  const labels = { tables: { requests: "Requests" }, teams: { purchasing: "Purchasing" } };

  it("says who gets which right, so a wider right is visible to author and reviewer", () => {
    const own = '{"ops":["delete","insert","read","update"],"rows":"own"}';
    expect(plainChanges(createTranslator("en"), [grant("requests:audience", "added", own)], labels)).toEqual([
      "Everyone who may open the app – rights to “Requests”: read, add, change, delete (only their own entries).",
    ]);
    expect(plainChanges(createTranslator("de"), [grant("requests:group:purchasing", "changed", '{"ops":["read"],"rows":"all"}')], labels)).toEqual([
      "Gruppe Purchasing – Rechte an „Requests“: lesen (alle Einträge).",
    ]);
    expect(plainChanges(createTranslator("en"), [grant("requests:audience", "removed", null, own)], labels)).toEqual([
      "Everyone who may open the app – no rights to “Requests” any more.",
    ]);
  });

  it("does not list the owners' own full right", () => {
    expect(plainChanges(createTranslator("en"), [grant("requests:owner", "added", '{"ops":["delete","insert","read","update"],"rows":"all"}')], labels)).toEqual([]);
  });
});

describe("what a screen hands over, checks and reads (ADR-0103, ADR-0104)", () => {
  const change = (kind: string, op: "added" | "changed" | "removed", subject: string, after: string | null = null) => ({ kind, op, subject, tier: "T", before: null, after }) as const;

  it("names the field and what goes into it, and a check that is dropped", () => {
    const changes = [
      change("handover", "changed", "approval:customer", "orders.price"),
      change("handover", "removed", "approval:amount"),
      change("screen_rule", "removed", "read:dangerous_goods"),
      change("document_reading", "changed", "read", "{}"),
    ];
    expect(plainChanges(createTranslator("en"), changes)).toEqual([
      "The process “approval” gets in the field “customer”: orders.price.",
      "The process “approval” no longer gets the field “amount”.",
      "This check of read documents is dropped: dangerous goods.",
      "What a model reads from documents, or what of it is stored, changes.",
    ]);
    expect(plainChanges(createTranslator("de"), changes)[2]).toBe("Diese Prüfung gelesener Dokumente entfällt: Gefahrgut.");
  });

  it("names the confirmation that starts a process, not an empty field (ADR-0113)", () => {
    const labels = { tables: { orders: "Orders" }, columns: { "orders.done_at": "Done", "orders.customer": "Customer" } };
    const changes = [
      change("handover", "added", "driver-order-done: (orders.done_at)", "start"),
      change("handover", "added", "driver-order-done:customer (orders.done_at)", "orders.customer"),
      change("handover", "removed", "driver-order-done:pallets (orders.done_at)"),
      change("handover", "removed", "driver-order-done: (orders.accepted_at)"),
    ];
    expect(plainChanges(createTranslator("en"), changes, labels)).toEqual([
      "The process “driver-order-done” starts once “Done” is confirmed.",
      "After “Done”, the process “driver-order-done” gets in the field “customer”: Customer.",
      "After “Done”, the process “driver-order-done” no longer gets the field “pallets”.",
      "The process “driver-order-done” no longer starts when “orders.accepted_at” is confirmed.",
    ]);
    const german = plainChanges(createTranslator("de"), changes, labels);
    expect(german[0]).toBe("Der Prozess „driver-order-done“ startet, sobald „Done“ bestätigt ist.");
    expect(german.join(" ")).not.toContain("„ (");
  });

  it("names other wording and other values for a connection", () => {
    const changes = [
      { ...change("label", "changed", "orders.approved", "Rejected"), before: "Approved" },
      change("label", "changed", "orders", "Notes"),
      change("connection_call", "changed", "tool:erp/book:write", "[]"),
      change("connection_call", "changed", "egress:flow/approval", "[]"),
    ];
    expect(plainChanges(createTranslator("en"), changes)).toEqual([
      "“Approved” will be called “Rejected” (orders.approved).",
      "The wording for “orders” changes.",
      "Which values “erp/book” gets changes.",
      "Which values “approval” gets changes.",
    ]);
    expect(plainChanges(createTranslator("de"), changes)[0]).toBe("„Approved“ heißt künftig „Rejected“ (orders.approved).");
  });
});
