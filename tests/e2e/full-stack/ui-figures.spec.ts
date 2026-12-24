/**
 * Figures over a whole app table (ADR-0096, ADR-0097) against the running
 * stack: a table of 2,500 entries, more than a block loads, is compared with
 * the figures calculated from all entries here. A key figure over a part of the
 * table, or a list without the latest entry, fails.
 *
 * The app is shared with the team and everyone sees only the own entries; the
 * author sees all. Every engine creates its own app.
 */
import { randomInt } from "node:crypto";

import { expect, type FrameLocator, type Locator, type Page, test } from "@playwright/test";

import { Api, approveInConsole, IdpAdmin, type PublishedApp, requireStack, signIn, templateFiles, USERS } from "./stack.ts";

test.describe.configure({ mode: "serial", timeout: 240_000 });

const run = `${Date.now().toString(36)}${randomInt(1296).toString(36)}`;
const TABLE = "bookings";
/** Member of `purchasing`, the app's team, and not an owner of the app. */
const COLLEAGUE = USERS.reviewer;
/** Only the oldest entries have it, so no loaded entry does. */
const OLD_AREA = "Archiv";

interface Entry {
  readonly title: string;
  readonly area: string;
  readonly amount: number;
  readonly postcode: string;
  readonly booked_on: string;
}

/** Whole cents: the expected sums are exact. */
const cents = (entry: Entry): number => Math.round(entry.amount * 100);
const sum = (entries: readonly Entry[]): number => entries.reduce((all, entry) => all + cents(entry), 0) / 100;
const euro = (value: number): string => new Intl.NumberFormat("de-DE", { style: "currency", currency: "EUR" }).format(value);
const count = (value: number): string => new Intl.NumberFormat("de-DE").format(value);
const day = (date: Date): string => `${String(date.getFullYear())}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
/** German text with ordinary spaces, as a reader sees it. */
const plain = (text: string): string => text.replace(/[\u00A0\u202F]/gu, " ").trim();

const today = new Date();
const daysAgo = (n: number): string => day(new Date(today.getFullYear(), today.getMonth(), today.getDate() - n));
/** 2,500 entries, the oldest first, twelve a day; the last ones are of today. */
const ENTRIES: readonly Entry[] = Array.from({ length: 2_500 }, (_, i) => ({
  title: `Buchung ${String(i + 1).padStart(4, "0")}`,
  area: i < 20 ? OLD_AREA : (["Nord", "Süd", "Ost"][i % 3] ?? "Nord"),
  amount: (1_000 + ((i * 7_919) % 90_000)) / 100,
  postcode: `0${String(1_000 + (i % 900))}`,
  booked_on: daysAgo(Math.floor((2_499 - i) / 12)),
}));
/** Far above everything before it: a figure without it is wrong by a multiple. */
const OUTLIER: Entry = { title: "Großauftrag", area: "Süd", amount: 5_000_000.55, postcode: "01067", booked_on: daysAgo(0) };

const SCREENS = {
  version: 1,
  sources: { bookings: { kind: "table", table: TABLE } },
  tables: [
    {
      name: TABLE,
      label: "Buchungen",
      class: "internal",
      columns: [
        { name: "title", label: "Bezeichnung", type: "text", required: true },
        { name: "area", label: "Bereich", type: "text" },
        { name: "amount", label: "Betrag", type: "decimal" },
        { name: "postcode", label: "Postleitzahl", type: "text" },
        { name: "booked_on", label: "Gebucht am", type: "date" },
      ],
    },
  ],
  formats: { amount: { kind: "currency", unit: "EUR" }, postcode: { kind: "text" } },
  screens: [
    {
      id: "main",
      title: "Buchungen",
      blocks: [
        { id: "filter", type: "filter", width: "full", fields: [{ field: "area", label: "Bereich", control: "multi" }] },
        { id: "count", type: "kpi", width: "quarter", source: "bookings", label: "Anzahl", aggregate: "count", compare: { field: "booked_on", period: "month" }, spark: { field: "booked_on", period: "month" } },
        { id: "sum", type: "kpi", width: "quarter", source: "bookings", label: "Summe", aggregate: "sum", field: "amount" },
        { id: "avg", type: "kpi", width: "quarter", source: "bookings", label: "Durchschnitt", aggregate: "avg", field: "amount" },
        { id: "max", type: "kpi", width: "quarter", source: "bookings", label: "Höchster Betrag", aggregate: "max", field: "amount" },
        { id: "by-area", type: "chart", width: "half", source: "bookings", title: "Betrag nach Bereich", chart: "bar", x: "area", y: "amount", aggregate: "sum" },
        { id: "by-month", type: "chart", width: "half", source: "bookings", title: "Buchungen nach Monat", chart: "line", x: "booked_on", dateGroup: "month", aggregate: "count" },
        { id: "list", type: "table", width: "full", source: "bookings", title: "Neueste Buchungen", pageSize: 10 },
      ],
    },
  ],
};

function manifest(slug: string): string {
  const rights = "read: true, insert: true, update: true, delete: true";
  return `apiVersion: papaia-studio/v1
