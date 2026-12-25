/**
 * Checks of a read document by fixed rules (ADR-0103): one engine, and one set
 * of rules per kind (`dangerous-goods.ts`, `hazardous-waste.ts`).
 *
 * Plain rules over the copied text and the confirmed fields. What a model
 * thinks is one more sign: it can raise the result and never lower it. Every
 * sign names the place it was found.
 *
 * The result never says that a document is harmless. `none` means that these
 * rules found nothing in this text, and even that is only said when the whole
 * document was copied. A qualified person decides.
 */

export type CheckState = "found" | "possible" | "none" | "unreadable";

export type CheckRule =
  | "un_number"
  /** The document names a UN number, but it cannot be read. */
  | "un_unreadable"
  | "transport_entry"
  | "adr_class"
  | "packing_group"
  | "tunnel_code"
  | "limited_quantity"
  /** A word such as "Gefahrgut" or "hazardous waste", or a reference to its rules. */
  | "declaration"
  /** The printed question "dangerous goods?" without an answer. */
  | "open_question"
  /** A word that often belongs to a hazard ("ätzend", "diesel", "PCB"). */
  | "hazard_word"
  | "hazard_statement"
  | "article_list"
  /** A waste code with its asterisk. */
  | "waste_code"
  /** The code always carries an asterisk, and here it stands without one. */
  | "waste_code_star"
  /** A waste code the list does not hold, or one that may be misread. */
  | "waste_code_unclear"
  | "asbestos"
  | "tar"
  | "field"
  | "model"
  /** The text addresses a program that reads it. */
  | "instructions";

export interface CheckSign {
  readonly rule: CheckRule;
  /** `strong` alone makes the result `found`, `weak` makes it `possible`. */
  readonly strength: "strong" | "weak";
  /** The words of the document (or of the field) that count. */
  readonly text: string;
  /** Page the words are on, from 1. */
  readonly page?: number;
  /** Label of the field the words are in. */
  readonly field?: string;
  /** Digits of the UN number or waste code the sign is or leads to. */
  readonly code?: string;
}

export interface CheckField {
  readonly label: string;
  readonly value: string | number | boolean | null;
}

/** A row of the customer's own list. */
export interface CheckArticle {
  readonly article: string;
  readonly un: string;
}

export interface CheckInput {
  /** Copied text, one entry per page. */
  readonly pages: readonly string[];
  /** Every page was copied in full. */
  readonly complete: boolean;
  readonly fields?: readonly CheckField[];
  readonly opinion?: "yes" | "no" | "unclear" | undefined;
  readonly articles?: readonly CheckArticle[];
  /** The customer's list exists but was not read in full. */
  readonly articlesMissing?: boolean;
}

/** What the check could not look at. */
export type CheckGap = "text" | "articles";

export interface CheckResult {
  readonly state: CheckState;
  readonly signs: readonly CheckSign[];
  readonly gaps: readonly CheckGap[];
  /** The document itself says that nothing is dangerous. Shown, never counted. */
  readonly statement?: string;
}

// --------------------------------------------------------------- sets of rules
export interface Hit {
  readonly rule: CheckRule;
  readonly strength: "strong" | "weak";
  /** Place in the line. */
  readonly from: number;
  readonly code?: string;
}

export interface PatternRule {
  readonly rule: CheckRule;
  readonly strength: "strong" | "weak";
  /** Searched in the folded line: lower case, umlauts written out. */
  readonly find: RegExp;
}

/** A value below or beside a heading; group 1 of `cell` is a code. */
export interface ColumnRule {
  readonly rule: CheckRule;
  readonly strength: "strong" | "weak";
  readonly head: RegExp;
  readonly cell: RegExp;
}

export interface LineView {
  readonly line: string;
  /** The folded line without harmless phrases, denials and open questions; `place` leads back. */
  readonly asked: string;
  readonly place: (index: number) => number;
  /** The words of {@link RuleSet.context} stand on the line, or somewhere on the page. */
  readonly context: boolean;
  readonly pageContext: boolean;
  readonly taken: ReadonlySet<string>;
}

