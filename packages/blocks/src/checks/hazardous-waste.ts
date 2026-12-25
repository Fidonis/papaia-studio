/**
 * Signs of hazardous waste, as rules for `engine.ts` (ADR-0103): codes of the
 * European list of waste, and words on asbestos, tar and other pollutants.
 *
 * The asterisk of a hazardous code is small and easily lost in reading. A code
 * without one is therefore looked up in the list: it is settled only when the
 * list holds that very code as one that never has an asterisk. A code the list
 * does not hold is a vague sign, because a digit may be misread.
 *
 * Hazardous waste and dangerous goods are two questions with two answers: most
 * asbestos waste is the one and, packed properly, not the other.
 */
import { questions, runCheck, type CheckInput, type CheckResult, type ColumnRule, type Hit, type LineView, type PatternRule, type RuleSet } from "./engine.js";
import { WASTE_CODES, WASTE_GROUPS } from "./waste-codes.js";

const WASTE = "gefaehrlich\\w*\\s+abf(?:a|ae)ll\\w*|hazardous\\s+wastes?";
/** What a waste code is called: "AVV", "Abfallschlüssel", "ASN", "EAK", "EWC", "LoW code". */
const NAME = "(?:avv|abfall(?:schluessel|code|art\\w*|verzeichnis\\w*)(?:[- ]?(?:nr|nummer|no)\\b)?|asn|eak|ewc|low[- ]code|waste\\s+codes?|european\\s+waste\\s+catalogue)";
const CONTEXT = new RegExp(`\\b${NAME}\\b|\\b(?:${WASTE})\\b`, "u");

const QUESTION = questions(`\\b(?:${WASTE}|asbest(?:os)?(?:haltig)?)\\b`);

const DENIALS: readonly RegExp[] = [
  QUESTION.answeredNo,
  new RegExp(`\\b(?:kein\\w*|nicht|ohne|no|not(?:\\s+a)?|non)[- ]+(?:${WASTE})\\b`, "gu"),
  new RegExp(`\\b(?:${WASTE})\\s*[:=?]\\s*(?:nein|none|keine?r?|n/a|entfaellt|no(?!\\w))(?!\\w|\\s*(?:\\[\\s*\\]|[☐□]|\\(\\s*\\)))`, "gu"),
  /\bnon[- ]?hazardous(?:\s+wastes?)?\b/gu,
  /\b(?:asbest|teer|pcb|pak)[- ]?frei\w*(?!\s*[:?])/gu,
  /\b(?:frei\s+von|ohne|kein(?:e|en|erlei)?|free\s+(?:of|from)|no|without)\s+(?:asbest\w*|teer\w*|tar\b|coal\s+tar\b)/gu,
  /\b(?:asbestos|tar|pcb)[- ]free\b/gu,
  /\bnicht\s+(?:asbest|teer)haltig\w*/gu,
  /\basbest(?:os)?\s*[:=]?\s*(?:nein|negativ|negative|nicht\s+(?:nachgewiesen|nachweisbar|enthalten)|not\s+(?:detected|present|found)|n\.\s?n\.|no(?!\w))(?!\s*(?:\[\s*\]|[☐□]))/gu,
];

