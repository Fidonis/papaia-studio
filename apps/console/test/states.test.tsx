/**
 * Empty, loading and error states (STU-33, PLT-07, PLT-73, PLT-76 patterns 6
 * to 8): the code list maps every situation to a kit code, every message has
 * the three parts in their order, no visible text matches a forbidden pattern
 * of the kit, and a load never spins for longer than the kit's abort time.
 */
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { caseOf, describeState, type StateCase, STATE_CASES, STUDIO_CODES, LoadTimeoutError } from "../src/api/codeList";
import { ApiClient, ApiError, CORRELATION_HEADER, type Problem } from "../src/api/http";
import { EmptyView, ErrorState, LoadingState, StatePage } from "../src/components/Feedback";
import { CATALOGS, createTranslator, I18nProvider, type Locale } from "../src/i18n";
import { forbiddenPatterns, isKitCode, jsPattern, kitClass, kitCodeText, kitPattern, kitState, KIT_TIMING } from "../src/i18n/kit";
import kitMessages from "../src/i18n/kit-messages.json";
import { ReportProblemDialog } from "../src/features/runner/ReportProblemDialog";
import { CATALOG_APP, page } from "./fixtures";
import { inKitFrame, json, present, renderApp, renderWithProviders, sessionWith } from "./utils";

const LOCALES: readonly Locale[] = ["de", "en"];
const REF = "0193f2c4-7d1e-7a00-8000-00000000c0de";

function apiError(status: number, problem: Omit<Problem, "status"> = {}): ApiError {
  return new ApiError(status, { status, correlation_id: REF, ...problem });
}

/** One failure per situation of STU-33-A2, as the servers or the browser report it. */
const SITUATIONS: Readonly<Record<StateCase, { readonly error: unknown; readonly target?: "flow" | "data" }>> = {
  sourceStopped: { error: apiError(503, { code: "unavailable", module_code: "STUDIO-SOURCE-004" }) },
  rightMissing: { error: apiError(403, { code: "role_required" }) },
  flowStopped: { error: apiError(503, { code: "unavailable" }), target: "flow" },
  dataStopped: { error: apiError(503, { code: "unavailable", module_code: "STUDIO-DATA-001" }) },
  modelUnavailable: { error: apiError(503, { code: "llm_route_unavailable" }) },
  toolChanged: { error: apiError(409, { code: "schema_drift" }) },
  killSwitch: { error: apiError(423, { code: "killed", module_code: "STUDIO-HALT-001" }) },
  sessionExpired: { error: apiError(401, { code: "session_expired" }) },
  maintenance: { error: apiError(503, { code: "platform_halt", module_code: "STUDIO-HALT-002" }) },
  offline: { error: apiError(0) },
  network: { error: apiError(0) },
  timeout: { error: new LoadTimeoutError() },
};

function setOnline(online: boolean): void {
  vi.spyOn(navigator, "onLine", "get").mockReturnValue(online);
}

let leaveFrame: (() => void) | undefined;

/** Renders in the language the kit frame names (the console keeps none of its own). */
function renderIn(locale: Locale, element: React.ReactNode): ReturnType<typeof render> {
  leaveFrame?.();
  leaveFrame = inKitFrame({ lang: locale, theme: null });
  return render(<I18nProvider defaultLocale={locale}>{element}</I18nProvider>);
}

/** Every string leaf of a catalog node with its key. */
function leaves(node: unknown, prefix: string): [string, string][] {
  if (typeof node === "string") return [[prefix, node]];
  if (typeof node !== "object" || node === null) return [];
  return Object.entries(node).flatMap(([k, v]) => leaves(v, prefix === "" ? k : `${prefix}.${k}`));
}

afterEach(() => {
  vi.useRealTimers();
  leaveFrame?.();
  leaveFrame = undefined;
});

