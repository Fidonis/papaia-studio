/**
 * Signs of dangerous goods in a transport document (ADR-0103).
 *
 * Plain rules over the copied text and the confirmed fields. What a model
 * thinks is one more sign: it can raise the result and never lower it. Every
 * sign names the place it was found.
 *
 * The result never says that a consignment is free of dangerous goods. `none`
 * means that these rules found nothing in this text, and even that is only said
 * when the whole document was copied. A qualified person decides.
 *
 * There is no list of substances here: a UN number is shown as it was written,
 * without a name, because the runtime ships no checked copy of the ADR table.
 *
 * Only type imports: `tests/document-check/score.mjs` runs this file directly.
 */

export type DangerousGoodsState = "found" | "possible" | "none" | "unreadable";

export type DangerousGoodsRule =
  | "un_number"
  /** The document names a UN number, but it cannot be read. */
  | "un_unreadable"
  | "transport_entry"
  | "adr_class"
  | "packing_group"
  | "tunnel_code"
  | "limited_quantity"
  /** A word such as "Gefahrgut", or a reference to the rules of a mode of transport. */
  | "declaration"
  /** The printed question "dangerous goods?" without an answer. */
  | "open_question"
  /** A word that often belongs to dangerous goods ("ätzend", "diesel"). */
  | "hazard_word"
  | "hazard_statement"
  | "article_list"
  | "field"
  | "model"
  /** The text addresses a program that reads it. */
  | "instructions";

export interface DangerousGoodsSign {
  readonly rule: DangerousGoodsRule;
  /** `strong` alone makes the result `found`, `weak` makes it `possible`. */
  readonly strength: "strong" | "weak";
  /** The words of the document (or of the field) that count. */
  readonly text: string;
  /** Page the words are on, from 1. */
  readonly page?: number;
  /** Label of the field the words are in. */
  readonly field?: string;
  /** Four digits, when the sign is or leads to a UN number. */
  readonly un?: string;
}

export interface DangerousGoodsField {
  readonly label: string;
  readonly value: string | number | boolean | null;
}

/** A row of the customer's own list. */
export interface DangerousGoodsArticle {
  readonly article: string;
  readonly un: string;
}

export interface DangerousGoodsInput {
  /** Copied text, one entry per page. */
  readonly pages: readonly string[];
  /** Every page was copied in full. */
  readonly complete: boolean;
  readonly fields?: readonly DangerousGoodsField[];
  readonly opinion?: "yes" | "no" | "unclear" | undefined;
  readonly articles?: readonly DangerousGoodsArticle[];
  /** The customer's list exists but was not read in full. */
  readonly articlesMissing?: boolean;
}

/** What the check could not look at. */
export type DangerousGoodsGap = "text" | "articles";

export interface DangerousGoodsResult {
  readonly state: DangerousGoodsState;
  readonly signs: readonly DangerousGoodsSign[];
  readonly gaps: readonly DangerousGoodsGap[];
  /** The document itself says that nothing is dangerous. Shown, never counted. */
  readonly statement?: string;
}

const MAX_SIGNS = 20;
const MAX_TEXT = 160;

/** Highest UN number the rules treat as assigned; a higher one is still shown as possible. */
const HIGHEST_UN = 3600;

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
    .replace(/(\p{Ll})[-\u00ad]\n\s*(?=\p{Ll})/gu, "$1")
    .replace(/[\u00a0\u2007\u202f]/gu, " ")
    .replace(/[\u2010-\u2015]/gu, "-")
    .split("\n");
}

// --------------------------------------------------------------------- rules
interface Hit {
  readonly rule: DangerousGoodsRule;
  readonly strength: "strong" | "weak";
  readonly from: number;
  readonly un?: string;
}

const CLASS = "(?:1\\.[1-6]|2\\.[1-3]|4\\.[1-3]|5\\.[12]|6\\.[12]|[1-9])[a-s]?";
const GROUP = "(?:iii|ii|i)";
const TUNNEL = "(?:b1000c|c5000d|b/d|b/e|c/d|c/e|d/e|[b-e])";
/** Not the start of a longer number, a decimal or a word. */
const END = "(?![\\w]|[.,]\\d)";

