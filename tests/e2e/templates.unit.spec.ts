/**
 * Node-only checks of the templates (Playwright "unit" project, no browser):
 *
 * - the calculator's expectation table (tests/expectations.csv) against the
 *   exact module the app runs (calc.js);
 * - the Christmas bingo's game rules (bingo.js): cards, lines, claims and
 *   fair draws;
 * - the summary assistant's embedded system prompt against the reviewed
 *   prompts/summary.md;
 * - the shared helper copies against templates/scripts/shared/;
 * - each template's fixtures against the SDK mock's fixture validator, and
 *   the presence of the files every template must have;
 * - the block apps' fixtures and files (they have no hand-written helpers).
 */
import { readdir, readFile, stat } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

import { expect, test } from "@playwright/test";

import { parseMockFixtures } from "../../packages/sdk/dist/mock/index.js";

const TEMPLATES_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..", "templates");
const TEMPLATES = [
  "calculator",
  "checklist",
  "christmas-bingo",
  "datev-deadlines",
  "document-search",
  "form-approval",
  "form-capture",
  "kpi-dashboard",
  "shift-checklist",
  "summary-assistant",
];
/** Templates rendered by the block runtime from app.screens.json. */
const BLOCK_TEMPLATES = ["block-app", "management-dashboard", "voice-app", "wall-display"];
const BLOCK_REQUIRED_FILES = ["papaia-studio.yaml", "app.screens.json", "index.html", "app.js", "app.css", "README.md", "fixtures/gateway.json"];
const REQUIRED_FILES = ["papaia-studio.yaml", "index.html", "app.js", "app.css", "base.css", "i18n.js", "ui.js", "README.md", "fixtures/gateway.json"];

interface CalcModule {
  readonly calculate: (input: Readonly<Record<string, string>>) => Record<string, string>;
  readonly canonicalDecimal: (text: string, language: "en" | "de") => string;
  readonly InputError: new (...args: never[]) => Error;
}

async function loadCalc(): Promise<CalcModule> {
  return (await import(pathToFileURL(join(TEMPLATES_ROOT, "calculator", "calc.js")).href)) as CalcModule;
}

/** Minimal CSV reader for the expectation table (no quoting needed: decimal numbers and ids only). */
function parseCsv(text: string): Record<string, string>[] {
  const [header, ...lines] = text.trim().split(/\r?\n/u);
  const columns = (header ?? "").split(",");
  return lines.map((line) => {
    const cells = line.split(",");
    expect(cells, `row ${line}`).toHaveLength(columns.length);
    return Object.fromEntries(columns.map((column, index) => [column, cells[index] ?? ""]));
  });
}

test.describe("calculator expectation table", () => {
  test("every row of tests/expectations.csv matches calc.js", async () => {
    const { calculate } = await loadCalc();
    const rows = parseCsv(await readFile(join(TEMPLATES_ROOT, "calculator", "tests", "expectations.csv"), "utf8"));
    expect(rows.length).toBeGreaterThanOrEqual(10);
    for (const row of rows) {
      const input = Object.fromEntries(
        Object.entries(row)
          .filter(([key]) => key.startsWith("in."))
          .map(([key, value]) => [key.slice("in.".length), value]),
      );
      const expected = Object.fromEntries(
        Object.entries(row)
          .filter(([key]) => key.startsWith("expect."))
          .map(([key, value]) => [key.slice("expect.".length), value]),
      );
      const actual = calculate(input);
      for (const [key, value] of Object.entries(expected)) {
        expect(actual[key], `case ${row["case"] ?? "?"}: ${key}`).toBe(value);
      }
    }
  });

  test("out-of-range and malformed input is rejected", async () => {
    const { calculate, InputError } = await loadCalc();
    const valid = { net_price: "1", quantity: "1", discount_percent: "0", vat_percent: "19", early_payment_percent: "0" };
    for (const [field, value] of [
      ["net_price", "1.234"],
      ["net_price", "-1"],
      ["net_price", "1000000000.01"],
      ["quantity", "1.0001"],
      ["discount_percent", "100.01"],
      ["vat_percent", "abc"],
      ["early_payment_percent", ""],
    ] as const) {
      expect(() => calculate({ ...valid, [field]: value }), `${field}=${value}`).toThrow(InputError);
    }
  });

  test("locale-formatted input is converted to the canonical form", async () => {
    const { canonicalDecimal } = await loadCalc();
    expect(canonicalDecimal("1.234,56", "de")).toBe("1234.56");
    expect(canonicalDecimal("1,234.56", "en")).toBe("1234.56");
    expect(canonicalDecimal("1 234,5", "de")).toBe("1234.5");
  });
});