describe("code list", () => {
  it("maps every situation and every Studio code to a code of the kit's error table", () => {
    for (const code of Object.values(STATE_CASES)) expect(isKitCode(code)).toBe(true);
    for (const found of Object.values(STUDIO_CODES)) expect(Object.keys(STATE_CASES)).toContain(found);
    expect(kitClass(STATE_CASES.sessionExpired)).toBe("unauthenticated");
    expect(kitClass(STATE_CASES.rightMissing)).toBe("forbidden_or_not_found");
    expect(kitClass(STATE_CASES.toolChanged)).toBe("contract_mismatch");
    expect(kitClass("STUDIO-UNKNOWN-9")).toBe("internal_error");
  });

  it("recognises each of the situations from what the servers and the browser report", () => {
    for (const [expected, { error, target }] of Object.entries(SITUATIONS)) {
      setOnline(expected !== "offline");
      expect(caseOf(error, target), expected).toBe(expected);
    }
  });

  it("keeps the class of the HTTP status for every other failure", () => {
    setOnline(true);
    const tr = createTranslator("en");
    const of = (status: number): string => describeState(tr, apiError(status), { fallbackReference: "x" }).errorClass;
    expect([400, 404, 409, 429, 502, 500].map(of)).toEqual([
      "invalid_input",
      "forbidden_or_not_found",
      "conflict",
      "rate_limited",
      "upstream_unavailable",
      "internal_error",
    ]);
  });
});

describe("pattern 8 messages", () => {
  it.each(LOCALES)("gives each situation its own message in three parts with the reference (%s)", (locale) => {
    const seen = new Set<string>();
    for (const [found, { error, target }] of Object.entries(SITUATIONS)) {
      setOnline(found !== "offline");
      const { container, unmount } = renderIn(locale, <ErrorState error={error} {...(target === undefined ? {} : { target })} triggered />);
      const box = container.querySelector(".pk-error[role=alert]");
      expect(box, found).not.toBeNull();
      const parts = [...(box?.querySelectorAll(":scope > p") ?? [])].map((p) => p.getAttribute("data-pk-part"));
      expect(parts, found).toEqual(["what", "todo", "id"]);
      const what = box?.querySelector("[data-pk-part=what]")?.textContent ?? "";
      const todo = box?.querySelector("[data-pk-part=todo]")?.textContent ?? "";
      const id = box?.querySelector("[data-pk-part=id] code")?.textContent ?? "";
      expect(forbiddenPatterns(what), `${found}: ${what}`).toEqual([]);
      expect(forbiddenPatterns(todo), `${found}: ${todo}`).toEqual([]);
      expect(todo.trim(), found).not.toBe("");
      if (found !== "timeout") expect(id, found).toBe(REF);
      // network and offline are the same failure for the server; the rest differ.
      if (found !== "network") {
        expect(seen.has(what), `${found} repeats ${what}`).toBe(false);
        seen.add(what);
      }
      unmount();
    }
  });

  it("adds the consequence sentence only where the person triggered something", () => {
    setOnline(true);
    const tr = createTranslator("de");
    const error = apiError(409, { code: "conflict" });
    expect(describeState(tr, error, { fallbackReference: "x" }).consequence).toBeNull();
    expect(describeState(tr, error, { triggered: true, fallbackReference: "x" }).consequence).toBe("Es wurde nichts gespeichert.");
  });

  it("names the reason when an app catalog is refused", () => {
    setOnline(true);
    const tr = createTranslator("de");
    const error = apiError(422, { code: "catalog_signature_unknown_key" });
    expect(describeState(tr, error, { triggered: true, fallbackReference: "x" }).what).toBe(
      "Der Katalog ist mit einem Schlüssel signiert, der hier nicht eingetragen ist.",
    );
  });

  it("offers a retry as the one action when a retry can succeed", () => {
    setOnline(true);
    const retry = vi.fn();
    renderIn("en", <ErrorState error={apiError(503, { code: "unavailable" })} onRetry={retry} />);
    const todo = screen.getByRole("alert").querySelector("[data-pk-part=todo]");
    expect(todo?.querySelectorAll("button, a")).toHaveLength(1);
    screen.getByRole("button", { name: "Try again" }).click();
    expect(retry).toHaveBeenCalledOnce();
  });

  it("shows no server text, status code or key name, whatever the server sends", () => {
    setOnline(true);
    const error = apiError(500, { detail: "Traceback (most recent call last): KeyError 'app_id'", title: "Internal Server Error" });
    renderIn("en", <ErrorState error={error} />);
    const text = screen.getByRole("alert").textContent;
    expect(text).not.toMatch(/Traceback|KeyError|app_id|500|Internal Server Error/u);
  });
});