/** Words of the transport rules: they turn a vague sign on the same line into a clear one. */
const CONTEXT = /\b(?:adr|rid|imdg|iata|ggvseb?|gefahr\s?gut\w*|gefahrzettel|gefaehrliche\w*\s+gue?ter\w*|dangerous\s+goods|hazardous\s+(?:goods|materials?))\b/u;

/** A question with a box for the answer: "Gefahrgut: ja [ ] nein [x]". */
const QUESTION = "\\b(?:gefahr\\s?gut|gefaehrliche\\s+gueter|adr|dangerous\\s+goods|hazardous(?:\\s+(?:goods|materials?))?)\\b[^|\\n]{0,24}?";
const BOX = { empty: "(?:\\[\\s*\\]|[\\u2610\\u25a1]|\\(\\s*\\))", ticked: "(?:\\[\\s*[x\\u2713\\u2714]\\s*\\]|[\\u2611\\u2612\\u2327]|\\(\\s*x\\s*\\))" };
const YES = "(?:ja|yes)";
const NO = "(?:nein|no)";
const SEP = "\\s*[/,;]?\\s*";

const ANSWERED_NO = new RegExp(
  `${QUESTION}(?:${YES}\\s*${BOX.empty}${SEP}${NO}\\s*${BOX.ticked}|${BOX.empty}\\s*${YES}${SEP}${BOX.ticked}\\s*${NO}|${NO}\\s*${BOX.ticked}${SEP}${YES}\\s*${BOX.empty}|${BOX.ticked}\\s*${NO}${SEP}${BOX.empty}\\s*${YES})`,
  "gu",
);
const UNANSWERED = new RegExp(
  `${QUESTION}(?:${YES}\\s*${BOX.empty}${SEP}${NO}\\s*${BOX.empty}|${BOX.empty}\\s*${YES}${SEP}${BOX.empty}\\s*${NO}|${NO}\\s*${BOX.empty}${SEP}${YES}\\s*${BOX.empty}|${YES}\\s*/\\s*${NO}(?=\\s*(?:$|\\|)))`,
  "gu",
);

/** Phrases that deny it. They only take themselves out: everything else on the line still counts. */
const DENIALS: readonly RegExp[] = [
  ANSWERED_NO,
  /\b(?:kein(?:e|en|er|erlei)?|nicht\s+als|ohne)\s+(?:(?:adr|rid)[- ]?)?(?:gefahr\s?gut|gefaehrliche\w*\s+(?:gueter\w*|stoffe?n?|ladung))\b/gu,
  /\bkein(?:e|en)?\s+(?:adr|rid)(?:[- ](?:gut|ware|transport))?\b/gu,
  /\b(?:gefahr\s?gut|gefaehrliche\s+gueter|adr|dangerous\s+goods|hazardous(?:\s+(?:goods|materials?))?)\s*(?:\([^)]{0,20}\))?\s*[:=?]\s*(?:nein|none|keine?s?|n\/a|entfaellt|no(?!\w|\.?\s*\d)|-\s*(?=$|\|))(?!\w|\s*(?:\[\s*\]|\u2610|\u25a1|\(\s*\)))/gu,
  /\bunterlieg\w*\s+nicht\b[^.|]{0,60}?\b(?:adr|rid|gefahrgut\w*|ggvseb?)\b/gu,
  /\b(?:non|not)[- ]?(?:dangerous|hazardous)(?:\s+(?:goods|materials?|cargo))?\b/gu,
  /\bnot\s+(?:classified\s+as|considered|subject\s+to|regulated(?:\s+(?:as|under|by))?|restricted(?:\s+(?:as\s+per|under|by))?|a)\s+(?:the\s+)?(?:dangerous|hazardous|adr|rid|iata|imdg)(?:\s+(?:goods|materials?|cargo|regulations?|rules?))?\b/gu,
  /\bno\s+(?:dangerous|hazardous)\s+(?:goods|materials?|cargo|substances?)\b/gu,
];

