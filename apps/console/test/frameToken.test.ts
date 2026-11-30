import { describe, expect, it, vi } from "vitest";

import { frameSource } from "../src/features/runner/frameToken";

describe("frameSource", () => {
  it("creates exactly one frame per iframe document, lazily", async () => {
    const createFrame = vi.fn(() => Promise.resolve({ frame: "f1", expires_at: "2026-11-14T12:00:00Z", label: { class: "public" as const, readers: [] } }));
    const source = frameSource({ createFrame }, "purchase-requests", "r1");
    expect(createFrame).not.toHaveBeenCalled();
    await expect(source()).resolves.toBe("f1");
    await expect(source()).resolves.toBe("f1");
    expect(createFrame).toHaveBeenCalledTimes(1);
    expect(createFrame).toHaveBeenCalledWith("purchase-requests", "r1");
  });

  it("never retries after a failure: a second, clean frame would launder the label", async () => {
    const createFrame = vi.fn(() => Promise.reject(new Error("killed")));
    const source = frameSource({ createFrame }, "purchase-requests", "r1");
    await expect(source()).rejects.toThrow("killed");
    await expect(source()).rejects.toThrow("killed");
    expect(createFrame).toHaveBeenCalledTimes(1);
  });
});