describe("pattern 7 loading", () => {
  it("appears after 0.3 s, says it is slow after 10 s and gives up after 30 s", () => {
    vi.useFakeTimers();
    renderIn("de", <LoadingState />);
    expect(screen.queryByText("Wird geladen …")).toBeNull();
    act(() => {
      vi.advanceTimersByTime(KIT_TIMING.indicatorDelayMs);
    });
    expect(screen.getByText("Wird geladen …")).toBeInTheDocument();
    expect(screen.queryByText("Das dauert länger als üblich.")).toBeNull();
    act(() => {
      vi.advanceTimersByTime(KIT_TIMING.slowAfterMs - KIT_TIMING.indicatorDelayMs);
    });
    expect(screen.getByText("Das dauert länger als üblich.")).toBeInTheDocument();
    act(() => {
      vi.advanceTimersByTime(KIT_TIMING.abortAfterMs - KIT_TIMING.slowAfterMs);
    });
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Die Daten konnten nicht geladen werden. Es wurde nichts geändert.");
    expect(screen.getByRole("button", { name: "Erneut versuchen" })).toBeInTheDocument();
    expect(alert.querySelector("[data-pk-part=id] code")?.textContent).toMatch(/^[A-Za-z0-9-]{1,64}$/u);
  });

  it("uses the kit's times", () => {
    expect(KIT_TIMING).toEqual({ indicatorDelayMs: 300, slowAfterMs: 10_000, abortAfterMs: 30_000 });
  });
});

describe("pattern 6 and the state pages", () => {
  it("shows one sentence and at most one action", () => {
    const { container } = renderIn("en", <EmptyView sentence="Apps shared with you appear here." action={<a href="/x">Go</a>} />);
    const box = container.querySelector(".pk-empty[data-pk-state=empty]");
    expect(box?.querySelectorAll("p")).toHaveLength(1);
    expect(box?.querySelectorAll("a, button")).toHaveLength(1);
    expect(box?.querySelector("svg")?.getAttribute("aria-hidden")).toBe("true");
  });

  it.each(LOCALES)("renders not found and no access with the kit texts and a reference (%s)", (locale) => {
    const { container, unmount } = renderIn(locale, <StatePage kind="not_found" reference={REF} />);
    expect(container.querySelector("h1")?.textContent).toBe(kitState(locale, "not_found.title"));
    expect(container.querySelector("[data-pk-part=id] code")?.textContent).toBe(REF);
    unmount();
    // ui/pages.yaml names the state page by this console key; it must say what the kit says.
    expect(CATALOGS[locale].adminArea.common.noAccessTitle).toBe(kitState(locale, "no_access.title"));
    const access = renderIn(locale, <StatePage kind="no_access" />);
    expect(access.container.querySelector("h1")?.textContent).toBe(kitState(locale, "no_access.title"));
    expect(access.container.textContent).toContain(kitState(locale, "no_access.text", { module: "Studio" }));
  });
});