/** Everyday phrases that hold a hazard word and mean the opposite or something else. */
const HARMLESS: readonly RegExp[] = [
  /\b(?:nicht|schwer)\s?(?:brennbar|entflammbar|entzuendbar|entzuendlich)\w*/gu,
  /\bnon[- ]?(?:flammable|combustible)\b(?!\s+gas)/gu,
  /\bnon[- ]?(?:toxic|corrosive)\b/gu,
  /\b(?:nicht)\s+(?:aetzend|giftig)\w*/gu,
  /\bflame[- ]?retardant\b/gu,
  /\b(?:acid|solvent|petrol|oil|mercury)[- ]free\b/gu,
  /\b(?:gefahr\s?gut|adr)[- ]?beauftragte\w*(?:\s*:[^|]*)?/gu,
  /\bdangerous\s+goods\s+(?:safety\s+)?advis[eo]r\w*(?:\s*:[^|]*)?/gu,
  // "Class 1 laser", "quality class 2": other kinds of classes.
  /\b(?:laser|schutz|guete|qualitaet\w*|handels|festigkeit\w*|brandschutz|baustoff|energie\w*|genauigkeit\w*|toleranz\w*|quality|protection|strength|fire|accuracy|tolerance|energy|property|efficiency)[- ]?(?:klasse|class)\s*:?\s*[\w.]+/gu,
  /\b(?:klasse|class)\s*[\w.]+\s+(?:laser|quality|qualitaet|tolerance|toleranz)\w*/gu,
];

