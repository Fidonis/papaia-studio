/**
 * `studio.data.metric`: a metric version of papaia Data, read by the gateway
 * with the viewing person's identity (S-16). The app names the binding; the
 * gateway decides whether the release binds it and Data decides the rows.
 */
import { afterEach, describe, expect, it } from "vitest";

import { validateParams } from "../src/bridge/index.js";
import { BridgeError, PapaiaStudioError, ValidationError, type DataMetricRequest } from "../src/index.js";
import { harness, type Harness } from "./helpers.js";

let h: Harness | undefined;

afterEach(() => {
  h?.close();
  h = undefined;
});

const BINDING: DataMetricRequest = {
  metric: { id: "auftragswert", version: 3 },
  dimensions: ["region"],
  filters: [{ field: "jahr", op: "eq", value: 2026, viewer_changeable: false }],
};

const WIRE = {
  metric: { id: "auftragswert", version: 3, title: "Auftragswert", status: "ungeprueft" },
  dataset: { id: "auftraege", version: 2 },
  data_class: "internal",
  as_of: "2026-11-23T08:15:00.000Z",
  columns: [
    { name: "region", role: "dimension" },
    { name: "value", role: "measure", aggregate: "sum", unit: "EUR" },
  ],
  rows: [["Süd", "120.50"]],
  evidence_url: "https://data.example.com/metrics/auftragswert/versions/3",
  latest_version: 4,
  notices: ["ungeprueft", "neue_version"],
  export: false,
};

describe("data.metric", () => {
  it("forwards exactly the binding and maps the answer", async () => {
    h = harness({ fixtures: { metrics: { "auftragswert@3": { result: WIRE } } } });
    const result = await h.client.data.metric(BINDING);
    expect(h.transport.calls.map((c) => [c.method, c.params])).toEqual([
      ["data.metric", { metric: { id: "auftragswert", version: 3 }, dimensions: ["region"], filters: BINDING.filters }],
    ]);
    expect(result).toEqual({
      metric: { id: "auftragswert", version: 3, title: "Auftragswert", status: "ungeprueft" },
      dataset: { id: "auftraege", version: 2 },
      dataClass: "internal",
      asOf: "2026-11-23T08:15:00.000Z",
      columns: WIRE.columns,
      rows: [{ region: "Süd", value: "120.50" }],
      evidenceUrl: "https://data.example.com/metrics/auftragswert/versions/3",
      latestVersion: 4,
      notices: ["ungeprueft", "neue_version"],
      exportAllowed: false,
    });
  });

  it("sends empty dimensions and filters when the binding has none", async () => {
    const single = { ...WIRE, columns: [{ name: "value", role: "measure" }], rows: [["7"]] };
    h = harness({ fixtures: { metrics: { "auftragswert@3": { result: single } } } });
    const result = await h.client.data.metric({ metric: { id: "auftragswert", version: 3 } });
    expect(h.transport.calls[0]?.params).toEqual({ metric: { id: "auftragswert", version: 3 }, dimensions: [], filters: [] });
    expect(result.rows).toEqual([{ value: "7" }]);
  });

  it("passes refusals on with their message key", async () => {
    const error = { code: "conflict", message_key: "gateway.data_withdrawn" };
    h = harness({ fixtures: { metrics: { "auftragswert@3": { error } } } });
    const failure = await h.client.data.metric(BINDING).catch((e: unknown) => e);
    expect(failure).toBeInstanceOf(PapaiaStudioError);
    expect((failure as PapaiaStudioError).messageKey).toBe("gateway.data_withdrawn");
  });

  it("refuses a malformed answer instead of showing it", async () => {
    h = harness({ fixtures: { metrics: { "auftragswert@3": { result: { ...WIRE, rows: [["Süd"]] } } } } });
    await expect(h.client.data.metric(BINDING)).rejects.toBeInstanceOf(BridgeError);
  });

  it("refuses an invalid binding in the app before anything is sent", async () => {
    h = harness({ fixtures: { metrics: { "auftragswert@3": { result: WIRE } } } });
    const bad = { metric: { id: "auftragswert", version: 0 } } as DataMetricRequest;
    await expect(h.client.data.metric(bad)).rejects.toBeInstanceOf(ValidationError);
    expect(h.transport.calls).toHaveLength(0);
  });

  it("is validated by the bridge", () => {
    const params = { metric: { id: "auftragswert", version: 3 }, dimensions: ["region"], filters: BINDING.filters };
    expect(validateParams("data.metric", params, 4096)).toBe(true);
    expect(validateParams("data.metric", { ...params, rows: [] }, 4096)).toBe(false);
    expect(validateParams("data.metric", { ...params, metric: { id: "a", version: 1.5 } }, 4096)).toBe(false);
    expect(validateParams("data.metric", { ...params, metric: { id: "", version: 1 } }, 4096)).toBe(false);
    expect(validateParams("data.metric", { ...params, metric: { id: "a", version: 1, extra: 1 } }, 4096)).toBe(false);
    expect(validateParams("data.metric", { ...params, dimensions: "region" }, 4096)).toBe(false);
    expect(validateParams("data.metric", { ...params, filters: [{ field: "jahr", op: "like", viewer_changeable: false }] }, 4096)).toBe(false);
  });
});