describe("forbidden patterns on all messages", () => {
  it.each(LOCALES)("finds none in the error, case and empty texts of the console (%s)", (locale) => {
    const catalog = CATALOGS[locale];
    const texts = [...leaves(catalog.errors, "errors"), ...leaves(catalog.empty, "empty")]
      // Part 3 lines carry an id on purpose.
      .filter(([key]) => key !== "errors.supportCode" && key !== "errors.decisionId");
    const hits = texts.flatMap(([key, text]) => forbiddenPatterns(text).map((id) => `${key}: ${id}: ${text}`));
    expect(hits).toEqual([]);
  });

  it.each(LOCALES)("finds none in the kit texts the console shows (%s)", (locale) => {
    const texts = [
      ...Object.keys(kitMessages.classes).flatMap((code) => {
        const { what, todo } = kitCodeText(locale, code);
        return [what, todo];
      }),
      kitState(locale, "stopped.text", { module: "Flow" }),
      kitState(locale, "not_found.text"),
      kitPattern(locale, "loading_failed"),
      kitPattern(locale, "loading_slow"),
    ];
    expect(texts.flatMap((text) => forbiddenPatterns(text).map((id) => `${id}: ${text}`))).toEqual([]);
  });

  it("catches what it is meant to catch", () => {
    expect(forbiddenPatterns("Fehler 500")).toContain("status_code");
    expect(forbiddenPatterns("app_id fehlt")).toContain("identifier");
    expect(forbiddenPatterns("Traceback (most recent call last)")).toContain("stack_trace");
    expect(forbiddenPatterns("Code STUDIO-HALT-001")).toContain("module_code");
    expect(forbiddenPatterns("Die Daten konnten nicht geladen werden.")).toEqual([]);
    expect(forbiddenPatterns("Siehe https://example.org")).toContain("path");
    expect(forbiddenPatterns("Siehe HTTPS://example.org")).toContain("path");
    expect(forbiddenPatterns("Datei /etc/hosts")).toContain("path");
  });

  it("translates the kit's scoped case flag for engines without modifiers", () => {
    expect(jsPattern("(?i:\\bhttps?://)|x")).toBe("(?:\\b[hH][tT][tT][pP][sS]?://)|x");
    expect(jsPattern("(?i:a(b)c)d")).toBe("(?:[aA]([bB])[cC])d");
    expect(jsPattern("[a-z](?:x)\\(")).toBe("[a-z](?:x)\\(");
    expect(() => jsPattern("(?i:[a-z])")).toThrow();
    expect(() => jsPattern("(?i:\\p{L})")).toThrow();
    expect(() => jsPattern("(?s:.)")).toThrow();
    expect(() => jsPattern("(?-i:a)")).toThrow();
    for (const p of kitMessages.forbidden_patterns) {
      expect(() => new RegExp(jsPattern(p.regex), p.ignore_case ? "iu" : "u"), p.id).not.toThrow();
    }
  });
});

describe("correlation id", () => {
  it("sends one per request and shows the one the gateway answered", async () => {
    const seen: string[] = [];
    const doFetch = vi.fn((_url: RequestInfo | URL, init?: RequestInit) => {
      seen.push(new Headers(init?.headers).get(CORRELATION_HEADER) ?? "");
      return Promise.resolve(json({ code: "killed", module_code: "STUDIO-HALT-001" }, 423, { [CORRELATION_HEADER]: "abc-123" }));
    });
    const client = new ApiClient({ baseUrl: "/api/v1", csrfToken: () => "t", fetch: doFetch, newCorrelationId: () => "sent-1" });
    const error = await client.get("apps").catch((e: unknown) => e);
    expect(seen).toEqual(["sent-1"]);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).correlationId).toBe("abc-123");
    expect((error as ApiError).moduleCode).toBe("STUDIO-HALT-001");
  });

  it("keeps its own id when the network fails and drops malformed values", async () => {
    const client = new ApiClient({
      baseUrl: "/api/v1",
      csrfToken: () => "t",
      fetch: () => Promise.reject(new TypeError("offline")),
      newCorrelationId: () => "own-7",
    });
    const error = (await client.get("apps").catch((e: unknown) => e)) as ApiError;
    expect(error.correlationId).toBe("own-7");
    const bad = new ApiClient({
      baseUrl: "/api/v1",
      csrfToken: () => "t",
      fetch: () => Promise.resolve(json({ module_code: "drop table", correlation_id: "<x>" }, 500, { [CORRELATION_HEADER]: "a b" })),
      newCorrelationId: () => "own-8",
    });
    const second = (await bad.get("apps").catch((e: unknown) => e)) as ApiError;
    expect(second.correlationId).toBe("own-8");
    expect(second.moduleCode).toBeUndefined();
  });
});

