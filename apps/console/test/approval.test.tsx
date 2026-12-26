import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { ApprovalEntry, VersionApproval } from "../src/api/types";
import { approvalSentence, approverText } from "../src/components/Approval";
import { ReassignReview } from "../src/features/reviews/ReassignReview";
import { createTranslator } from "../src/i18n";
import { renderWithProviders } from "./utils";

const en = createTranslator("en");
const de = createTranslator("de");
const GROUP: ApprovalEntry = {
  key: "entry-1",
  origin: "rule",
  because: null,
  alternatives: [
    { kind: "group", role: null, label: { de: "Vertrieb", en: "Sales" } },
    { kind: "role", role: "iso", label: null },
  ],
};
const PERSON: ApprovalEntry = { key: "entry-2", origin: "rule", because: null, alternatives: [{ kind: "person", role: null, label: { de: "Pia", en: "Pia" } }] };
const BASE: VersionApproval = { when: "before_use", reason: "required", entries: [GROUP], days: 2, distinct_people: true, rules_version: 1 };

describe("who approves, in one sentence", () => {
  it("joins the alternatives of an entry with or, and entries with and", () => {
    expect(approvalSentence(en, BASE)).toBe("Before anybody can use this version it must be approved by: Sales or Information security. Target: within 2 working days.");
    expect(approvalSentence(de, { ...BASE, entries: [GROUP, PERSON] })).toBe(
      "Bevor jemand diese Version nutzen kann, muss sie freigeben: (Vertrieb oder Informationssicherheit) und Pia. Ziel: innerhalb von 2 Arbeitstagen. Jede dieser Freigaben gibt eine andere Person.",
    );
    expect(approvalSentence(en, { ...BASE, entries: [GROUP, PERSON], distinct_people: false })).not.toContain("different person");
  });

  it("says when nobody has to, and why somebody must all the same", () => {
    const none = approvalSentence(en, { ...BASE, when: "none", reason: "rule", entries: [], days: 0 });
    expect(none).toBe("This version can be used at once. Nobody has to approve it. The administration asks for no approval of apps like this.");
    expect(approvalSentence(en, { ...BASE, reason: "import" })).toContain("It contains uploaded files");
    expect(approvalSentence(en, { ...BASE, when: "live_first", days: 5 })).toContain("Within 5 working days it is reviewed by: Sales or");
  });

  it("falls back to the role for reviews without entries", () => {
    expect(approverText(en, undefined, "dpo")).toBe("Data protection officer");
    expect(approverText(en, [GROUP], "entry-1")).toBe("Sales or Information security");
  });
});

describe("reassigning a review", () => {
  it("needs a reason and sends it", async () => {
    const { calls } = renderWithProviders(<ReassignReview reviewId="rv-1" />, { routes: { "POST /api/v1/reviews/rv-1:reassign": { id: "rv-1" } } });
    const button = await screen.findByRole("button", { name: "Reassign" });
    expect(button).toBeDisabled();
    await userEvent.type(screen.getByRole("textbox", { name: /Reason/u }), "group is gone");
    await userEvent.click(button);
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ reason: "group is gone" });
  });
});