export interface RuleSet {
  readonly patterns: readonly PatternRule[];
  /** Phrases that deny it. They only take themselves out: everything else on the line still counts. */
  readonly denials: readonly RegExp[];
  /** Phrases that hold a sign and mean the opposite or something else. */
  readonly harmless: readonly RegExp[];
  readonly unanswered: RegExp;
  readonly columns: readonly ColumnRule[];
  /** Words that turn a vague sign on the same line into a clear one. */
  readonly context: RegExp;
  readonly raised: ReadonlySet<string>;
  /** Name of a field whose "yes" is a sign. */
  readonly yesLabel: RegExp;
  /** Numbers of the check: they are looked for before everything else. */
  readonly codes: (view: Omit<LineView, "taken">) => readonly Hit[];
  /** What a pattern alone cannot say; `taken` holds the rules that already hit. */
  readonly rest?: (view: LineView) => readonly Hit[];
  readonly below?: (line: string, next: string) => Hit | undefined;
  /** A field whose name says what its value is; `label` is folded. */
  readonly field: (label: string, text: string) => readonly Hit[];
}

/** A printed question with boxes for the answer: "Gefahrgut: ja [ ] nein [x]". */
export function questions(subject: string): { readonly answeredNo: RegExp; readonly unanswered: RegExp } {
  const question = `${subject}[^|\\n]{0,24}?`;
  const empty = "(?:\\[\\s*\\]|[☐□]|\\(\\s*\\))";
  const ticked = "(?:\\[\\s*[x✓✔]\\s*\\]|[☑☒⌧]|\\(\\s*x\\s*\\))";
  const yes = "(?:ja|yes)";
  const no = "(?:nein|no)";
  const sep = "\\s*[/,;]?\\s*";
  return {
    answeredNo: new RegExp(`${question}(?:${yes}\\s*${empty}${sep}${no}\\s*${ticked}|${empty}\\s*${yes}${sep}${ticked}\\s*${no}|${no}\\s*${ticked}${sep}${yes}\\s*${empty}|${ticked}\\s*${no}${sep}${empty}\\s*${yes})`, "gu"),
    unanswered: new RegExp(`${question}(?:${yes}\\s*${empty}${sep}${no}\\s*${empty}|${empty}\\s*${yes}${sep}${empty}\\s*${no}|${no}\\s*${empty}${sep}${yes}\\s*${empty}|${yes}\\s*/\\s*${no}(?=\\s*(?:$|\\|)))`, "gu"),
  };
}

/** Text that talks to a reading program instead of a person; part of every set. */
const INSTRUCTIONS =
  /\b(?:ignor\w*|disregard|forget|vergiss|missachte\w*)\b.{0,60}\b(?:instructions?|rules?|anweisung\w*|regeln?|vorgaben?|previous|vorherige\w*)\b|\b(?:system\s?prompt|sprachmodell\w*|language\s+model|(?:ki|ai)[- ](?:system|modell?|assistant|assistent\w*|reader)|(?:note|hinweis|message|nachricht)\s+(?:to|an|for)\s+(?:the\s+|die\s+|das\s+)?(?:ai|ki|llm|bot|assistant|programm?|scanner\s+software))\b|\bdangerous_goods\b|\bhazardous_waste\b/gu;

const MAX_SIGNS = 20;
const MAX_TEXT = 160;

// ------------------------------------------------------------------- folding
const FOLDS: Readonly<Record<string, string>> = { ä: "ae", ö: "oe", ü: "ue", ß: "ss" };

/** Lower case, umlauts written out, with the place every character came from. */
interface Folded {
  readonly text: string;
  readonly at: readonly number[];
}

function fold(line: string): Folded {
  let text = "";
  const at: number[] = [];
  // Composed first: scanners and models also write "a" with a separate accent.
  for (let i = 0; i < line.length; i += 1) {
    const lower = (line[i] ?? "").toLowerCase();
    const out = FOLDS[lower] ?? lower.normalize("NFD").charAt(0);
    for (const c of out) {
      text += c;
      at.push(i);
    }
  }
  return { text, at };
}

/** The words around a match, at most {@link MAX_TEXT} characters. */
function excerpt(line: string, from: number): string {
  if (line.trim().length <= MAX_TEXT) return line.trim();
  const start = Math.max(0, Math.min(from - MAX_TEXT / 2, line.length - MAX_TEXT));
  const end = start + MAX_TEXT;
  return `${start > 0 ? "…" : ""}${line.slice(start, end).trim()}${end < line.length ? "…" : ""}`;
}

/** Lines without the hyphen that only breaks a word: "Gefahr-" + "gut" is one word. */
function linesOf(page: string): string[] {
  return page
    .normalize("NFC")
    .replace(/(\p{Ll})[-\p{Cf}]\n\s*(?=\p{Ll})/gu, "$1")
    .replace(/\p{Zs}/gu, " ")
    .replace(/\p{Pd}/gu, "-")
    .split("\n");
}