const CODE = "\\d\\d[ .]?\\d\\d[ .]?\\d\\d\\s?\\*?";
const CODES = `${CODE}(?:\\s*(?:,|und|oder|and|or|bis|to)\\s*${CODE})*`;
const HARMLESS: readonly RegExp[] = [
  // The list describes a code by others: "mit Ausnahme derjenigen, die unter 17 06 01 und 17 06 03 fallen".
  new RegExp(`\\b(?:mit\\s+ausnahme\\s+de\\w+(?:\\s*,?\\s*(?:die|der|das|welche\\w*))?\\s+unter|(?:other\\s+than|except|excluding)\\s+those\\s+mentioned\\s+in|ausser|other\\s+than|except)\\s+${CODES}(?:\\s+(?:fallen|faellt|genannt\\w*))?`, "gu"),
  // The same sentence broken over two lines of the paper.
  new RegExp(`(?:\\bunter\\s+)?${CODES}\\s+(?:fallen|faellt)\\b|^\\s*(?:mentioned\\s+)?in\\s+${CODES}`, "gu"),
  // The legend of a form: "* = gefährlicher Abfall", "(* hazardous waste)".
  new RegExp(`(?:^|[(|])\\s*(?:mit\\s+|with\\s+)?[*]\\s*[)=:-]*\\s*(?:${WASTE})[^|)]*`, "gu"),
  /\bteer\s?(?:kuechen?|frei\w*)\b/gu,
];

const PATTERNS: readonly PatternRule[] = [
  { rule: "asbestos", strength: "strong", find: /\b\w*asbest(?!frei)\w*|\btrgs\s?519\b|\beternit\w*/gu },
  { rule: "asbestos", strength: "weak", find: /\bfaserzement\w*|\bfib(?:re|er)[- ]cement\b|\bfloor\s?flex\w*/gu },
  { rule: "tar", strength: "strong", find: /\b(?:stein)?kohle(?:n)?teer\w*|\bteer(?:haltig|pappe|kork|oel|pech|asphalt)\w*|\bpechhaltig\w*|\bcoal\s+tar\b|\btar[- ](?:containing|bound)\b|\b(?:containing|contains)\s+(?:coal\s+)?tar\b|\btar(?:red)?\s+(?:paper|board|felt|products?)\b/gu },
  { rule: "tar", strength: "weak", find: /\bteer(?:rest\w*|schicht\w*|decke\w*|bahn\w*|klumpen|abfaell\w*)?\b|\btar\b|\bcarbolineum\b|\bkreosot\w*|\bcreosote\b|\bdachpappe\w*|\broofing\s+felt\b/gu },
  { rule: "declaration", strength: "strong", find: new RegExp(`\\b(?:${WASTE})\\b|\\bsonder(?:abf(?:a|ae)ll|muell)\\w*|\\bbesonders\\s+ueberwachungsbeduerftig\\w*`, "gu") },
  { rule: "declaration", strength: "weak", find: /\b(?:special\s+wastes?|begleitschein\w*|uebernahmeschein\w*|entsorgungsnachweis\w*|sammelentsorgungsnachweis\w*|hazardous\s+properties|gefahrenrelevante\w*\s+eigenschaft\w*)\b/gu },
  { rule: "hazard_word", strength: "weak", find: /\b(?:pcb|pak|pah|pcp|hbcd|pfas|kmf|kuenstliche\w*\s+mineralfaser\w*|altoel\w*|waste\s+oils?|quecksilber\w*|mercury|lithium\w*|batterien?|batteries|battery|akkus?|leuchtstoff\w*|fluorescent\s+tubes?|(?:schadstoff)?belastet\w*|schadstoffhaltig\w*|kontaminiert\w*|contaminated|verunreinigt\w*|holzschutzmittel\w*|altholz\s*(?:kategorie\s*)?a?\s?(?:iv|4)|a\s?iv[- ]holz)\b/gu },
  { rule: "hazard_statement", strength: "weak", find: /\bhp\s?(?:1[0-5]|[1-9])\b(?!\s*(?:kw|ps|motor|engine|laser\w*))/gu },
];

// ---------------------------------------------------------------- waste codes
/** Two digits, or letters that look like digits. */
const PAIR = "[0-9oilsb]{2}";
const STAR = "[*＊∗✱⁎]";
/** Group 1 is what stands before: no longer number, date or word. (No lookbehind: older Safari cannot read it.) */
const FOUND = new RegExp(`(^|[^\\w.,:/+-])(${STAR}\\s?)?(${PAIR})([ .-]?)(${PAIR})\\4(${PAIR})(?!\\w|[.,:/-]\\d)(\\s?${STAR})?`, "gu");
const GAP = /(?:^|[^\w])\d[\d ]{0,6}\[\?\]/gu;
const NAMED = new RegExp(`\\b${NAME}[^\\d|]{0,14}$`, "u");
const LOOKALIKE: Readonly<Record<string, string>> = { o: "0", i: "1", l: "1", s: "5", b: "8" };