const FACETS_EMPTY = { departments: [], data_sources: [], purposes: [], teams: [], tiers: [], data_classes: [] };

/** A route that never answers, as a hanging upstream does. */
const HANGING = (): Promise<Response> => new Promise<Response>(() => undefined);

/** Moves the fake clock and lets React render what the timers changed. */
function advance(ms: number): void {
  act(() => {
    vi.advanceTimersByTime(ms);
  });
}

describe("pattern 7 on the pages", () => {
  it("shows the catalog's load in the stages of pattern 7 and gives up after 30 s with a retry", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let answer = false;
    const { calls, container } = renderApp("/catalog", {
      routes: {
        "GET /api/v1/apps/facets": FACETS_EMPTY,
        "GET /api/v1/apps/catalog": () => (answer ? Promise.resolve(json(page([CATALOG_APP]))) : HANGING()),
      },
    });
    await waitFor(() => {
      expect(calls.some((c) => c.url.includes("/api/v1/apps/catalog"))).toBe(true);
    });
    const results = present(container.querySelector(".catalog__results"));
    // Nothing for the first 0.3 s.
    expect(results.querySelector(".catalog__grid")).toBeNull();
    expect(within(results as HTMLElement).queryByText(kitPattern("en", "loading"))).toBeNull();
    advance(KIT_TIMING.indicatorDelayMs);
    expect(results.querySelector(".catalog__grid")).not.toBeNull();
    expect(within(results as HTMLElement).getByText(kitPattern("en", "loading"))).toBeInTheDocument();
    expect(within(results as HTMLElement).queryByText(kitPattern("en", "loading_slow"))).toBeNull();
    advance(KIT_TIMING.slowAfterMs - KIT_TIMING.indicatorDelayMs);
    expect(within(results as HTMLElement).getByText(kitPattern("en", "loading_slow"))).toBeInTheDocument();
    advance(KIT_TIMING.abortAfterMs - KIT_TIMING.slowAfterMs);
    // The client gives the read up at the same time; let its answer land.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    const alert = within(results as HTMLElement).getByRole("alert");
    expect(alert).toHaveTextContent(kitPattern("en", "loading_failed"));
    expect(within(results as HTMLElement).getAllByRole("alert")).toHaveLength(1);
    expect(results.querySelector(".catalog__grid")).toBeNull();
    // The retry asks again and starts the stages anew.
    answer = true;
    const before = calls.filter((c) => c.url.includes("/api/v1/apps/catalog")).length;
    within(alert).getByRole("button", { name: kitPattern("en", "retry") }).click();
    expect(await screen.findByRole("article", { name: "Purchase requests" })).toBeInTheDocument();
    expect(calls.filter((c) => c.url.includes("/api/v1/apps/catalog")).length).toBeGreaterThan(before);
    expect(within(results as HTMLElement).queryByRole("alert")).toBeNull();
  });

  it("shows a table's load in the stages of pattern 7 and gives up after 30 s", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { calls, container } = renderApp("/apps", { routes: { "GET /api/v1/apps": HANGING } });
    await waitFor(() => {
      expect(calls.some((c) => c.url.split("?")[0] === "/api/v1/apps")).toBe(true);
    });
    const table = present(container.querySelector("table"));
    // Nothing for the first 0.3 s: no skeleton rows, and the status line does not say loading yet.
    expect(table.querySelectorAll(".data-table__skeleton")).toHaveLength(0);
    expect(within(container).queryByText(kitPattern("en", "loading"))).toBeNull();
    advance(KIT_TIMING.indicatorDelayMs);
    expect(table.querySelectorAll(".data-table__skeleton").length).toBeGreaterThan(0);
    expect(within(container).getByText(kitPattern("en", "loading"))).toBeInTheDocument();
    expect(within(container).queryByText(kitPattern("en", "loading_slow"))).toBeNull();
    advance(KIT_TIMING.slowAfterMs - KIT_TIMING.indicatorDelayMs);
    expect(within(container).getByText(kitPattern("en", "loading_slow"))).toBeInTheDocument();
    advance(KIT_TIMING.abortAfterMs - KIT_TIMING.slowAfterMs);
    const alert = within(table).getByRole("alert");
    expect(alert).toHaveTextContent(kitPattern("en", "loading_failed"));
    expect(within(alert).getByRole("button", { name: kitPattern("en", "retry") })).toBeInTheDocument();
    expect(table.querySelectorAll(".data-table__skeleton")).toHaveLength(0);
  });
});

