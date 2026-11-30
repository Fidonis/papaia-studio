import { describe, expect, it, vi } from "vitest";

import { ConfigError, loadRuntimeConfig, parseRuntimeConfig, parseUsercontentOrigin } from "../src/config";

const SHELL = "https://tools.example.test";

describe("parseUsercontentOrigin", () => {
  it("accepts a bare https origin and normalises a trailing slash", () => {
    expect(parseUsercontentOrigin("https://apps.example-apps.test/", SHELL)).toBe("https://apps.example-apps.test");
  });

  it("accepts plain http only on loopback for development", () => {
    expect(parseUsercontentOrigin("http://127.0.0.1:8081", SHELL)).toBe("http://127.0.0.1:8081");
    expect(() => parseUsercontentOrigin("http://apps.example-apps.test", SHELL)).toThrow(ConfigError);
  });

  it.each([
    ["", "required"],
    [42, "required"],
    ["not a url", "not a URL"],
    ["javascript:alert(1)", "https"],
    ["https://apps.example-apps.test/a", "bare origin"],
    ["https://apps.example-apps.test?x=1", "bare origin"],
    ["https://user:pw@apps.example-apps.test", "bare origin"],
    ["https://APPS.example-apps.test", "bare origin"],
  ])("rejects %j", (value, message) => {
    expect(() => parseUsercontentOrigin(value, SHELL)).toThrow(message);
  });

  it("refuses the shell origin itself: apps would get the session cookie", () => {
    expect(() => parseUsercontentOrigin(SHELL, SHELL)).toThrow("differ");
  });
});

describe("parseRuntimeConfig", () => {
  it("applies defaults", () => {
    expect(parseRuntimeConfig({ usercontentOrigin: "https://u.example-apps.test" }, SHELL)).toEqual({
      usercontentOrigin: "https://u.example-apps.test",
      appDomainMode: "two-origins",
      defaultLocale: "de",
      gatewayBase: "/gw",
      apiBase: "/api/v1",
      csrfCookie: "__Host-ty_csrf",
    });
  });

  it("accepts overrides and strips trailing slashes from paths", () => {
    const config = parseRuntimeConfig(
      { usercontentOrigin: "https://u.example-apps.test", defaultLocale: "en", gatewayBase: "/gateway/", apiBase: "/gateway/api/v1", csrfCookie: "csrf" },
      SHELL,
    );
    expect(config.gatewayBase).toBe("/gateway");
    expect(config.defaultLocale).toBe("en");
    expect(config.csrfCookie).toBe("csrf");
  });

  it.each([
    [null, "object"],
    [[], "object"],
    [{ usercontentOrigin: "https://u.example-apps.test", defaultLocale: "fr" }, "defaultLocale"],
    [{ usercontentOrigin: "https://u.example-apps.test", gatewayBase: "https://evil.test" }, "gatewayBase"],
    [{ usercontentOrigin: "https://u.example-apps.test", apiBase: "//evil.test/api" }, "apiBase"],
    [{ usercontentOrigin: "https://u.example-apps.test", csrfCookie: "a b" }, "csrfCookie"],
  ])("rejects %j", (raw, message) => {
    expect(() => parseRuntimeConfig(raw, SHELL)).toThrow(message);
  });
});

describe("loadRuntimeConfig", () => {
  it("fetches /config.json without following redirects", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ usercontentOrigin: "https://u.example-apps.test" })));
    const config = await loadRuntimeConfig(fetchMock, SHELL);
    expect(config.usercontentOrigin).toBe("https://u.example-apps.test");
    expect(fetchMock).toHaveBeenCalledWith("/config.json", expect.objectContaining({ redirect: "error", cache: "no-store" }));
  });

  it("fails on HTTP errors", async () => {
    const fetchMock = vi.fn(async () => new Response("", { status: 500 }));
    await expect(loadRuntimeConfig(fetchMock as unknown as typeof fetch, SHELL)).rejects.toThrow(ConfigError);
  });
});
