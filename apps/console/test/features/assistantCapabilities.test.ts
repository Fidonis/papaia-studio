/** Console helpers of "apps as assistant capabilities" (ADR-0072). */
import { describe, expect, it } from "vitest";

import { queryName } from "../../src/features/builder/manifest/AssistantSection";
import { keptQueries } from "../../src/features/builder/simple/manifestSync";
import { offerFrom } from "../../src/features/myapps/AssistantDraftOffer";
import { assistantQueries } from "../../src/features/reviews/ReviewDetailPage";
import { describeScope } from "../../src/features/runner/dataAccess";
import type { ReviewDetail } from "../../src/api/types";

describe("assistant capabilities", () => {
  it("derives valid query names from source names", () => {
    expect(queryName("open-orders")).toBe("open_orders");
    expect(queryName("2024 Mängel")).toBe("q_2024_m_ngel");
    expect(queryName("x".repeat(60))).toHaveLength(31);
    expect(queryName("-")).toBe("query");
  });

  it("describes an assistant scope in plain words", () => {
    expect(describeScope("assistant:open_orders")).toEqual({ key: "runner.access.assistant", params: { label: "open orders" } });
  });

  it("keeps only questions whose source the screens still use", () => {
    const queries = [
      { name: "a", source: { view: "orders" } },
      { name: "b", source: { view: "gone" } },
      { name: "c", source: { table: "items" } },
      { name: "d", source: { table: "other" } },
    ];
    const permissions = [{ kind: "view", view: "orders" }, { kind: "store", tables: ["items", "other"] }];
    const store = { tables: [{ name: "items", columns: [] }] };
    expect(keptQueries(queries, permissions, store).map((q) => (q as { name: string }).name)).toEqual(["a", "c"]);
    expect(keptQueries(undefined, permissions, store)).toEqual([]);
  });

  it("reads the sealed offer only from the expected fragment", () => {
    expect(offerFrom("#assistant-draft=abcdefghijKLMN_-12")).toBe("abcdefghijKLMN_-12");
    expect(offerFrom("#assistant-draft=short")).toBeUndefined();
    expect(offerFrom("#assistant-draft=<script>alert(1)</script>")).toBeUndefined();
    expect(offerFrom("#other=abcdefghijklmnop")).toBeUndefined();
  });

  it("lists the questions a review would allow", () => {
    const detail = {
      review: {},
      diff: {
        approved_scopes: ["view:open-orders", "assistant:toner"],
        changes: [
          { kind: "permission", op: "added", subject: "assistant:open_orders", tier: "T", before: null, after: null },
          { kind: "permission", op: "removed", subject: "assistant:old", tier: "G", before: null, after: null },
        ],
      },
    } as unknown as ReviewDetail;
    expect(assistantQueries(detail)).toEqual(["open_orders", "toner"]);
  });
});