/** `17 06 05` as people write it. */
export function wasteCode(code: string): string {
  return code.replace(/^(\d\d)(\d\d)(\d\d)$/u, "$1 $2 $3");
}

function codeHits({ asked, place, context, pageContext }: Omit<LineView, "taken">): Hit[] {
  const hits: Hit[] = [];
  FOUND.lastIndex = 0;
  for (let match = FOUND.exec(asked); match !== null; match = FOUND.exec(asked)) {
    const [, edge = "", before, a = "", gap = "", b = "", c = "", after] = match;
    const at = match.index + edge.length;
    // A quantity in front must not swallow the code: "12 17 06 05".
    FOUND.lastIndex = at + (before ?? "").length + 2;
    const raw = a + b + c;
    if (raw.replace(/\D/gu, "").length < 4) continue;
    const code = raw.replace(/\D/gu, (x) => LOOKALIKE[x] ?? x);
    const clear = code === raw;
    const star = before !== undefined || after !== undefined;
    const named = NAMED.test(asked.slice(0, at));
    // "170605" may be any number and "17.06.05" a date, unless something says otherwise.
    const isCode = star || named || (gap === " " ? clear || context : pageContext);
    if (!isCode) continue;
    const from = place(at);
    const listed = WASTE_CODES.get(code);
    if (star && (named || WASTE_GROUPS.has(code.slice(0, 4)))) hits.push({ rule: "waste_code", strength: clear ? "strong" : "weak", from, code });
    else if (listed === true) hits.push({ rule: "waste_code_star", strength: clear && (named || context || pageContext) ? "strong" : "weak", from, code });
    else if (listed === undefined ? named || WASTE_GROUPS.has(code.slice(0, 4)) : !clear) hits.push({ rule: "waste_code_unclear", strength: "weak", from, code });
  }
  if (context || pageContext) {
    for (const match of asked.matchAll(GAP)) hits.push({ rule: "waste_code_unclear", strength: "weak", from: place(match.index) });
  }
  return hits;
}

const COLUMNS: readonly ColumnRule[] = [
  { rule: "declaration", strength: "strong", head: new RegExp(`^\\W*(?:${WASTE}|gefaehrlich|hazardous)\\W*$`, "u"), cell: /^\W*(?:ja|yes|x)\W*$/u },
  { rule: "asbestos", strength: "strong", head: /^\W*asbest(?:os)?(?:haltig)?\W*$/u, cell: /^\W*(?:ja|yes|x|positiv|positive)\W*$/u },
];

const LABEL = new RegExp(`\\b${NAME}`, "u");

export const HAZARDOUS_WASTE: RuleSet = {
  patterns: PATTERNS,
  denials: DENIALS,
  harmless: HARMLESS,
  unanswered: QUESTION.unanswered,
  columns: COLUMNS,
  context: CONTEXT,
  raised: new Set(),
  yesLabel: new RegExp(`\\b(?:${WASTE}|asbest\\w*)`, "u"),
  codes: codeHits,
  field: (label, text) => {
    if (!LABEL.test(label.replace(/_/gu, " "))) return [];
    // A number column drops the zero of "03 01 04".
    const asked = `avv ${text.trim().toLowerCase().replace(/^(\d{5})$/u, "0$1")}`;
    return codeHits({ line: asked, asked, place: () => 0, context: true, pageContext: true });
  },
};

export function checkHazardousWaste(input: CheckInput): CheckResult {
  return runCheck(HAZARDOUS_WASTE, input);
}
