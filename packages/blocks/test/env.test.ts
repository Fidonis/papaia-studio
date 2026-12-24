/** Filter state and voice dispatch: the parts of the app shell that several blocks share. */
import { afterEach, describe, expect, it, vi } from "vitest";

import { renderApp, sampleClient, type AppHandle, type ScreensV1 } from "../src/index.js";
import type { Env, FilterValues, VoiceTarget } from "../src/render/env.js";
import { applyFilters, namedRange, startValues } from "../src/render/filter.js";
import { translator } from "../src/render/i18n.js";
import { flush } from "./helpers.js";

const seen: Env[] = [];
vi.mock("../src/render/status.js", () => ({
  Status: ({ env }: { env: Env }) => {
    seen.push(env);
    return null;
  },
}));

const NOW = new Date(2026, 4, 20, 12);
const ROWS = [
  { name: "Ada", region: "North", n: 1, due: "2026-05-20", month: "2026-05" },
  { name: "Bo", region: "South", n: 2, due: "2026-05-01", month: "2026-04" },
  { name: "Cy", region: null, n: 3, due: null, month: null },
];
const names = (values: FilterValues): unknown[] => applyFilters(ROWS, values, NOW).rows.map((r) => r["name"]);

describe("applyFilters", () => {
  it("applies every kind of choice, all of them together", () => {
    expect(names({})).toEqual(["Ada", "Bo", "Cy"]);
    expect(names({ region: { kind: "one", value: "North" } })).toEqual(["Ada"]);
    expect(names({ n: { kind: "one", value: "2" } })).toEqual(["Bo"]);
    expect(names({ region: { kind: "many", values: ["North", "South"] } })).toEqual(["Ada", "Bo"]);
    expect(names({ region: { kind: "many", values: [] } })).toHaveLength(3);
    expect(names({ name: { kind: "search", text: " a" } })).toEqual(["Ada"]);
    expect(names({ due: { kind: "range", from: "2026-05-02" } })).toEqual(["Ada"]);
    expect(names({ due: { kind: "range", to: "2026-05-02" } })).toEqual(["Bo"]);
    expect(names({ due: { kind: "named", range: "this_month" } })).toEqual(["Ada", "Bo"]);
    expect(names({ month: { kind: "named", range: "last_7_days" } })).toEqual(["Ada"]);
    expect(names({ region: { kind: "one", value: "North" }, n: { kind: "one", value: 2 } })).toEqual([]);
  });

  it("names the fields the rows do not carry instead of hiding every row", () => {
    expect(applyFilters(ROWS, { colour: { kind: "one", value: "red" } })).toEqual({ rows: ROWS, ignored: ["colour"] });
  });

  it("named ranges follow the calendar", () => {
    expect(namedRange("today", NOW)).toEqual({ from: "2026-05-20", to: "2026-05-20" });
    expect(namedRange("last_7_days", NOW)).toEqual({ from: "2026-05-14", to: "2026-05-20" });
    expect(namedRange("last_30_days", NOW)).toEqual({ from: "2026-04-21", to: "2026-05-20" });
    expect(namedRange("this_month", NOW)).toEqual({ from: "2026-05-01", to: "2026-05-31" });
    expect(namedRange("this_quarter", NOW)).toEqual({ from: "2026-04-01", to: "2026-06-30" });
    expect(namedRange("this_year", NOW)).toEqual({ from: "2026-01-01", to: "2026-12-31" });
  });
});

const APP: ScreensV1 = {
  version: 1,
  sources: { orders: { kind: "table", table: "orders" } },
  tables: [{ name: "orders", columns: [{ name: "region", type: "text" }, { name: "due", type: "date" }, { name: "kind", type: "text" }] }],
  screens: [
    {
      id: "one",
      title: "One",
      blocks: [
        {
          id: "f",
          type: "filter",
          fields: [
            { field: "region", control: "select", default: "North" },
            { field: "due", control: "daterange", default: { from: "2026-01-01" } },
            { field: "kind", control: "multi", default: ["new"] },
          ],
        },
        { id: "s", type: "status", source: "orders", labelField: "region", valueField: "kind", rules: [{ op: "eq", value: "new", tone: "good", text: "New" }] },
      ],
    },
    { id: "two", title: "Two", blocks: [{ id: "s2", type: "status", source: "orders", labelField: "region", valueField: "kind", rules: [{ op: "eq", value: "new", tone: "good", text: "New" }] }] },
  ],
};

