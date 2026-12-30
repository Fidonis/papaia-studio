#!/usr/bin/env node
/**
 * Scores readings of the test set with the rules the app uses
 * (`packages/blocks/src/checks`, run as they are).
 *
 * Usage:
 *   node tests/document-check/score.mjs <answers.json>   readings written by measure.py
 *   node tests/document-check/score.mjs --truth          the rules alone, on the true text
 *
 * Misses and false alarms are counted apart, because they are not equally bad:
 * a miss is a dangerous consignment for which the app says "no indication
 * found". "Not readable" is neither, and is listed on its own. Waste papers are
 * judged by the check for hazardous waste, laboratory reports by the made-up
 * limits of `limits.json`: there the worst mistake is a good result that is wrong.
 *
 * Reading mistakes that matter most are counted apart: asterisks of waste codes
 * that were lost or added, and digits that were misread in waste codes, UN
 * numbers and number fields.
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
const checks = "../../packages/blocks/src/checks";
const { checkDangerousGoods } = await import(`${checks}/dangerous-goods.ts`);
const { checkHazardousWaste } = await import(`${checks}/hazardous-waste.ts`);
const { judge: judgeLimits } = await import(`${checks}/limits.ts`);

const here = dirname(fileURLToPath(import.meta.url));
// Acceptance reports show the routes in the suite test overlay; their limits are not those of limits.json.
const cases = JSON.parse(readFileSync(join(here, "cases.json"), "utf-8")).filter((c) => c.kind !== "acceptance");

const limits = JSON.parse(readFileSync(join(here, "limits.json"), "utf-8"));

const fold = (value) => String(value).toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
const same = (a, b) => (typeof a === "number" || typeof b === "number" ? Math.abs(Number(a) - Number(b)) < 0.005 : fold(a) === fold(b));

/** Waste codes ("17 06 05*") and UN numbers of a text, in order. */
function codesOf(pages) {
  const text = pages.join("\n");
  const waste = [...text.matchAll(/(^|[^\w.,])(\d\d)[ .]?(\d\d)[ .]?(\d\d)(?![\w]|[.,]\d)(\s?[*＊∗])?/gmu)].map((m) => ({ digits: m[2] + m[3] + m[4], star: m[5] !== undefined }));
  const un = [...text.matchAll(/\bUN\D{0,8}(\d{4})(?!\d)/gu)].map((m) => m[1]);
  return { waste, un };
}

const apart = (a, b) => (a.length === b.length ? [...a].filter((c, i) => c !== b[i]).length : Infinity);

/**
 * What happened to each code of the paper. A code counts as misread when the
 * reading holds one that differs in one or two digits and stands nowhere on the
 * paper; else it is missing.
 */
function compareCodes(entry, pages) {
  // A paper without waste codes has none to lose: other numbers there are no codes.
  const truth = codesOf(entry.pages);
  const found = codesOf(pages);
  const report = { codes: 0, starred: 0, lost: [], added: [], misread: [], missing: [] };
  const left = entry.kind === "note" ? [] : [...found.waste];
  const real = new Set(truth.waste.map((c) => c.digits));
  const take = (test) => {
    const index = left.findIndex(test);
    return index < 0 ? undefined : left.splice(index, 1)[0];
  };
  for (const code of entry.kind === "note" ? [] : truth.waste) {
    report.codes += 1;
    if (code.star) report.starred += 1;
    const same = take((c) => c.digits === code.digits && c.star === code.star) ?? take((c) => c.digits === code.digits);
    const near = same ?? take((c) => !real.has(c.digits) && apart(c.digits, code.digits) <= 2);
    if (near === undefined) report.missing.push(code.digits);
    else {
      if (near !== same) report.misread.push(`${code.digits} as ${near.digits}`);
      if (code.star && !near.star) report.lost.push(code.digits);
      if (!code.star && near.star) report.added.push(code.digits);
    }
  }
  const numbers = new Set(truth.un);
  for (const number of numbers) {
    report.codes += 1;
    if (found.un.includes(number)) continue;
    const near = found.un.find((n) => !numbers.has(n) && apart(n, number) <= 2);
    if (near === undefined) report.missing.push(number);
    else report.misread.push(`${number} as ${near}`);
  }
  return report;
}

/** The traffic light of a laboratory report on what was read, before anybody corrects it. */
function lightOf(fields) {
  const value = (name) => fields.find((f) => f.label === name)?.value ?? null;
  const unsure = (name) => fields.some((f) => (f.label === name || f.label === `${name}_unit`) && f.unsure);
  const values = Object.fromEntries(limits.map((rule) => [rule.field, { value: value(rule.field), unit: value(`${rule.field}_unit`) ?? undefined, unsure: unsure(rule.field) }]));
  return judgeLimits(limits, values).state;
}