interface BingoModule {
  readonly COLUMN_LETTERS: readonly string[];
  readonly FREE_INDEX: number;
  readonly LINES: readonly { line: { kind: string; index: number }; cells: readonly number[] }[];
  readonly randomBelow: (n: number, next: () => number) => number;
  readonly letterFor: (n: number) => string;
  readonly createSeed: (next?: () => number) => string;
  readonly isSeed: (seed: unknown) => boolean;
  readonly cardFromSeed: (seed: string) => number[];
  readonly completedLines: (card: readonly number[], isMarked: (n: number) => boolean) => { kind: string; index: number }[];
  readonly normaliseDraws: (rows: readonly Record<string, unknown>[]) => { seq: number; number: number }[];
  readonly drawNext: (drawn: Iterable<number>, next?: () => number) => number | null;
  readonly validateClaim: (
    card: readonly number[],
    draws: readonly { seq: number; number: number }[],
  ) => { valid: boolean; lines: { kind: string; index: number }[]; completedAt: number | null };
  readonly sanitiseNickname: (text: unknown) => string;
  readonly safeEmoji: (value: unknown) => string;
  readonly hostCode: (next?: () => number) => string;
  readonly roundName: (next?: () => number) => string;
}

async function loadBingo(): Promise<BingoModule> {
  return (await import(pathToFileURL(join(TEMPLATES_ROOT, "christmas-bingo", "bingo.js")).href)) as BingoModule;
}

/** A replayable source of 32-bit values for deterministic tests. */
function sequence(values: readonly number[]): () => number {
  let i = 0;
  return () => values[i++ % values.length] ?? 0;
}

const SEED = "c0ffee00c0ffee11c0ffee22c0ffee33";