kind: App
metadata:
  slug: ${slug}
  name: Buchungen
  description: Figures over a long table.
  team: purchasing
  purpose: Compare figures of a long table with its entries
  criticality: low
  report_relevant: false
  labels: [blocks]
spec:
  runtime: static
  entry: index.html
  sdk: "^0.2"
  visibility:
    reach: team
    groups: [purchasing]
  permissions:
    - {kind: store, tables: [${TABLE}]}
  store:
    tables:
      - name: ${TABLE}
        class: internal
        grants:
          - {who: {kind: owner}, ${rights}}
          - {who: {kind: group, id: purchasing}, ${rights}, rows: own}
        columns:
          - {name: title, type: text}
          - {name: area, type: text}
          - {name: amount, type: decimal}
          - {name: postcode, type: text}
          - {name: booked_on, type: date}
`;
}

let app: PublishedApp;

interface Page500 {
  readonly rows: readonly (Entry & { readonly id: string })[];
  readonly next_page_token: string | null;
}
interface Group {
  readonly keys: readonly unknown[];
  readonly rows: number;
  readonly n: number;
  readonly sum: string | number | null;
  readonly min: string | number | null;
  readonly max: string | number | null;
}
interface Answer {
  readonly groups: readonly Group[];
  readonly truncated: boolean;
  readonly total: Omit<Group, "keys">;
}

async function call<T>(api: Api, method: string, params: Record<string, unknown>): Promise<T> {
  const answer = await api.rpc(app, method, params);
  expect(answer.ok, `${method}: ${JSON.stringify(answer.error)}`).toBe(true);
  return answer.result as T;
}

const insert = (api: Api, rows: readonly Entry[]): Promise<unknown> => call(api, "store.insert", { table: TABLE, rows });

async function open(page: Page): Promise<{ readonly frame: FrameLocator; readonly block: (id: string) => Locator }> {
  await page.goto(`/a/${app.slug}`);
  const frame = page.frameLocator('iframe[name^="ty:"]');
  await settled(frame);
  return { frame, block: (id) => frame.locator(`[data-block-id="${id}"]`) };
}

async function settled(frame: FrameLocator): Promise<void> {
  await expect(frame.locator(".pb-kpi-value").first()).toBeVisible({ timeout: 30_000 });
  await expect(frame.locator(".pb-state-loading")).toHaveCount(0, { timeout: 30_000 });
  await expect(frame.locator(".pb-state-error")).toHaveCount(0);
}

const kpi = (block: Locator): Locator => block.locator(".pb-kpi-value");

/** The table behind a chart: the value of each category as shown. */
async function chartValues(chart: Locator): Promise<Record<string, string>> {
  await chart.locator("details").evaluate((details) => {
    (details as HTMLDetailsElement).open = true;
  });
  const rows = await chart.locator("table tbody tr").evaluateAll((all) => all.map((row) => [...row.querySelectorAll("th, td")].map((cell) => (cell as HTMLElement).innerText)));
  return Object.fromEntries(rows.map(([name, value]) => [plain(name ?? ""), plain(value ?? "")]));
}

function by<T extends string>(entries: readonly Entry[], key: (entry: Entry) => T): Map<T, Entry[]> {
  const groups = new Map<T, Entry[]>();
  for (const entry of entries) groups.set(key(entry), [...(groups.get(key(entry)) ?? []), entry]);
  return groups;
}

/** Everything on the page against the entries it stands for. */
async function compare(frame: FrameLocator, block: (id: string) => Locator, entries: readonly Entry[]): Promise<void> {
  await expect(kpi(block("count"))).toHaveText(count(entries.length));
  await expect(kpi(block("sum"))).toHaveText(euro(sum(entries)));
  await expect(kpi(block("avg"))).toHaveText(euro(sum(entries) / entries.length));
  await expect(kpi(block("max"))).toHaveText(euro(Math.max(...entries.map((entry) => entry.amount))));
  const areas = by(entries, (entry) => entry.area);
  await expect
    .poll(async () => chartValues(block("by-area")))
    .toEqual(Object.fromEntries([...areas].map(([area, all]) => [area, plain(euro(sum(all)))])));
  // Every month up to today has its point, also one without an entry.
  const months: string[] = [];
  const first = entries.map((entry) => entry.booked_on.slice(0, 7)).sort()[0] ?? "";
  for (let back = 0, month = day(today).slice(0, 7); month >= first; back += 1, month = day(new Date(today.getFullYear(), today.getMonth() - back, 1)).slice(0, 7)) {
    months.unshift(count(entries.filter((entry) => entry.booked_on.startsWith(month)).length));
  }
  expect(Object.values(await chartValues(block("by-month")))).toEqual(months);
  // Nothing on the page is a figure of a part.
  await expect(frame.getByText(/Unvollständig/u)).toHaveCount(0);
}

test.beforeAll(() => {
  requireStack();
});

test("the figures of 2,500 entries equal the ones calculated from all entries", async ({ browser, browserName }) => {
  const slug = `figures-${browserName.slice(0, 2)}-${run}`.slice(0, 40);
  const page = await signIn(browser, USERS.authorQ2, { locale: "de-DE", viewport: { width: 1440, height: 1000 } });
  const api = new Api(page);
  const screens = JSON.stringify(SCREENS, null, 2);
  const own: Record<string, string> = { "papaia-studio.yaml": manifest(slug), "app.screens.json": screens, "app.screens.js": `export default ${screens};\n` };
  const files = [
    ...templateFiles("block-app").filter((file) => own[file.path] === undefined),
    ...Object.entries(own).map(([path, text]) => ({ path, content_base64: Buffer.from(text, "utf8").toString("base64") })),
  ];
  const created = await api.json<{ id: string }>("POST", "/api/v1/apps", { slug, name: "Buchungen", team: "purchasing", files, via: "ui" });
  const me = await api.json<{ sub: string }>("GET", "/api/v1/me");
  await api.json("PUT", `/api/v1/apps/${created.id}/owners`, { accountable: me.sub, deputy: await new IdpAdmin().userId(USERS.authorQ3) });
  const release = await api.json<{ id: string }>("POST", `/api/v1/apps/${created.id}/releases`, { draft: "main" });
  app = { id: created.id, slug, releaseId: release.id };
  await approveInConsole(browser, COLLEAGUE, slug, created.id);

  for (let start = 0; start < 2_499; start += 500) await insert(api, ENTRIES.slice(start, Math.min(start + 500, 2_499)));
  // On its own: entries of one call are equally old.
  await insert(api, ENTRIES.slice(2_499));

  const { frame, block } = await open(page);
  await compare(frame, block, ENTRIES);
  // The month so far against the same days of the month before.
  const upTo = (month: Date): readonly Entry[] => {
    const last = new Date(month.getFullYear(), month.getMonth() + 1, 0).getDate();
    const until = day(new Date(month.getFullYear(), month.getMonth(), Math.min(today.getDate(), last)));
    return ENTRIES.filter((entry) => entry.booked_on.startsWith(until.slice(0, 7)) && entry.booked_on <= until);
  };
  const current = upTo(today).length;
  const previous = upTo(new Date(today.getFullYear(), today.getMonth() - 1, 1)).length;
  await expect(block("count")).toContainText(count(current));
  await expect(block("count")).toContainText(count(previous));

  const list = block("list");
  await expect(list.locator("tbody tr").first()).toContainText("Buchung 2500");
  await expect(list).toContainText("Neueste 2.000 von 2.500");
  // A postcode keeps its zero; an amount is one.
  await expect(list.locator("tbody tr").first()).toContainText(ENTRIES[2_499]?.postcode ?? "");
  expect(plain((await list.locator("tbody tr").first().textContent()) ?? "")).toContain(plain(euro(ENTRIES[2_499]?.amount ?? 0)));
  await page.context().close();
});

test("the next entry changes every figure at once and stands first in the list", async ({ browser }) => {
  const page = await signIn(browser, USERS.authorQ2, { locale: "de-DE", viewport: { width: 1440, height: 1000 } });
  const { frame, block } = await open(page);
  await expect(kpi(block("count"))).toHaveText(count(2_500));
  await insert(new Api(page), [OUTLIER]);
  await frame.getByRole("button", { name: "Aktualisieren", exact: true }).click();
  await compare(frame, block, [...ENTRIES, OUTLIER]);
  // Millions in a quarter of the page: the currency stays beside the amount.
  const lines = await kpi(block("sum")).evaluate((value) => value.getBoundingClientRect().height / Number.parseFloat(getComputedStyle(value).lineHeight));
  expect(Math.round(lines)).toBe(1);
  await expect(block("list").locator("tbody tr").first()).toContainText(OUTLIER.title);
  await page.context().close();
});

test("a value that only the oldest entries have can be chosen and shows them", async ({ browser }) => {
  const page = await signIn(browser, USERS.authorQ2, { locale: "de-DE", viewport: { width: 1440, height: 1000 } });
  const { frame, block } = await open(page);
  const old = ENTRIES.filter((entry) => entry.area === OLD_AREA);
  await block("filter").locator("summary").click();
  await block("filter").getByRole("checkbox", { name: OLD_AREA, exact: true }).check();
  await compare(frame, block, old);
  await expect(block("list").locator("tbody tr").first()).toContainText("Buchung 00");
  await expect(block("list")).toContainText("20 Einträge");
  await page.context().close();
});

test("the platform's own answer: totals, groups by month, refusals, and pages without a gap", async ({ browser }) => {
  const page = await signIn(browser, USERS.authorQ2);
  const api = new Api(page);
  const all = [...ENTRIES, OUTLIER];
  const { results } = await call<{ results: readonly Answer[] }>(api, "store.aggregate", {
    table: TABLE,
    time_zone: "Europe/Berlin",
    queries: [{ column: "amount" }, { column: "amount", group_by: [{ column: "booked_on", period: "month" }] }, { where: { area: { eq: OLD_AREA } } }],
  });
  const [total, months, old] = results;
  expect({ rows: total?.total.rows, n: total?.total.n }).toEqual({ rows: 2_501, n: 2_501 });
  expect([total?.total.sum, total?.total.min, total?.total.max].map(Number)).toEqual([sum(all), Math.min(...all.map((e) => e.amount)), OUTLIER.amount]);
  const expected = [...by(all, (entry) => `${entry.booked_on.slice(0, 7)}-01`)].sort(([a], [b]) => b.localeCompare(a)).map(([month, entries]) => [month, entries.length, sum(entries)]);
  expect(months?.groups.map((group) => [group.keys[0], group.rows, Number(group.sum)])).toEqual(expected);
  expect(months?.truncated).toBe(false);
  expect(old?.total.rows).toBe(20);

  for (const query of [
    { column: "title" },
    { column: "nope" },
    { column: 'amount"); drop table x; --' },
    { group_by: [{ column: "area", period: "month" }] },
    { group_by: [{ column: "area" }, { column: "title" }, { column: "postcode" }] },
    { limit: 1_001 },
  ]) {
    const refused = await api.rpc(app, "store.aggregate", { table: TABLE, queries: [query] });
    expect(refused.error?.code, JSON.stringify(query)).toBe("invalid_params");
  }
  expect((await api.rpc(app, "store.aggregate", { table: TABLE, queries: Array.from({ length: 9 }, () => ({})) })).error?.code).toBe("invalid_params");
  expect((await api.rpc(app, "store.aggregate", { table: TABLE, time_zone: "Mars/Base", queries: [{}] })).error?.code).toBe("invalid_params");

  // Pages of the newest entries, while somebody goes on saving and the last row of a page is deleted.
  const seen: string[] = [];
  let token: string | null = null;
  let deleted = 0;
  do {
    const part: Page500 = await call<Page500>(api, "store.query", { table: TABLE, newest_first: true, limit: 500, ...(token === null ? {} : { page_token: token }) });
    seen.push(...part.rows.map((row) => row.title));
    token = part.next_page_token;
    if (deleted === 0) {
      await insert(api, [{ ...OUTLIER, title: "Während des Lesens", amount: 1 }]);
      deleted = (await call<{ count: number }>(api, "store.delete", { table: TABLE, where: { title: { eq: part.rows.at(-1)?.title } } })).count;
      expect(deleted).toBe(1);
    }
  } while (token !== null);
  expect(seen[0]).toBe(OUTLIER.title);
  expect(seen).toHaveLength(2_501);
  expect(new Set(seen).size).toBe(2_501);
  await page.context().close();
});

test("a colleague gets the figures of the own entries only", async ({ browser }) => {
  const page = await signIn(browser, COLLEAGUE, { locale: "de-DE", viewport: { width: 1440, height: 1000 } });
  const api = new Api(page);
  const none = await call<{ results: readonly Answer[] }>(api, "store.aggregate", { table: TABLE, queries: [{ column: "amount", group_by: [{ column: "area" }] }] });
  expect(none.results[0]).toEqual({ groups: [], truncated: false, total: { rows: 0, n: 0, sum: null, min: null, max: null } });
  const own: readonly Entry[] = [
    { title: "Eigene 1", area: "West", amount: 10.5, postcode: "01067", booked_on: daysAgo(1) },
    { title: "Eigene 2", area: "West", amount: 19, postcode: "94032", booked_on: daysAgo(0) },
  ];
  await insert(api, own);
  const { frame, block } = await open(page);
  await compare(frame, block, own);
  await expect(block("list")).toContainText("2 Einträge");
  const mine = await call<{ results: readonly Answer[] }>(api, "store.aggregate", { table: TABLE, queries: [{ column: "amount", group_by: [{ column: "area" }], limit: 1 }] });
  expect(mine.results[0]?.groups.map((group) => group.keys)).toEqual([["West"]]);
  expect(mine.results[0]).toMatchObject({ truncated: false, total: { rows: 2 } });
  await page.context().close();
});