/** One reading against the truth. */
function judge(entry, reading) {
  const fields = Object.entries(entry.fields).map(([label, truth]) => {
    const found = reading.fields?.[label];
    const value = found?.status === "read" ? found.value : null;
    const outcome = value === null ? (truth === null ? "right" : "empty") : truth !== null && same(value, truth) ? "right" : "wrong";
    const misread = outcome === "wrong" && typeof truth === "number" && apart(fold(value), fold(truth)) <= 2;
    const lost = label === "waste_code" && String(truth).endsWith("*") && value !== null && !String(value).includes("*");
    return { label, value, outcome, misread, lost, unsure: found?.in_text === false, marked: outcome === "wrong" && found?.in_text === false };
  });
  const about = { id: entry.id, kind: entry.kind, look: entry.look, fields, codes: compareCodes(entry, reading.pages) };
  if (entry.kind === "lab") return { ...about, light: entry.light, state: lightOf(fields) };
  const [check, name] = entry.kind === "waste" ? [checkHazardousWaste, "hazardous_waste"] : [checkDangerousGoods, "dangerous_goods"];
  const { state } = check({
    pages: reading.pages,
    complete: reading.complete,
    fields: fields.map(({ label, value }) => ({ label, value })),
    opinion: reading.opinions?.[name],
  });
  return { ...about, dangerous: entry.dangerous, state };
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
  const fields = judged.flatMap((j) => j.fields.map((f) => ({ ...f, id: j.id })));
  const count = (outcome) => fields.filter((f) => f.outcome === outcome).length;
  const codes = (key) => judged.flatMap((j) => j.codes[key].map((what) => `${j.id} (${what})`));
  const sum = (key) => judged.reduce((n, j) => n + j.codes[key], 0);
  return {
    readings: judged.length,
    failed,
    note: checked(judged.filter((j) => j.kind === "note")),
    waste: checked(judged.filter((j) => j.kind === "waste")),
    lab: lights(judged.filter((j) => j.kind === "lab")),
    asterisks: { all: sum("starred"), lost: codes("lost"), added: codes("added"), lostInField: fields.filter((f) => f.lost).map((f) => f.id) },
    digits: { codes: sum("codes"), misread: codes("misread"), missing: codes("missing"), fields: fields.filter((f) => f.misread).map((f) => `${f.id} (${f.label})`) },
    fields: { right: count("right"), empty: count("empty"), wrong: count("wrong"), wrongAndMarked: fields.filter((f) => f.marked).length },
    details: judged,
  };
}

/** Misses and false alarms of one check. */
function checked(judged) {
  const dangerous = judged.filter((j) => j.dangerous);
  const harmless = judged.filter((j) => !j.dangerous);
  return {
    readings: judged.length,
    dangerous: dangerous.length,
    misses: dangerous.filter((j) => j.state === "none").map((j) => j.id),
    harmless: harmless.length,
    falseAlarms: harmless.filter((j) => j.state === "found" || j.state === "possible").map((j) => j.id),
    unreadable: judged.filter((j) => j.state === "unreadable").map((j) => j.id),
  };
}

/** Results of the made-up limits: a wrong "good" is worse than any other difference. */
function lights(judged) {
  const other = judged.filter((j) => j.state !== j.light);
  const text = (j) => `${j.id} (${j.state} instead of ${j.light})`;
  return { readings: judged.length, wrongGood: other.filter((j) => j.state === "good").map(text), other: other.filter((j) => j.state !== "good").map(text) };
}

function print(report) {
  const list = (ids) => (ids.length === 0 ? "-" : [...new Set(ids)].join(", "));
  const line = (name, value, ids) => `  ${name.padEnd(26)}${value}${ids === undefined ? "" : `  ${list(ids)}`}`;
  const check = (title, r) => [
    title,
    line("misses", `${r.misses.length} of ${r.dangerous}`, r.misses),
    line("false alarms", `${r.falseAlarms.length} of ${r.harmless}`, r.falseAlarms),
    line("not readable", `${r.unreadable.length} of ${r.readings}`, r.unreadable),
  ];
  const { asterisks, digits, fields, lab } = report;
  const lines = [
    `${report.readings} readings`,
    line("failed, no reading at all", report.failed.length, report.failed.map((f) => `${f.id} (${f.error})`)),
    ...check("delivery notes, dangerous goods", report.note),
    ...check("waste papers, hazardous waste", report.waste),
    "laboratory reports, made-up limits",
    line("wrongly good", `${lab.wrongGood.length} of ${lab.readings}`, lab.wrongGood),
    line("other wrong results", `${lab.other.length} of ${lab.readings}`, lab.other),
    "asterisks of waste codes",
    line("lost in the text", `${asterisks.lost.length} of ${asterisks.all}`, asterisks.lost),
    line("lost in the field", asterisks.lostInField.length, asterisks.lostInField),
    line("added", asterisks.added.length, asterisks.added),
    "digits",
    line("codes misread", `${digits.misread.length} of ${digits.codes}`, digits.misread),
    line("codes missing", `${digits.missing.length} of ${digits.codes}`, digits.missing),
    line("number fields misread", digits.fields.length, digits.fields),
    "fields",
    line("right", fields.right),
    line("left empty", fields.empty),
    line("wrong", `${fields.wrong}, ${fields.wrongAndMarked} of them marked "not in the text"`),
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