describe("consequence on the pages", () => {
  it("adds the consequence sentence when sending a report fails", async () => {
    setOnline(true);
    renderWithProviders(<ReportProblemDialog open appId="app-1" innerPath="/x" onClose={() => undefined} initialCategory="suspicious" />, {
      routes: { "POST /api/v1/apps/app-1/problem-reports": json({ code: "conflict" }, 409) },
    });
    await userEvent.type(await screen.findByRole("textbox", { name: /Description/u }), "Shows other data");
    await userEvent.click(screen.getByRole("button", { name: "Send report" }));
    const alert = await screen.findByRole("alert");
    const expected = describeState(createTranslator("en"), apiError(409, { code: "conflict" }), { triggered: true, fallbackReference: "x" }).consequence;
    expect(expected).not.toBeNull();
    expect(alert.querySelector("[data-pk-part=consequence]")?.textContent).toBe(expected);
  });
});

describe("empty catalog", () => {
  it("offers one action to people who may not build, too", async () => {
    const { container } = renderApp("/catalog", {
      session: sessionWith([], 0),
      routes: { "GET /api/v1/apps/facets": FACETS_EMPTY, "GET /api/v1/apps/catalog": page([]) },
    });
    const empty = await waitFor(() => present(container.querySelector(".pk-empty[data-pk-state=empty]")));
    const actions = empty.querySelectorAll("a, button");
    expect(actions).toHaveLength(1);
    expect(actions[0]).toHaveAttribute("href", "/tasks");
  });
});

describe("kit texts with a role", () => {
  it.each(LOCALES)("never leave a gap where the role belongs (%s)", (locale) => {
    for (const code of Object.keys(kitMessages.classes)) {
      const { todo } = kitCodeText(locale, code);
      expect(todo, code).not.toMatch(/\{|\s{2}|\s[.,]/u);
    }
    // Without a role the sentence asks for a second person without naming one.
    expect(kitCodeText(locale, "PK-REVIEW-SELF").todo).not.toContain("{role}");
    expect(kitCodeText(locale, "PK-REVIEW-SELF", { role: "Reviewer" }).todo).toContain("Reviewer");
  });
});

describe("request timeout", () => {
  it("gives up a read that does not answer after the kit's abort time, with its own id", async () => {
    vi.useFakeTimers();
    let signal: AbortSignal | undefined;
    const client = new ApiClient({
      baseUrl: "/api/v1",
      csrfToken: () => "t",
      fetch: (_url, init) => {
        signal = init?.signal ?? undefined;
        return new Promise<Response>(() => undefined);
      },
      newCorrelationId: () => "own-9",
    });
    const pending = client.get("apps").catch((e: unknown) => e);
    await vi.advanceTimersByTimeAsync(KIT_TIMING.abortAfterMs);
    const error = (await pending) as ApiError;
    expect(error).toBeInstanceOf(ApiError);
    expect(error.correlationId).toBe("own-9");
    expect(signal?.aborted).toBe(true);
    expect(caseOf(error)).toBe("timeout");
  });

  it("leaves writes to run as long as they need", async () => {
    vi.useFakeTimers();
    let answer: (r: Response) => void = () => undefined;
    const client = new ApiClient({
      baseUrl: "/api/v1",
      csrfToken: () => "t",
      fetch: () => new Promise<Response>((resolve) => { answer = resolve; }),
    });
    const pending = client.post("apps", { body: {} });
    await vi.advanceTimersByTimeAsync(KIT_TIMING.abortAfterMs * 2);
    answer(json({ id: "a" }));
    await expect(pending).resolves.toEqual({ id: "a" });
  });
});