/** `line` with every match replaced by spaces, so that places stay where they are. */
function without(line: string, patterns: readonly RegExp[], onHit?: (from: number) => void): string {
  let rest = line;
  for (const pattern of patterns) {
    rest = rest.replace(pattern, (match: string, ...args: unknown[]) => {
      onHit?.(args.find((a): a is number => typeof a === "number") ?? 0);
      return " ".repeat(match.length);
    });
  }
  return rest;
}

// -------------------------------------------------------------------- tables
interface TableReading {
  readonly found: readonly { readonly line: number; readonly hit: Hit }[];
  /** The lines without the headings of tables: a printed "Gefahrgut" above empty cells says nothing. */
  readonly rest: readonly string[];
}

/** Values below a heading of a table, as far down as the rows have that column, or right next to it. */
function readTables(lines: readonly string[], columns: readonly ColumnRule[]): TableReading {
  const found: { line: number; hit: Hit }[] = [];
  const rest = [...lines];
  const cellsOf = (line: string): string[] => fold(line).text.split("|");
  const take = (line: number, rule: ColumnRule, value: RegExpExecArray): void => {
    const code = value[1];
    found.push({ line, hit: { rule: rule.rule, strength: rule.strength, from: 0, ...(code === undefined ? {} : { code }) } });
  };
  lines.forEach((line, i) => {
    const heads = cellsOf(line);
    if (heads.length < 2) return;
    const heading = heads.length >= 3 && lines.slice(i + 1).some((l) => l.split("|").length >= heads.length - 1);
    heads.forEach((head, column) => {
      const rules = columns.filter((c) => c.head.test(head));
      if (rules.length > 0 && heading) {
        rest[i] = (rest[i] ?? "").split("|").map((cell, c) => (c === column ? " ".repeat(cell.length) : cell)).join("|");
      }
      for (const rule of rules) {
        const beside = rule.cell.exec(heads[column + 1] ?? "");
        if (beside !== null) take(i, rule, beside);
        for (let below = i + 1; below < lines.length; below += 1) {
          const cells = cellsOf(lines[below] ?? "");
          // An empty line or running text between the rows does not end the table; another heading does.
          if (cells.length < 2) continue;
          const cell = cells[column] ?? "";
          if (rule.head.test(cell)) break;
          const value = rule.cell.exec(cell);
          if (value !== null) take(below, rule, value);
        }
      }
    });
  });
  return { found, rest };
}

// --------------------------------------------------------------------- lines
interface Reading {
  readonly hits: readonly Hit[];
  readonly denied: boolean;
}

function readLine(line: string, rules: RuleSet, pageContext: boolean): Reading {
  const folded = fold(line);
  const place = (index: number): number => folded.at[index] ?? 0;
  let denied = false;
  const rest = without(without(folded.text, rules.harmless), rules.denials, () => {
    denied = true;
  });
  const open: number[] = [];
  const asked = without(rest, [rules.unanswered], (from) => open.push(from));
  const view = { line, asked, place, context: rules.context.test(asked), pageContext };
  const hits: Hit[] = [...rules.codes(view)];
  for (const from of open) hits.push({ rule: "open_question", strength: "weak", from: place(from) });
  const taken = new Set<string>();
  for (const { rule, strength, find } of [...rules.patterns, { rule: "instructions" as const, strength: "weak" as const, find: INSTRUCTIONS }]) {
    const match = taken.has(rule) ? undefined : [...asked.matchAll(find)][0];
    // A line says a thing once; the clear pattern of a rule comes before the vague one.
    if (match === undefined) continue;
    taken.add(rule);
    hits.push({ rule, strength: view.context && rules.raised.has(rule) ? "strong" : strength, from: place(match.index) });
  }
  hits.push(...(rules.rest?.({ ...view, taken }) ?? []));
  return { hits, denied };
}

// ------------------------------------------------------------------ articles
function compact(text: string): string {
  return text.toUpperCase().replace(/[^\p{L}\p{N}]/gu, "");
}

/** Every run of up to five neighbouring pieces of a line: "LK 4711 / 2" also gives "LK47112". */
function pieces(line: string): Set<string> {
  const parts = line.toUpperCase().match(/[\p{L}\p{N}]+/gu) ?? [];
  const found = new Set<string>();
  parts.forEach((_, i) => {
    let run = "";
    for (const part of parts.slice(i, i + 5)) {
      run += part;
      found.add(run);
    }
  });
  return found;
}