test.describe("christmas bingo rules", () => {
  test("a card has five distinct numbers per column from its range and a free centre", async () => {
    const { cardFromSeed, createSeed, FREE_INDEX } = await loadBingo();
    for (const seed of [SEED, "00000000000000000000000000000000", ...Array.from({ length: 200 }, () => createSeed())]) {
      const card = cardFromSeed(seed);
      expect(card).toHaveLength(25);
      expect(card[FREE_INDEX]).toBe(0);
      for (let col = 0; col < 5; col += 1) {
        const numbers = [0, 1, 2, 3, 4].map((row) => card[row * 5 + col] ?? -1).filter((_, row) => row * 5 + col !== FREE_INDEX);
        expect(new Set(numbers).size, `${seed} column ${String(col)}`).toBe(numbers.length);
        for (const n of numbers) {
          expect(n).toBeGreaterThanOrEqual(col * 15 + 1);
          expect(n).toBeLessThanOrEqual(col * 15 + 15);
        }
      }
    }
  });

  test("the card depends only on the seed", async () => {
    const { cardFromSeed, createSeed, isSeed } = await loadBingo();
    expect(cardFromSeed(SEED)).toEqual(cardFromSeed(SEED));
    expect(cardFromSeed(SEED)).not.toEqual(cardFromSeed("c0ffee00c0ffee11c0ffee22c0ffee34"));
    const seed = createSeed();
    expect(isSeed(seed)).toBe(true);
    expect(isSeed("not-a-seed")).toBe(false);
    expect(() => cardFromSeed("xyz")).toThrow(TypeError);
  });

  test("there are twelve lines and the free centre counts for every line through it", async () => {
    const { LINES, completedLines, cardFromSeed } = await loadBingo();
    expect(LINES).toHaveLength(12);
    const card = cardFromSeed(SEED);
    expect(completedLines(card, () => false)).toEqual([]);
    expect(completedLines(card, () => true)).toHaveLength(12);
    // Row 3 (index 2) holds the free centre: four numbers complete it.
    const row = new Set([card[10], card[11], card[13], card[14]]);
    expect(completedLines(card, (n) => row.has(n))).toEqual([{ kind: "row", index: 2 }]);
    const column = new Set([0, 1, 2, 3, 4].map((r) => card[r * 5]));
    expect(completedLines(card, (n) => column.has(n))).toEqual([{ kind: "column", index: 0 }]);
    const diagonal = new Set([card[0], card[6], card[18], card[24]]);
    expect(completedLines(card, (n) => diagonal.has(n))).toEqual([{ kind: "diagonal", index: 0 }]);
  });

  test("a claim is valid only with a complete line of drawn numbers and reports when it was complete", async () => {
    const { cardFromSeed, validateClaim } = await loadBingo();
    const card = cardFromSeed(SEED);
    const others = Array.from({ length: 75 }, (_, i) => i + 1).filter((n) => !card.includes(n));
    const almost = [card[10] ?? 0, others[0] ?? 0, card[11] ?? 0, card[13] ?? 0];
    const draws = (numbers: readonly number[]) => numbers.map((number, i) => ({ seq: i + 1, number }));
    expect(validateClaim(card, draws(almost))).toEqual({ valid: false, lines: [], completedAt: null });
    const complete = [...almost, others[1] ?? 0, card[14] ?? 0, others[2] ?? 0];
    expect(validateClaim(card, draws(complete))).toEqual({ valid: true, lines: [{ kind: "row", index: 2 }], completedAt: 6 });
  });

  test("draw rows from the store are cleaned: order by seq, no duplicates, only 1 to 75", async () => {
    const { normaliseDraws } = await loadBingo();
    expect(
      normaliseDraws([
        { seq: 3, number: 40 },
        { seq: 1, number: 7 },
        { seq: 2, number: 7 },
        { seq: 2, number: 75 },
        { seq: 4, number: 76 },
        { seq: 5, number: 0 },
        { seq: 6, number: "12" },
        { seq: 1.5, number: 12 },
        { number: 13 },
      ]),
    ).toEqual([
      { seq: 1, number: 7 },
      { seq: 2, number: 75 },
      { seq: 3, number: 40 },
    ]);
  });

  test("drawing all 75 numbers never repeats and then stops", async () => {
    const { drawNext } = await loadBingo();
    for (let game = 0; game < 50; game += 1) {
      const drawn: number[] = [];
      for (let i = 0; i < 75; i += 1) {
        const next = drawNext(drawn);
        expect(next).not.toBeNull();
        drawn.push(next ?? 0);
      }
      expect(new Set(drawn).size).toBe(75);
      expect(Math.min(...drawn)).toBe(1);
      expect(Math.max(...drawn)).toBe(75);
      expect(drawNext(drawn)).toBeNull();
    }
  });

  test("draws are uniform: every number is equally likely to come first", async () => {
    const { drawNext } = await loadBingo();
    const counts = new Array<number>(76).fill(0);
    const rounds = 75_000;
    for (let i = 0; i < rounds; i += 1) {
      const n = drawNext([]) ?? 0;
      counts[n] = (counts[n] ?? 0) + 1;
    }
    // Chi-square with 74 degrees of freedom; the 99.99 % quantile is about 128.
    const expected = rounds / 75;
    const chi2 = counts.slice(1).reduce((sum, observed) => sum + (observed - expected) ** 2 / expected, 0);
    expect(chi2).toBeLessThan(128);
  });

  test("random reduction has no modulo bias: values from the incomplete last bucket are rejected", async () => {
    const { randomBelow } = await loadBingo();
    // 2^32 is not a multiple of 3: the top value lies in the incomplete bucket and is drawn again.
    expect(randomBelow(3, sequence([0xffffffff, 4]))).toBe(1);
    expect(randomBelow(1, sequence([123]))).toBe(0);
    expect(() => randomBelow(0, sequence([1]))).toThrow(RangeError);
    const { drawNext } = await loadBingo();
    // Only 71 numbers are left: a deterministic source picks among exactly those.
    expect(drawNext([1, 2, 3, 4], sequence([0]))).toBe(5);
    expect(drawNext([1, 2, 3, 4], sequence([70]))).toBe(75);
  });

  test("nicknames, emoji, host codes and round names are safe to store and show", async () => {
    const { sanitiseNickname, safeEmoji, hostCode, roundName, letterFor } = await loadBingo();
    expect(sanitiseNickname("  Rudi   Rentier ")).toBe("Rudi Rentier");
    expect(sanitiseNickname("Keks\u0000monster\u202e")).toBe("Keksmonster");
    expect(sanitiseNickname("x".repeat(40))).toHaveLength(24);
    expect(sanitiseNickname(42)).toBe("");
    expect(safeEmoji("🦌")).toBe("🦌");
    expect(safeEmoji("<img>")).toBe("⭐");
    expect(hostCode(sequence([42]))).toBe("000042");
    expect(hostCode()).toMatch(/^\d{6}$/u);
    expect(roundName(sequence([0, 0]))).toBe("Lebkuchen 2");
    expect([1, 15, 16, 31, 46, 61, 75].map(letterFor)).toEqual(["B", "B", "I", "N", "G", "O", "O"]);
  });
});

