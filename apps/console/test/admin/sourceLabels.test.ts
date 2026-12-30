/** Origin and data owner of connectors (ADR-0070): parsing and wording. */
import { describe, expect, it } from "vitest";

import { originText } from "../../src/features/admin/AdminPanels";
import { parseDataOwner, parseOrigin } from "../../src/features/admin/catalog/sourceLabels";
import { createTranslator } from "../../src/i18n";

describe("connector origin", () => {
  it("parses platform origins with and without a version", () => {
    expect(parseOrigin("platform:paperless/paperless.documents@0.2.0")).toEqual({ addon: "paperless", id: "paperless.documents", version: "0.2.0" });
    expect(parseOrigin("platform:core/rag.qdrant")).toEqual({ addon: "core", id: "rag.qdrant", version: null });
  });

  it("parses a source the core itself offers", () => {
    expect(parseOrigin("platform:core:rag/qdrant.collections@0.5.0")).toEqual({ addon: "core:rag", id: "qdrant.collections", version: "0.5.0" });
    expect(parseOrigin("platform:addon:rag/x")).toBeNull();
    expect(parseOrigin("platform:core:/x")).toBeNull();
    expect(originText(createTranslator("de").t, "platform:core:rag/qdrant.collections@0.5.0")).toBe("Plattform: core:rag / qdrant.collections (Version 0.5.0)");
  });

  it("treats a missing or foreign value as registered by hand", () => {
    expect(parseOrigin(null)).toBeNull();
    expect(parseOrigin("registry:x")).toBeNull();
    expect(parseOrigin("platform:Paperless/x")).toBeNull();
  });

  it("words the origin in both languages", () => {
    const de = createTranslator("de");
    const en = createTranslator("en");
    expect(originText(de.t, null)).toBe("Von Hand eingetragen");
    expect(originText(en.t, "platform:paperless/paperless.documents@0.2.0")).toBe("Platform: paperless / paperless.documents (version 0.2.0)");
    expect(originText(de.t, "platform:core/rag.qdrant")).toBe("Plattform: core / rag.qdrant");
  });
});

describe("connector data owner", () => {
  it("accepts persons and groups only", () => {
    expect(parseDataOwner("group:dms-owners")).toEqual({ kind: "group", name: "dms-owners" });
    expect(parseDataOwner("person:u-1")).toEqual({ kind: "person", name: "u-1" });
    expect(parseDataOwner("role:x")).toBeNull();
    expect(parseDataOwner("group:")).toBeNull();
    expect(parseDataOwner(undefined)).toBeNull();
  });
});