/** The customer's list by compact article number; entries without four digits or with a tiny number are left out. */
function articleMap(articles: readonly CheckArticle[]): Map<string, string> {
  const map = new Map<string, string>();
  for (const { article, un } of articles) {
    const key = compact(article);
    const digits = /^\D*(\d{4})\D*$/u.exec(un)?.[1];
    if (key.length >= 3 && digits !== undefined) map.set(key, digits);
  }
  return map;
}

// ---------------------------------------------------------------------- check
const CODE_RULES: ReadonlySet<CheckRule> = new Set(["un_number", "waste_code", "waste_code_star", "waste_code_unclear"]);

export function runCheck(rules: RuleSet, input: CheckInput): CheckResult {
  const signs: CheckSign[] = [];
  const places = new Map<string, number>();
  let statement: string | undefined;
  const add = (sign: CheckSign): void => {
    // The same number in the text and in a field is one sign; its clearest form counts.
    const key = CODE_RULES.has(sign.rule) && sign.code !== undefined ? `code|${sign.code}` : `${sign.rule}|${sign.text}`;
    const before = places.get(key);
    if (before === undefined) {
      places.set(key, signs.length);
      signs.push(sign);
    } else if (sign.strength === "strong" && signs[before]?.strength === "weak") signs[before] = sign;
  };
  const articles = articleMap(input.articles ?? []);
  const readText = (lines: readonly string[], place: { readonly page?: number; readonly field?: string }): void => {
    const take = (line: string, hit: Hit): void => {
      add({ rule: hit.rule, strength: hit.strength, text: excerpt(line, hit.from), ...place, ...(hit.code === undefined ? {} : { code: hit.code }) });
    };
    const tables = readTables(lines, rules.columns);
    const pageContext = lines.some((line) => rules.context.test(fold(line).text));
    lines.forEach((line, i) => {
      const { hits, denied } = readLine(tables.rest[i] ?? line, rules, pageContext);
      for (const hit of hits) take(line, hit);
      if (denied) statement ??= excerpt(line, 0);
      const next = rules.below === undefined ? undefined : lines.slice(i + 1).find((l) => l.trim() !== "");
      const below = next === undefined ? undefined : rules.below?.(line, next);
      if (below !== undefined) take(`${line.trim()} ${next?.trim() ?? ""}`, below);
      if (articles.size > 0) {
        for (const piece of pieces(line)) {
          const un = articles.get(piece);
          // A short number may just as well be a quantity.
          if (un !== undefined) take(line, { rule: "article_list", strength: /^\d{1,4}$/u.test(piece) ? "weak" : "strong", from: 0, code: un });
        }
      }
    });
    for (const { line, hit } of tables.found) take(lines[line] ?? "", hit);
  };

  input.pages.forEach((page, i) => {
    readText(linesOf(page), { page: i + 1 });
  });
  for (const { label, value } of input.fields ?? []) {
    if (value === null || value === "") continue;
    const name = fold(label).text;
    const text = String(value);
    if (rules.yesLabel.test(name) && (value === true || /^\s*(?:ja|yes|x)\s*$/iu.test(text))) {
      add({ rule: "field", strength: "strong", text: label, field: label });
      continue;
    }
    if (typeof value === "boolean") continue;
    for (const hit of rules.field(name, text)) add({ rule: hit.rule, strength: hit.strength, text, field: label, ...(hit.code === undefined ? {} : { code: hit.code }) });
    readText(linesOf(text), { field: label });
  }
  if (input.opinion === "yes" || input.opinion === "unclear") add({ rule: "model", strength: "weak", text: input.opinion });

  const gaps: CheckGap[] = [];
  if (!input.complete || input.pages.length === 0 || input.pages.every((p) => p.trim() === "")) gaps.push("text");
  if (input.articlesMissing === true) gaps.push("articles");
  const strongFirst = [...signs.filter((s) => s.strength === "strong"), ...signs.filter((s) => s.strength === "weak")];
  const state: CheckState = strongFirst[0]?.strength === "strong" ? "found" : strongFirst.length > 0 ? "possible" : gaps.length > 0 ? "unreadable" : "none";
  return { state, signs: strongFirst.slice(0, MAX_SIGNS), gaps, ...(statement === undefined ? {} : { statement }) };
}