test("the summary prompt embedded in prompt.js equals the reviewed prompts/summary.md", async () => {
  const reviewed = await readFile(join(TEMPLATES_ROOT, "summary-assistant", "prompts", "summary.md"), "utf8");
  const { SYSTEM_PROMPT } = (await import(pathToFileURL(join(TEMPLATES_ROOT, "summary-assistant", "prompt.js")).href)) as {
    SYSTEM_PROMPT: string;
  };
  expect(SYSTEM_PROMPT).toBe(reviewed);
});

test("shared helper copies match templates/scripts/shared", async () => {
  const sharedDir = join(TEMPLATES_ROOT, "scripts", "shared");
  for (const file of await readdir(sharedDir)) {
    const expected = await readFile(join(sharedDir, file), "utf8");
    for (const name of TEMPLATES) {
      expect(await readFile(join(TEMPLATES_ROOT, name, file), "utf8"), `${name}/${file}`).toBe(expected);
    }
  }
});

test("the template list matches the directories with a manifest", async () => {
  const entries = await readdir(TEMPLATES_ROOT, { withFileTypes: true });
  const found: string[] = [];
  for (const entry of entries) {
    if (entry.isDirectory() && (await stat(join(TEMPLATES_ROOT, entry.name, "papaia-studio.yaml")).catch(() => null)) !== null) {
      found.push(entry.name);
    }
  }
  expect(found.sort()).toEqual([...TEMPLATES, ...BLOCK_TEMPLATES].sort());
});

for (const name of BLOCK_TEMPLATES) {
  test(`${name}: block app files exist and fixtures are valid mock fixtures`, async () => {
    for (const file of BLOCK_REQUIRED_FILES) {
      const info = await stat(join(TEMPLATES_ROOT, name, file)).catch(() => null);
      expect(info?.isFile(), `${name}/${file}`).toBe(true);
    }
    const fixtures = parseMockFixtures(JSON.parse(await readFile(join(TEMPLATES_ROOT, name, "fixtures", "gateway.json"), "utf8")));
    expect(fixtures.app?.slug).toBe(name);
    expect(Array.isArray(fixtures.scopes)).toBe(true);
    const html = await readFile(join(TEMPLATES_ROOT, name, "index.html"), "utf8");
    expect(html).toContain('<script type="module" src="app.js"></script>');
    expect(html).not.toMatch(/https?:\/\//u);
  });
}

for (const name of TEMPLATES) {
  test(`${name}: required files exist and fixtures are valid mock fixtures`, async () => {
    for (const file of REQUIRED_FILES) {
      const info = await stat(join(TEMPLATES_ROOT, name, file)).catch(() => null);
      expect(info?.isFile(), `${name}/${file}`).toBe(true);
    }
    const fixtures = parseMockFixtures(JSON.parse(await readFile(join(TEMPLATES_ROOT, name, "fixtures", "gateway.json"), "utf8")));
    expect(fixtures.user?.locale).toMatch(/^(en|de)(-[A-Z]{2})?$/u);
    expect(fixtures.app?.slug).toBe(name);
    // Every template declares its scopes so the mock enforces the manifest like the gateway.
    expect(Array.isArray(fixtures.scopes)).toBe(true);

    const manifest = await readFile(join(TEMPLATES_ROOT, name, "papaia-studio.yaml"), "utf8");
    expect(manifest).toContain(`slug: ${name}`);
    const html = await readFile(join(TEMPLATES_ROOT, name, "index.html"), "utf8");
    expect(html).toMatch(/<html lang="en">/u);
    expect(html).toContain('<script type="module" src="app.js"></script>');
    expect(html).not.toMatch(/https?:\/\//u);
  });
}
