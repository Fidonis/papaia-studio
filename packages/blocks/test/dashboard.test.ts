/**
 * Dashboard runtime for Data metrics (S-16, STU-17, STU-18): figures come from
 * `studio.data.metric` with the viewer's identity, every block says how fresh
 * they are, and failures show a state instead of old or invented values.
 */
import type { DataMetricRequest, DataMetricResult, StudioClient } from "@papaia-studio/sdk";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { renderApp, type AppHandle } from "../src/render/app.js";
import { sampleClient } from "../src/sample.js";
import type { ScreensV1 } from "../src/types.js";
import { flush } from "./helpers.js";

let root: HTMLElement;
let handle: AppHandle | undefined;

beforeEach(() => {
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
  root = document.createElement("div");
  document.body.replaceChildren(root);
});

afterEach(() => {
  handle?.destroy();
  handle = undefined;
  vi.useRealTimers();
});

const screens: ScreensV1 = {
  version: 1,
  sources: {
    m1: { kind: "data", metric: { id: "auftragswert", version: 3 }, dimensions: ["region"] },
    m2: { kind: "data", metric: { id: "auftragswert", version: 3 } },
  },
  screens: [
    {
      id: "main",
      title: "Auftragswert",
      blocks: [
        { id: "c", type: "chart", source: "m1", title: "Nach Region", chart: "bar", x: "region" },
        { id: "k", type: "kpi", source: "m2", label: "Gesamt" },
        { id: "t", type: "table", source: "m1", title: "Tabelle", export: true },
      ],
    },
  ],
};

function result(changes: Partial<DataMetricResult> = {}, rows?: Record<string, string>[]): DataMetricResult {
  return {
    metric: { id: "auftragswert", version: 3, title: "Auftragswert", status: "geprueft" },
    dataset: { id: "auftraege", version: 2 },
    dataClass: "internal",
    asOf: "2026-11-23T08:15:00.000Z",
    columns: [
      { name: "region", role: "dimension" },
      { name: "value", role: "measure", aggregate: "sum", unit: "EUR" },
    ],
    rows: rows ?? [
      { region: "Süd", value: "120.50" },
      { region: "West", value: "79.50" },
    ],
    evidenceUrl: "https://data.example.com/metrics/auftragswert/versions/3",
    latestVersion: 3,
    notices: [],
    exportAllowed: true,
    ...changes,
  };
}

type Answer = (request: DataMetricRequest) => Promise<DataMetricResult>;

async function mount(answer: Answer): Promise<{ client: StudioClient; metric: ReturnType<typeof vi.fn<Answer>> }> {
  const client = sampleClient(screens);
  const metric = vi.fn<Answer>(answer);
  vi.spyOn(client.data, "metric").mockImplementation(metric);
  handle = renderApp(root, screens, { client, locale: "de" });
  await flush();
  return { client, metric };
}

function block(id: string): HTMLElement {
  const element = root.querySelector<HTMLElement>(`[data-block-id="${id}"]`);
  if (element === null) throw new Error(`block ${id} not rendered`);
  return element;
}

function button(scope: ParentNode, text: string): HTMLButtonElement {
  const found = [...scope.querySelectorAll("button")].find((b) => b.textContent.trim() === text);
  if (found === undefined) throw new Error(`no button "${text}"`);
  return found;
}

function refusal(code: string, messageKey: string): Error {
  return Object.assign(new Error(code), { code, messageKey });
}