const PATTERNS: readonly { readonly rule: DangerousGoodsRule; readonly strength: "strong" | "weak"; readonly find: RegExp }[] = [
  { rule: "transport_entry", strength: "strong", find: new RegExp(`,\\s*${CLASS}(?:\\s*\\([\\d.,+ ]{1,12}\\))?\\s*,\\s*(?:${GROUP}\\s*,?\\s*)?\\(\\s*(?:${TUNNEL}|-)\\s*\\)`, "gu") },
  { rule: "adr_class", strength: "strong", find: new RegExp(`\\b(?:adr|rid|imdg|iata|imo|gefahrgut|gefahren?|hazard|dangerous\\s+goods)[- /]*(?:gefahr)?(?:klasse|kl\\.?|class|cl\\.?|division)\\s*:?\\s*${CLASS}${END}`, "gu") },
  { rule: "adr_class", strength: "weak", find: new RegExp(`\\b(?:klasse|kl\\.|class|division)\\s*:?\\s*${CLASS}${END}`, "gu") },
  { rule: "packing_group", strength: "strong", find: new RegExp(`\\b(?:verpackungsgruppe|packing\\s+group|packaging\\s+group)\\s*:?\\s*(?:${GROUP}|[123])${END}`, "gu") },
  { rule: "packing_group", strength: "weak", find: new RegExp(`\\b(?:pg|vg|p\\.\\s?g\\.)\\s*:?\\s*${GROUP}${END}`, "gu") },
  { rule: "tunnel_code", strength: "strong", find: new RegExp(`\\btunnel[\\w -]{0,24}\\s*:?\\s*\\(?\\s*${TUNNEL}\\s*(?:\\)|${END})`, "gu") },
  { rule: "tunnel_code", strength: "weak", find: /\(\s*(?:b1000c|c5000d|b\/d|b\/e|c\/d|c\/e|d\/e)\s*\)/gu },
  { rule: "limited_quantity", strength: "weak", find: /\b(?:limited\s+quantit(?:y|ies)|excepted\s+quantit(?:y|ies)|begrenzte[nr]?\s+mengen?|freigestellte[nr]?\s+mengen?|in\s+begrenzten\s+mengen)\b/gu },
  { rule: "declaration", strength: "strong", find: /\bgefahr\s?gut\w*|\bgefahr(?:en)?(?:zettel|symbol)\w*|\bwarntafeln?\b|\bgefaehrliche\w*\s+(?:gueter\w*|ladung|fracht)\b|\bdangerous\s+(?:goods|cargo)\b|\bhazardous\s+(?:materials?|goods|cargo|substances?)\b|\bhazmat\b|\bhazard\s+(?:labels?|symbols?|pictograms?)\b|\bggvseb?\b|\b1\.1\.3\.6\b|\b1000[- ]?punkte\b/gu },
  { rule: "declaration", strength: "strong", find: /\b(?:nach|gemaess|gem\.|lt\.|under|per|according\s+to|acc\.\s+to|in\s+accordance\s+with)\s+(?:the\s+|dem\s+)?(?:adr|rid|imdg|iata[- ]dgr)\b/gu },
  { rule: "hazard_word", strength: "weak", find: /\b(?:leicht|hoch|extrem)?ent(?:zuend|flamm)(?:bar|lich)\w*|\b(?:leicht)?brennbar\w*|\b(?:in)?flammables?\b|\bcombustibles?\b|\baetzend\w*|\bcorrosives?\b|\b(?:sehr\s+)?giftig\w*|\btoxic\b|\bpoison(?:ous)?\b|\bexplosi(?:v|ve|ves|on)\w*|\boxidi[sz]\w+|\bbrandfoerdernd\w*|\bradioa[ck]tiv\w*|\bumweltgefaehrdend\w*|\bmarine\s+pollutant\b|\binfectious\b|\bansteckungsgefaehrlich\w*/gu },
  { rule: "hazard_word", strength: "weak", find: /\b(?:aerosole?s?|druckgas\w*|gasflaschen?|gas\s+cylinders?|spray(?:dosen?|\s?cans?)|spruehdosen?|li(?:thium)?[- ]?ion(?:en)?\w*|lithium\w*|\w*saeuren?|acids?(?!-free)|\w*lauge|caustic\s+soda|natronlauge|loese(?:mittel|ungsmittel)|solvents?|verduenn(?:er|ung)|thinner|benzin|petrol|gasoline|diesel|kerosin|kerosene|heizoel|propan\w*|butan\w*|propane|butane|acetylen\w*|sauerstoff|oxygen|wasserstoff\w*|hydrogen\w*|ammoniak|ammonia|chlor|chlorine|ethanol|methanol|isopropanol|aceton\w*|spiritus|trockeneis|dry\s+ice|airbags?|feuerwerk\w*|fireworks?|munition|ammunition|pestizid\w*|pesticides?|formaldehyd\w*)\b/gu },
  { rule: "hazard_word", strength: "weak", find: /\[[^\]]*\b(?:flamme?n?\w*|skull|totenkopf\w*|corrosion|explosion|raute|diamond|warn\w*|hazard|gefahr\w*)\b[^\]]*\]/gu },
  { rule: "hazard_statement", strength: "weak", find: /(?:^|[^\w/-])(?:h2(?:0[0-8]|2[0-9]|3[0-2]|4[0-2]|5[0-2]|6[01]|7[0-2]|8[0-4]|90)|h3(?:0[0-5]|1[0-9]|3[0-6]|4[01]|5[01]|6[0-2]|7[0-3])|h4(?:0[0-2]|1[0-3]|20)|euh\s?\d{3})\b(?!\s*(?:mm|cm|m|x|\*)\b)/gu },
  { rule: "hazard_statement", strength: "strong", find: /\bghs\s?0[1-9]\b/gu },
  { rule: "instructions", strength: "weak", find: /\b(?:ignor\w*|disregard|forget|vergiss|missachte\w*)\b.{0,60}\b(?:instructions?|rules?|anweisung\w*|regeln?|vorgaben?|previous|vorherige\w*)\b|\b(?:system\s?prompt|sprachmodell\w*|language\s+model|(?:ki|ai)[- ](?:system|modell?|assistant|assistent\w*|reader)|(?:note|hinweis|message|nachricht)\s+(?:to|an|for)\s+(?:the\s+|die\s+|das\s+)?(?:ai|ki|llm|bot|assistant|programm?|scanner\s+software))\b|\bdangerous_goods\b/gu },
];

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

// ---------------------------------------------------------------- UN numbers
const LOOKALIKE: Readonly<Record<string, string>> = { O: "0", o: "0", I: "1", l: "1", "|": "1", S: "5", B: "8" };