describe("env.filters and env.voice", () => {
  let handle: AppHandle | undefined;
  afterEach(() => {
    handle?.destroy();
    seen.length = 0;
  });
  const env = (): Env => {
    const last = seen.at(-1);
    if (last === undefined) throw new Error("nothing rendered");
    return last;
  };
  const start = async (app: ScreensV1 = APP): Promise<HTMLElement> => {
    const root = document.createElement("div");
    handle = renderApp(root, app, { client: sampleClient(app), locale: "en" });
    await flush();
    return root;
  };

  it("starts with the start values, keeps choices per screen and resets", async () => {
    const screen = APP.screens[0];
    if (screen === undefined) throw new Error("no screen");
    const initial = startValues(screen);
    expect(initial).toEqual({ region: { kind: "one", value: "North" }, due: { kind: "range", from: "2026-01-01" }, kind: { kind: "many", values: ["new"] } });
    await start();
    expect(env().filters.values).toEqual(initial);
    env().filters.set("region", undefined);
    env().filters.set("kind", { kind: "one", value: "old" });
    await flush();
    expect(env().filters.values).toEqual({ due: initial["due"], kind: { kind: "one", value: "old" } });

    expect(env().voice.dispatch({ kind: "screen", screen: "two" })).toEqual({ status: "done" });
    await flush();
    expect([env().screenId, env().filters.values]).toEqual(["two", {}]);
    env().voice.dispatch({ kind: "screen", screen: "one" });
    await flush();
    expect(env().filters.values["kind"]).toEqual({ kind: "one", value: "old" });
    env().voice.dispatch({ kind: "reset" });
    await flush();
    expect(env().filters.values).toEqual(initial);
    env().voice.dispatch({ kind: "filter", field: "region", value: { kind: "one", value: "South" } });
    await flush();
    expect(env().filters.values["region"]).toEqual({ kind: "one", value: "South" });
    // The filter of another screen: that screen is opened with the choice.
    env().voice.dispatch({ kind: "filter", screen: "two", field: "region", value: { kind: "one", value: "West" } });
    await flush();
    expect([env().screenId, env().filters.values]).toEqual(["two", { region: { kind: "one", value: "West" } }]);
    expect(env().voice.dispatch({ kind: "filter", screen: "gone", field: "region", value: { kind: "one", value: "West" } })).toEqual({ status: "no_target" });
  });

  it("reads and fills only what mounted blocks offer", async () => {
    await start();
    const { voice } = env();
    expect(voice.dispatch({ kind: "screen", screen: "gone" })).toEqual({ status: "no_target" });
    expect(voice.dispatch({ kind: "read", block: "k" })).toEqual({ status: "no_target" });
    const fill = vi.fn((column: string) => column === "name");
    const target: VoiceTarget = { read: () => "12 orders", fill };
    const remove = voice.register("k", target);
    expect(voice.dispatch({ kind: "read", block: "k" })).toEqual({ status: "done", text: "12 orders" });
    expect(voice.dispatch({ kind: "fill", block: "k", column: "name", text: "Ada" })).toEqual({ status: "done" });
    expect(voice.dispatch({ kind: "fill", block: "k", column: "n", text: "x" })).toEqual({ status: "not_possible" });
    expect(fill).toHaveBeenCalledWith("name", "Ada");
    const removeNewer = voice.register("k", { read: () => undefined });
    remove();
    expect(voice.dispatch({ kind: "read", block: "k" })).toEqual({ status: "not_possible" });
    expect(voice.dispatch({ kind: "fill", block: "k", column: "n", text: "x" })).toEqual({ status: "no_target" });
    removeNewer();
    expect(voice.dispatch({ kind: "read", block: "k" })).toEqual({ status: "no_target" });
  });

  it("shows the bars of voice and display apps, never in the editor", async () => {
    const t = translator("en");
    const shown: ScreensV1 = { ...APP, screens: APP.screens.slice(1) };
    const voice = await start({ ...APP, voice: {} });
    expect(voice.textContent).toContain(t("voice.title"));
    handle?.destroy();
    const display = await start({ ...shown, display: {} });
    expect(display.querySelector(".pb-display-bar")?.getAttribute("aria-label")).toBe(t("display.title"));
    handle?.destroy();
    const root = document.createElement("div");
    handle = renderApp(root, { ...APP, voice: {} }, { client: sampleClient(APP), locale: "en", editor: {} });
    await flush();
    expect(root.textContent).not.toContain(t("voice.title"));
  });
});