describe("dashboard on Data metrics", () => {
  it("reads every block with its binding and shows the figures", async () => {
    const { metric } = await mount(() => Promise.resolve(result()));
    const asked = metric.mock.calls.map(([request]) => request);
    expect(asked).toContainEqual({ metric: { id: "auftragswert", version: 3 }, dimensions: ["region"], filters: [] });
    expect(asked).toContainEqual({ metric: { id: "auftragswert", version: 3 }, dimensions: [], filters: [] });
    // Chart and table share one binding: one query per binding and load.
    expect(metric).toHaveBeenCalledTimes(2);
    expect(block("k").querySelector(".pb-kpi-value")?.textContent).toBe("200\u00a0EUR");
    expect([...block("c").querySelectorAll("tbody th")].map((th) => th.textContent)).toEqual(["Süd", "West"]);
    expect([...block("c").querySelectorAll("tbody td")].map((td) => td.textContent)).toEqual(["120,5", "79,5"]);
  });

  it("shows time, data class and the review status of each block", async () => {
    await mount(() => Promise.resolve(result({ metric: { id: "auftragswert", version: 3, title: "Auftragswert", status: "ungeprueft" }, notices: ["ungeprueft"] })));
    for (const id of ["c", "k", "t"]) {
      const meta = block(id).querySelector(".pb-data-meta");
      expect(meta?.textContent).toMatch(/Stand: 23\.11\.2026, \d{2}:\d{2}/u);
      expect(meta?.textContent).toContain("Datenklasse: Intern");
      expect(block(id).querySelector(".pb-badge")?.textContent).toBe("ungeprüft");
      expect(block(id).textContent).toContain("Diese Kennzahl hat noch niemand geprüft. Die Zahlen können sich ändern.");
    }
  });

  it("a reviewed metric has no badge, and the evidence opens in Data", async () => {
    const { client } = await mount(() => Promise.resolve(result()));
    expect(block("k").querySelector(".pb-badge")).toBeNull();
    const open = vi.spyOn(client.ui, "openLink").mockResolvedValue(true);
    button(block("k"), "So wurde gerechnet").click();
    expect(open).toHaveBeenCalledWith("https://data.example.com/metrics/auftragswert/versions/3");
  });

  it("refresh loads every block again with the new state", async () => {
    let state = result();
    const { metric } = await mount(() => Promise.resolve(state));
    state = result({ asOf: "2026-11-24T08:15:00.000Z" }, [{ region: "Süd", value: "300" }]);
    button(root, "Aktualisieren").click();
    await flush();
    expect(metric).toHaveBeenCalledTimes(4);
    expect(block("k").querySelector(".pb-kpi-value")?.textContent).toBe("300\u00a0EUR");
    expect(block("c").querySelector(".pb-data-meta")?.textContent).toContain("24.11.2026");
  });

  it("refreshes by itself in the chosen interval, off by default, at least a minute", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    const { metric } = await mount(() => Promise.resolve(result()));
    const select = root.querySelector<HTMLSelectElement>("select.pb-data-auto");
    expect(select?.value).toBe("0");
    expect([...(select?.options ?? [])].map((o) => o.value)).toEqual(["0", "60", "300", "900"]);
    vi.advanceTimersByTime(3_600_000);
    await flush();
    expect(metric).toHaveBeenCalledTimes(2);
    if (select === null) throw new Error("no interval select");
    select.value = "60";
    select.dispatchEvent(new Event("change", { bubbles: true }));
    await flush();
    vi.advanceTimersByTime(59_000);
    await flush();
    expect(metric).toHaveBeenCalledTimes(2);
    vi.advanceTimersByTime(1_000);
    await flush();
    expect(metric).toHaveBeenCalledTimes(4);
  });

  it("offers a newer version of the metric with a way to look at it", async () => {
    const { client } = await mount(() => Promise.resolve(result({ latestVersion: 4, notices: ["neue_version"] })));
    expect(block("k").textContent).toContain("Neue Version verfügbar");
    // The figures stay on the bound version.
    expect(block("k").querySelector(".pb-kpi-value")?.textContent).toBe("200\u00a0EUR");
    const open = vi.spyOn(client.ui, "openLink").mockResolvedValue(true);
    button(block("k"), "Ansehen").click();
    expect(open).toHaveBeenCalledWith("https://data.example.com/metrics/auftragswert/versions/4");
  });

  it("a withdrawn version shows a notice instead of values and no technical text", async () => {
    await mount(() => Promise.reject(refusal("conflict", "gateway.data_withdrawn")));
    const alert = block("k").querySelector("[role=alert]");
    expect(alert?.textContent).toContain("Diese Version der Kennzahl wurde zurückgezogen. Es werden keine Werte angezeigt.");
    expect(alert?.textContent).not.toMatch(/conflict|409|gateway/u);
    expect(block("k").querySelector(".pb-kpi-value")).toBeNull();
    expect(block("k").querySelector("button")).toBeNull();
  });

  it("Data refusing the person shows that Data gives no values to see", async () => {
    await mount(() => Promise.reject(refusal("downstream_denied", "gateway.data_refused")));
    expect(block("c").querySelector("[role=alert]")?.textContent).toContain("Für diese Kennzahl liefert Data keine Werte, die Sie sehen dürfen.");
    expect(block("c").querySelector("table")).toBeNull();
  });

  it("Data not reachable: a state per block with retry and no old values", async () => {
    let down = false;
    const { metric } = await mount(() => (down ? Promise.reject(refusal("unavailable", "gateway.data_unavailable")) : Promise.resolve(result())));
    expect(block("k").querySelector(".pb-kpi-value")?.textContent).toBe("200\u00a0EUR");
    down = true;
    button(root, "Aktualisieren").click();
    await flush();
    for (const id of ["c", "k", "t"]) {
      expect(block(id).querySelector("[role=alert]")?.textContent).toContain("Data ist gerade nicht erreichbar. Es werden keine Werte angezeigt.");
      expect(block(id).textContent).not.toContain("120");
      expect(block(id).textContent).not.toContain("200");
    }
    down = false;
    button(block("k"), "Erneut versuchen").click();
    await flush();
    expect(block("k").querySelector(".pb-kpi-value")?.textContent).toBe("200\u00a0EUR");
    expect(metric.mock.calls.length).toBeGreaterThan(4);
  });

  it("a selection Data cannot deliver has its own state, without another try", async () => {
    for (const error of [refusal("invalid_params", "gateway.data_selection"), refusal("invalid_params", "gateway.invalid_params")]) {
      await mount(() => Promise.reject(error));
      for (const id of ["c", "k", "t"]) {
        const alert = block(id).querySelector("[role=alert]");
        expect(alert?.textContent.trim()).toBe("Data kann diese Auswertung so nicht liefern, zum Beispiel weil sie zu viele Gruppen hat. Bitte die verantwortliche Person der App informieren.");
        expect(alert?.querySelector("button")).toBeNull();
        expect(block(id).textContent).not.toContain("erreichbar");
      }
      handle?.destroy();
    }
  });

  it("a transport failure also counts as Data not reachable", async () => {
    await mount(() => Promise.reject(refusal("timeout", "error.timeout")));
    expect(block("k").querySelector("[role=alert]")?.textContent).toContain("Data ist gerade nicht erreichbar.");
    expect(button(block("k"), "Erneut versuchen")).toBeDefined();
  });

  it("export of data above Data's export limit is refused with a hint", async () => {
    const { client } = await mount(() => Promise.resolve(result({ dataClass: "confidential", exportAllowed: false })));
    const create = vi.spyOn(client.export, "create");
    button(block("t"), "Als CSV herunterladen").click();
    await flush();
    expect(create).not.toHaveBeenCalled();
    expect(block("t").textContent).toContain("Diese Daten dürfen nicht exportiert werden. Es wurde nichts ausgeführt.");
  });

  it("the gateway's export refusal shows the same hint", async () => {
    const { client } = await mount(() => Promise.resolve(result()));
    vi.spyOn(client.export, "create").mockRejectedValue(refusal("forbidden_or_not_found", "gateway.data_export_refused"));
    button(block("t"), "Als CSV herunterladen").click();
    await flush();
    expect(block("t").textContent).toContain("Diese Daten dürfen nicht exportiert werden. Es wurde nichts ausgeführt.");
  });

  it("the builder preview reads no figures and offers no refresh", async () => {
    const client = sampleClient(screens);
    const metric = vi.spyOn(client.data, "metric");
    handle = renderApp(root, screens, { client, locale: "de", editor: {} });
    await flush();
    expect(metric).toHaveBeenCalled();
    expect(block("k").textContent).toContain("Die Zahlen kommen aus Data");
    expect([...root.querySelectorAll("button")].some((b) => b.textContent.trim() === "Aktualisieren")).toBe(false);
  });
});