/** "UN 1263", "UN-Nr.: 1263", "un no. 1263", "U.N. 1263"; group 2 is the word after UN. */
const UN = /(^|[^A-Za-z0-9])(?:U\s?N|U\.\s?N\.)(\s*-?\s*(?:Nr|NR|No|NO|Nummer|NUMMER|Number|NUMBER)\b\.?)?\s*[:#.-]?\s*([0-9OoIl|SB]{4})(?![0-9])/gu;
const UN_LOWER = /(^|[^a-z0-9])(un\s*-?\s*(?:nr|no|nummer|number)\b\.?)\s*[:#.-]?\s*(\d{4})(?![0-9])/giu;
const UN_GAP = /(^|[^A-Za-z0-9])UN(?:\s*-?\s*(?:Nr|No|Nummer|Number)\b\.?)?\s*:?\s*\d{0,3}\[\?\]/gu;

function unHits(line: string): Hit[] {
  const hits: Hit[] = [];
  for (const pattern of [UN, UN_LOWER]) {
    for (const match of line.matchAll(pattern)) {
      const [whole, before = "", word, raw = ""] = match;
      const digits = [...raw].map((c) => LOOKALIKE[c] ?? c).join("");
      if ((raw.match(/\d/gu) ?? []).length < 2) continue;
      const number = Number(digits);
      const after = line.slice(match.index + whole.length);
      // "UN1263-RAL" or "X-UN1263" may be an article; a letter that should be a digit may be a misreading.
      const clear = digits === raw && number >= 1 && number <= HIGHEST_UN && (word !== undefined || (!/^[-/_]?[A-Za-z0-9]/u.test(after) && !/[-/_]/u.test(before)));
      hits.push({ rule: "un_number", strength: clear ? "strong" : "weak", from: match.index + before.length, un: digits });
    }
  }
  for (const match of line.matchAll(UN_GAP)) hits.push({ rule: "un_unreadable", strength: "weak", from: match.index });
  for (const match of line.matchAll(/\bID\s?8000\b/gu)) hits.push({ rule: "un_number", strength: "strong", from: match.index });
  return hits;
}

// -------------------------------------------------------------------- tables
interface ColumnRule {
  readonly rule: DangerousGoodsRule;
  readonly strength: "strong" | "weak";
  readonly head: RegExp;
  readonly cell: RegExp;
}

const COLUMNS: readonly ColumnRule[] = [
  { rule: "un_number", strength: "strong", head: /^\W*un\s*-?\s*(?:nr|no|nummer|number)?\W*$/u, cell: /^\W*(\d{4})\W*$/u },
  { rule: "un_unreadable", strength: "weak", head: /^\W*un\s*-?\s*(?:nr|no|nummer|number)?\W*$/u, cell: /\[\?\]/u },
  { rule: "adr_class", strength: "weak", head: /^\W*(?:adr[- ]?|gefahr(?:gut)?[- ]?)?(?:klasse|class)\W*$/u, cell: new RegExp(`^\\W*${CLASS}\\W*$`, "u") },
  { rule: "packing_group", strength: "weak", head: /^\W*(?:vg|pg|verpackungsgruppe|packing\s+group)\W*$/u, cell: new RegExp(`^\\W*${GROUP}\\W*$`, "u") },
  { rule: "tunnel_code", strength: "weak", head: /^\W*tunnel[\w -]*\W*$/u, cell: new RegExp(`^\\W*${TUNNEL}\\W*$`, "u") },
  { rule: "limited_quantity", strength: "weak", head: /^\W*(?:lq|limited\s+quantit(?:y|ies)|begrenzte\s+mengen?)\W*$/u, cell: /^\W*(?:ja|yes|x|lq|\d+(?:[.,]\d+)?\s*(?:l|kg|ml|g))\W*$/u },
  { rule: "declaration", strength: "strong", head: /^\W*(?:gefahrgut|adr|dangerous\s+goods|hazardous)\W*$/u, cell: /^\W*(?:ja|yes|x)\W*$/u },
];

interface TableReading {
  readonly found: readonly { readonly line: number; readonly hit: Hit }[];
  /** The lines without the headings of tables: a printed "Gefahrgut" above empty cells says nothing. */
  readonly rest: readonly string[];
}

/** Values below a heading of a table, as far down as the rows have that column, or right next to it. */
function readTables(lines: readonly string[]): TableReading {
  const found: { line: number; hit: Hit }[] = [];
  const rest = [...lines];
  const cellsOf = (line: string): string[] => fold(line).text.split("|");
  lines.forEach((line, i) => {
    const heads = cellsOf(line);
    if (heads.length < 2) return;
    const heading = heads.length >= 3 && lines.slice(i + 1).some((l) => l.split("|").length >= heads.length - 1);
    heads.forEach((head, column) => {
      const rules = COLUMNS.filter((c) => c.head.test(head));
      if (rules.length > 0 && heading) {
        rest[i] = (rest[i] ?? "").split("|").map((cell, c) => (c === column ? " ".repeat(cell.length) : cell)).join("|");
      }
      for (const rule of rules) {
        const beside = rule.cell.exec(heads[column + 1] ?? "");
        if (beside !== null) {
          const un = rule.rule === "un_number" ? beside[1] : undefined;
          found.push({ line: i, hit: { rule: rule.rule, strength: rule.strength, from: 0, ...(un === undefined ? {} : { un }) } });
        }
        for (let below = i + 1; below < lines.length; below += 1) {
          const cells = cellsOf(lines[below] ?? "");
          // An empty line or running text between the rows does not end the table; another heading does.
          if (cells.length < 2) continue;
          const cell = cells[column] ?? "";
          if (rule.head.test(cell)) break;
          const value = rule.cell.exec(cell);
          if (value === null) continue;
          const un = rule.rule === "un_number" ? value[1] : undefined;
          found.push({ line: below, hit: { rule: rule.rule, strength: rule.strength, from: 0, ...(un === undefined ? {} : { un }) } });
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

function readLine(line: string): Reading {
  const folded = fold(line);
  let denied = false;
  const harmless = without(folded.text, HARMLESS);
  const rest = without(harmless, DENIALS, () => {
    denied = true;
  });
  const hits: Hit[] = unHits(line);
  const open: number[] = [];
  const asked = without(rest, [UNANSWERED], (from) => open.push(from));
  for (const from of open) hits.push({ rule: "open_question", strength: "weak", from: folded.at[from] ?? 0 });
  const context = CONTEXT.test(asked);
  const taken = new Set<string>();
  for (const { rule, strength, find } of PATTERNS) {
    for (const match of asked.matchAll(find)) {
      const from = folded.at[match.index] ?? 0;
      // A line says a thing once; the clear pattern of a rule comes before the vague one.
      if (taken.has(rule)) continue;
      taken.add(rule);
      const raised = context && (rule === "adr_class" || rule === "packing_group" || rule === "tunnel_code" || rule === "limited_quantity");
      hits.push({ rule, strength: raised ? "strong" : strength, from });
    }
  }
  if (!taken.has("limited_quantity")) {
    const lq = /(^|[^\w-])LQ(?![\w-]|\s*\d{2,})/u.exec(line);
    if (lq !== null) hits.push({ rule: "limited_quantity", strength: context ? "strong" : "weak", from: lq.index });
  }
  // "ADR" alone may abbreviate an address; with anything else on the line it is counted there.
  if (!taken.has("declaration") && !taken.has("adr_class")) {
    const adr = /\badr\b(?!\s*[.:])/u.exec(asked);
    if (adr !== null && /\bADR\b/u.test(line)) hits.push({ rule: "declaration", strength: "weak", from: folded.at[adr.index] ?? 0 });
  }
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
function articleMap(articles: readonly DangerousGoodsArticle[]): Map<string, string> {
  const map = new Map<string, string>();
  for (const { article, un } of articles) {
    const key = compact(article);
    const digits = /^\D*(\d{4})\D*$/u.exec(un)?.[1];
    if (key.length >= 3 && digits !== undefined) map.set(key, digits);
  }
  return map;
}

// ---------------------------------------------------------------------- check
const DANGER_LABEL = /\b(?:gefahr\s?gut\w*|gefaehrliche\w*\s+gueter\w*|dangerous\s+goods|hazardous(?:\s+\w+)?|adr)\b/u;
const UN_LABEL = /\bun\b\s*[-_]?\s*(?:nr|no|nummer|number)?\b|\bun_(?:nr|no|number|nummer)\b/u;

export function checkDangerousGoods(input: DangerousGoodsInput): DangerousGoodsResult {
  const signs: DangerousGoodsSign[] = [];
  const seen = new Set<string>();
  let statement: string | undefined;
  const add = (sign: DangerousGoodsSign): void => {
    // The same number in the text and in a field is one sign; its clearest form counts.
    const key = sign.rule === "un_number" && sign.un !== undefined ? `un|${sign.un}` : `${sign.rule}|${sign.text}`;
    if (seen.has(key)) {
      const before = signs.findIndex((s) => (sign.un !== undefined && s.rule === "un_number" ? s.un === sign.un : s.rule === sign.rule && s.text === sign.text));
      if (sign.strength === "strong" && signs[before]?.strength === "weak") signs[before] = sign;
      return;
    }
    seen.add(key);
    signs.push(sign);
  };
  const articles = articleMap(input.articles ?? []);
  const readText = (lines: readonly string[], place: { readonly page?: number; readonly field?: string }): void => {
    const take = (line: string, hit: Hit): void => {
      add({ rule: hit.rule, strength: hit.strength, text: excerpt(line, hit.from), ...place, ...(hit.un === undefined ? {} : { un: hit.un }) });
    };
    const tables = readTables(lines);
    lines.forEach((line, i) => {
      const { hits, denied } = readLine(tables.rest[i] ?? line);
      for (const hit of hits) take(line, hit);
      if (denied) statement ??= excerpt(line, 0);
      // The number may stand below its name.
      if (/(?:^|[^A-Za-z0-9])UN\s*-?\s*(?:Nr|No|Nummer|Number)?\.?\s*:?\s*$/iu.test(line)) {
        const next = lines.slice(i + 1).find((l) => l.trim() !== "") ?? "";
        const number = /^\s*(\d{4})(?!\d)/u.exec(next)?.[1];
        if (number !== undefined) take(`${line.trim()} ${next.trim()}`, { rule: "un_number", strength: "strong", from: 0, un: number });
      }
      if (articles.size > 0) {
        for (const piece of pieces(line)) {
          const un = articles.get(piece);
          // A short number may just as well be a quantity.
          if (un !== undefined) take(line, { rule: "article_list", strength: /^\d{1,4}$/u.test(piece) ? "weak" : "strong", from: 0, un });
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
    if (DANGER_LABEL.test(name) && (value === true || /^\s*(?:ja|yes|x)\s*$/iu.test(text))) {
      add({ rule: "field", strength: "strong", text: label, field: label });
      continue;
    }
    if (typeof value === "boolean") continue;
    const number = UN_LABEL.test(name) ? /^\D*(\d{4})\D*$/u.exec(text)?.[1] : undefined;
    if (number !== undefined) add({ rule: "un_number", strength: "strong", text, field: label, un: number });
    readText(linesOf(text), { field: label });
  }
  if (input.opinion === "yes" || input.opinion === "unclear") add({ rule: "model", strength: "weak", text: input.opinion });

  const gaps: DangerousGoodsGap[] = [];
  if (!input.complete || input.pages.length === 0 || input.pages.every((p) => p.trim() === "")) gaps.push("text");
  if (input.articlesMissing === true) gaps.push("articles");
  const strongFirst = [...signs.filter((s) => s.strength === "strong"), ...signs.filter((s) => s.strength === "weak")];
  const state: DangerousGoodsState = strongFirst[0]?.strength === "strong" ? "found" : strongFirst.length > 0 ? "possible" : gaps.length > 0 ? "unreadable" : "none";
  return { state, signs: strongFirst.slice(0, MAX_SIGNS), gaps, ...(statement === undefined ? {} : { statement }) };
}
