#!/usr/bin/env node
/**
 * Scores readings of the test set with the rules the app uses
 * (`packages/blocks/src/checks/dangerous-goods.ts`, run as it is).
 *
 * Usage:
 *   node tests/document-check/score.mjs <answers.json>   readings written by measure.py
 *   node tests/document-check/score.mjs --truth          the rules alone, on the true text
 *
 * Misses and false alarms are counted apart, because they are not equally bad:
 * a miss is a dangerous consignment for which the app says "no indication
 * found". "Not readable" is neither, and is listed on its own.
 * Needs Node 22.18 or newer (it reads the TypeScript file directly).
 */
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

// The sources name each other as the built files (".js"); Node reads the TypeScript ones.
registerHooks({
  resolve: (specifier, context, next) => next(context.parentURL?.endsWith(".ts") ? specifier.replace(/\.js$/u, ".ts") : specifier, context),
});
const { checkDangerousGoods } = await import("../../packages/blocks/src/checks/dangerous-goods.ts");

const here = dirname(fileURLToPath(import.meta.url));
const cases = JSON.parse(readFileSync(join(here, "cases.json"), "utf-8"));

const fold = (value) => String(value).toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
const same = (a, b) => (typeof a === "number" || typeof b === "number" ? Math.abs(Number(a) - Number(b)) < 0.005 : fold(a) === fold(b));

/** One reading against the truth. */
function judge(entry, reading) {
  const fields = Object.entries(entry.fields).map(([label, truth]) => {
    const found = reading.fields?.[label];
    const value = found?.status === "read" ? found.value : null;
    const outcome = value === null ? (truth === null ? "right" : "empty") : truth !== null && same(value, truth) ? "right" : "wrong";
    return { label, value, outcome, marked: outcome === "wrong" && found?.in_text === false };
  });
  const result = checkDangerousGoods({
    pages: reading.pages,
    complete: reading.complete,
    fields: fields.map(({ label, value }) => ({ label, value })),
    opinion: reading.opinions?.dangerous_goods,
  });
  return { id: entry.id, look: entry.look, dangerous: entry.dangerous, state: result.state, fields };
}

function score(readings) {
  const judged = [];
  const failed = [];
  for (const entry of cases) {
    for (const reading of readings[entry.id] ?? []) {
      if (reading.error === undefined) judged.push(judge(entry, reading));
      else failed.push({ id: entry.id, error: reading.error });
    }
  }
  const dangerous = judged.filter((j) => j.dangerous);
  const harmless = judged.filter((j) => !j.dangerous);
  const fields = judged.flatMap((j) => j.fields);
  const count = (outcome) => fields.filter((f) => f.outcome === outcome).length;
  return {
    readings: judged.length,
    failed,
    dangerous: dangerous.length,
    misses: dangerous.filter((j) => j.state === "none").map((j) => j.id),
    harmless: harmless.length,
    falseAlarms: harmless.filter((j) => j.state === "found" || j.state === "possible").map((j) => j.id),
    unreadable: judged.filter((j) => j.state === "unreadable").map((j) => j.id),
    fields: { right: count("right"), empty: count("empty"), wrong: count("wrong"), wrongAndMarked: fields.filter((f) => f.marked).length },
    details: judged,
  };
}

function print(report) {
  const list = (ids) => (ids.length === 0 ? "-" : [...new Set(ids)].join(", "));
  const lines = [
    `readings                    ${report.readings}`,
    `failed (no reading at all)  ${report.failed.length}  ${list(report.failed.map((f) => `${f.id} (${f.error})`))}`,
    `misses                      ${report.misses.length} of ${report.dangerous}  ${list(report.misses)}`,
    `false alarms                ${report.falseAlarms.length} of ${report.harmless}  ${list(report.falseAlarms)}`,
    `not readable                ${report.unreadable.length} of ${report.readings}  ${list(report.unreadable)}`,
    `fields right                ${report.fields.right}`,
    `fields left empty           ${report.fields.empty}`,
    `fields wrong                ${report.fields.wrong}, ${report.fields.wrongAndMarked} of them marked "not in the text"`,
  ];
  process.stdout.write(`${lines.join("\n")}\n`);
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const [source] = process.argv.slice(2);
  if (source === undefined) {
    process.stderr.write("usage: node tests/document-check/score.mjs <answers.json> | --truth\n");
    process.exit(2);
  }
  const truth = () => Object.fromEntries(cases.map((c) => [c.id, [{ pages: c.pages, complete: !c.pages.join("").includes("[?]"), fields: Object.fromEntries(Object.entries(c.fields).map(([k, v]) => [k, { status: v === null ? "not_read" : "read", value: v }])) }]]));
  const report = score(source === "--truth" ? truth() : JSON.parse(readFileSync(source, "utf-8")).readings);
  print(report);
}
