/** Block apps on phones (ADR-0105): the navigation bar and tables as cards. The look itself is checked in browsers (tests/e2e/console/phone.spec.ts). */
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { renderApp, sampleClient, type ScreensV1 } from "../src/index.js";
import { BAR_PLACES } from "../src/render/app.js";

const names = ["Übersicht", "Aufträge", "Neuer Auftrag", "Fahrzeuge", "Kunden", "Hilfe"];

function app(count: number): ScreensV1 {
  return {
    version: 1,
    sources: { orders: { kind: "table", table: "orders" } },
    tables: [{ name: "orders", label: "Aufträge", class: "internal", columns: [{ name: "customer", type: "text", label: "Kunde" }, { name: "pallets", type: "integer", label: "Paletten" }] }],
    screens: names.slice(0, count).map((title, i) => ({
      id: `s${String(i)}`,
      title,
      blocks: i === 0 ? [{ id: "t", type: "table", source: "orders" }] : [{ id: `h${String(i)}`, type: "heading", text: title }],
    })),
  };
}

describe("block apps on phones", () => {
  let root: HTMLElement;
  beforeEach(() => {
    root = document.createElement("div");
    document.body.append(root);
  });
  afterEach(() => {
    root.remove();
  });
  const show = (count: number) => {
    const screens = app(count);
    return renderApp(root, screens, { client: sampleClient(screens, { locale: "de" }), locale: "de" });
  };
  const tick = () => new Promise((resolve) => setTimeout(resolve, 60));
  const tabs = () => [...root.querySelectorAll<HTMLButtonElement>(".pb-nav li:not(.pb-nav-rest) button")].map((b) => b.textContent.trim());

  it("has no bar for one screen and all screens in it up to five", () => {
    show(1);
    expect(root.querySelector(".pb-nav")).toBeNull();
    show(BAR_PLACES);
    expect(tabs()).toEqual(names.slice(0, BAR_PLACES));
    expect(root.querySelector(".pb-nav-more")).toBeNull();
  });

  it("keeps four screens and 'More' in the bar when there are six, without losing one", async () => {
    show(6);
    expect(tabs()).toEqual([...names.slice(0, 4), "Mehr"]);
    const more = root.querySelector<HTMLButtonElement>(".pb-nav-more");
    expect(more?.getAttribute("aria-expanded")).toBe("false");
    more?.click();
    await tick();
    expect(more?.getAttribute("aria-expanded")).toBe("true");
    const last = [...root.querySelectorAll<HTMLButtonElement>(".pb-nav-rest button")].find((b) => b.textContent.trim() === "Hilfe");
    last?.click();
    await tick();
    expect(root.querySelector(".pb-title")?.textContent).toBe("Hilfe");
    // The list closes, and "More" shows where the person is.
    expect(more?.getAttribute("aria-expanded")).toBe("false");
    expect(more?.classList.contains("pb-tab-active")).toBe(true);
    expect(root.querySelectorAll('[aria-current="page"]')).toHaveLength(1);
  });

  it("closes the list with Escape and gives the focus back to 'More'", async () => {
    show(6);
    const more = root.querySelector<HTMLButtonElement>(".pb-nav-more");
    more?.click();
    await tick();
    root.querySelector(".pb-nav-rest button")?.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
    await tick();
    expect(more?.getAttribute("aria-expanded")).toBe("false");
    expect(document.activeElement).toBe(more);
  });

  it("keeps the automatic refresh behind a button that says what is chosen", async () => {
    show(1);
    await tick();
    const more = root.querySelector<HTMLButtonElement>(".pb-data-more");
    expect(more?.getAttribute("aria-label")).toBe("Automatisch aktualisieren: aus");
    expect(more?.getAttribute("aria-expanded")).toBe("false");
    more?.click();
    await tick();
    expect(more?.getAttribute("aria-expanded")).toBe("true");
    const list = root.querySelector<HTMLSelectElement>(".pb-data-choice-open select");
    if (list === null) throw new Error("no choice");
    list.value = "300";
    list.dispatchEvent(new Event("change", { bubbles: true }));
    await tick();
    expect(more?.getAttribute("aria-label")).toBe("Automatisch aktualisieren: alle 5 Minuten");
    expect(root.querySelector(".pb-data-refresh")?.textContent.trim()).toBe("Aktualisieren");
  });

  it("marks the bar as idle on a screen without figures", async () => {
    show(2);
    await tick();
    expect(root.querySelector(".pb-data-idle")).toBeNull();
    [...root.querySelectorAll<HTMLButtonElement>(".pb-nav button")][1]?.click();
    await tick();
    expect(root.querySelector(".pb-data-bar")?.classList.contains("pb-data-idle")).toBe(true);
  });

  it("names every value of a table by its column and says explicitly that it is a table", async () => {
    show(1);
    await tick();
    const table = root.querySelector("table.pb-table-cards");
    expect(table?.getAttribute("role")).toBe("table");
    const cells = [...(table?.querySelectorAll("tbody tr:first-child > *") ?? [])];
    expect(cells.map((c) => c.getAttribute("data-label"))).toEqual(["Kunde", "Paletten"]);
    expect(cells.map((c) => c.getAttribute("role"))).toEqual(["rowheader", "cell"]);
  });

  it("sorts by the list that replaces the headings", async () => {
    show(1);
    await tick();
    const list = root.querySelector<HTMLSelectElement>(".pb-sort-list select");
    if (list === null) throw new Error("no list to sort by");
    const pallets = () => [...root.querySelectorAll('tbody [data-label="Paletten"]')].map((c) => Number(c.textContent.replace(/\./gu, "")));
    for (const [value, sign] of [["+pallets", 1], ["-pallets", -1]] as const) {
      list.value = value;
      list.dispatchEvent(new Event("change", { bubbles: true }));
      await tick();
      expect(pallets()).toEqual([...pallets()].sort((a, b) => (a - b) * sign));
    }
    expect(root.querySelector('[aria-sort="descending"]')?.textContent).toContain("Paletten");
  });
});
