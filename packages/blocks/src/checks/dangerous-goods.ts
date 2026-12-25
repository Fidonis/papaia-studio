/**
 * Signs of dangerous goods in transport, as rules for `engine.ts` (ADR-0103).
 *
 * There is no list of substances here: a UN number is shown as it was written,
 * without a name, because the runtime ships no checked copy of the ADR table.
 */
import { questions, runCheck, type CheckInput, type CheckResult, type ColumnRule, type Hit, type PatternRule, type RuleSet } from "./engine.js";

/** Highest UN number the rules treat as assigned; a higher one is still shown as possible. */
const HIGHEST_UN = 3600;

// --------------------------------------------------------------------- rules
const CLASS = "(?:1\\.[1-6]|2\\.[1-3]|4\\.[1-3]|5\\.[12]|6\\.[12]|[1-9])[a-s]?";
const GROUP = "(?:iii|ii|i)";
const TUNNEL = "(?:b1000c|c5000d|b/d|b/e|c/d|c/e|d/e|[b-e])";
/** Not the start of a longer number, a decimal or a word. */
const END = "(?![\\w]|[.,]\\d)";

/** Words of the transport rules: they turn a vague sign on the same line into a clear one. */
const CONTEXT = /\b(?:adr|rid|imdg|iata|ggvseb?|gefahr\s?gut\w*|gefahrzettel|gefaehrliche\w*\s+gue?ter\w*|dangerous\s+goods|hazardous\s+(?:goods|materials?))\b/u;

const QUESTION = questions("\\b(?:gefahr\\s?gut|gefaehrliche\\s+gueter|adr|dangerous\\s+goods|hazardous(?:\\s+(?:goods|materials?))?)\\b");

/** Phrases that deny it. They only take themselves out: everything else on the line still counts. */
const DENIALS: readonly RegExp[] = [
  QUESTION.answeredNo,
  /\b(?:kein(?:e|en|er|erlei)?|nicht\s+als|ohne)\s+(?:(?:adr|rid)[- ]?)?(?:gefahr\s?gut|gefaehrliche\w*\s+(?:gueter\w*|stoffe?n?|ladung))\b/gu,
  /\bkein(?:e|en)?\s+(?:adr|rid)(?:[- ](?:gut|ware|transport))?\b/gu,
  /\b(?:gefahr\s?gut|gefaehrliche\s+gueter|adr|dangerous\s+goods|hazardous(?:\s+(?:goods|materials?))?)\s*(?:\([^)]{0,20}\))?\s*[:=?]\s*(?:nein|none|keine?s?|n\/a|entfaellt|no(?!\w|\.?\s*\d)|-\s*(?=$|\|))(?!\w|\s*(?:\[\s*\]|☐|□|\(\s*\)))/gu,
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

const PATTERNS: readonly PatternRule[] = [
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
];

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
      const digits = raw.replace(/\D/gu, (c) => LOOKALIKE[c] ?? c);
      if ((raw.match(/\d/gu) ?? []).length < 2) continue;
      const number = Number(digits);
      const after = line.slice(match.index + whole.length);
      // "UN1263-RAL" or "X-UN1263" may be an article; a letter that should be a digit may be a misreading.
      const clear = digits === raw && number >= 1 && number <= HIGHEST_UN && (word !== undefined || (!/^[-/_]?[A-Za-z0-9]/u.test(after) && !/[-/_]/u.test(before)));
      hits.push({ rule: "un_number", strength: clear ? "strong" : "weak", from: match.index + before.length, code: digits });
    }
  }
  for (const match of line.matchAll(UN_GAP)) hits.push({ rule: "un_unreadable", strength: "weak", from: match.index });
  for (const match of line.matchAll(/\bID\s?8000\b/gu)) hits.push({ rule: "un_number", strength: "strong", from: match.index });
  return hits;
}

// -------------------------------------------------------------------- tables
const COLUMNS: readonly ColumnRule[] = [
  { rule: "un_number", strength: "strong", head: /^\W*un\s*-?\s*(?:nr|no|nummer|number)?\W*$/u, cell: /^\W*(\d{4})\W*$/u },
  { rule: "un_unreadable", strength: "weak", head: /^\W*un\s*-?\s*(?:nr|no|nummer|number)?\W*$/u, cell: /\[\?\]/u },
  { rule: "adr_class", strength: "weak", head: /^\W*(?:adr[- ]?|gefahr(?:gut)?[- ]?)?(?:klasse|class)\W*$/u, cell: new RegExp(`^\\W*${CLASS}\\W*$`, "u") },
  { rule: "packing_group", strength: "weak", head: /^\W*(?:vg|pg|verpackungsgruppe|packing\s+group)\W*$/u, cell: new RegExp(`^\\W*${GROUP}\\W*$`, "u") },
  { rule: "tunnel_code", strength: "weak", head: /^\W*tunnel[\w -]*\W*$/u, cell: new RegExp(`^\\W*${TUNNEL}\\W*$`, "u") },
  { rule: "limited_quantity", strength: "weak", head: /^\W*(?:lq|limited\s+quantit(?:y|ies)|begrenzte\s+mengen?)\W*$/u, cell: /^\W*(?:ja|yes|x|lq|\d+(?:[.,]\d+)?\s*(?:l|kg|ml|g))\W*$/u },
  { rule: "declaration", strength: "strong", head: /^\W*(?:gefahrgut|adr|dangerous\s+goods|hazardous)\W*$/u, cell: /^\W*(?:ja|yes|x)\W*$/u },
];


/** Rules that a word of the transport rules on the same line turns into clear signs. */
const RAISED = new Set<string>(["adr_class", "packing_group", "tunnel_code", "limited_quantity"]);

const UN_LABEL = /\bun\b\s*[-_]?\s*(?:nr|no|nummer|number)?\b|\bun_(?:nr|no|number|nummer)\b/u;

export const DANGEROUS_GOODS: RuleSet = {
  patterns: PATTERNS,
  denials: DENIALS,
  harmless: HARMLESS,
  unanswered: QUESTION.unanswered,
  columns: COLUMNS,
  context: CONTEXT,
  raised: RAISED,
  yesLabel: /\b(?:gefahr\s?gut\w*|gefaehrliche\w*\s+gueter\w*|dangerous\s+goods|hazardous(?!\s+waste)(?:\s+\w+)?|adr)\b/u,
  codes: ({ line }) => unHits(line),
  rest: ({ line, asked, context, taken }) => {
    const hits: Hit[] = [];
    if (!taken.has("limited_quantity")) {
      const lq = /(^|[^\w-])LQ(?![\w-]|\s*\d{2,})/u.exec(line);
      if (lq !== null) hits.push({ rule: "limited_quantity", strength: context ? "strong" : "weak", from: lq.index });
    }
    // "ADR" alone may abbreviate an address; with anything else on the line it is counted there.
    if (!taken.has("declaration") && !taken.has("adr_class")) {
      const adr = /\badr\b(?!\s*[.:])/u.exec(asked);
      if (adr !== null && /\bADR\b/u.test(line)) hits.push({ rule: "declaration", strength: "weak", from: Math.max(0, line.indexOf("ADR")) });
    }
    return hits;
  },
  // The number may stand below its name.
  below: (line, next) => {
    if (!/(?:^|[^A-Za-z0-9])UN\s*-?\s*(?:Nr|No|Nummer|Number)?\.?\s*:?\s*$/iu.test(line)) return undefined;
    const code = /^\s*(\d{4})(?!\d)/u.exec(next)?.[1];
    return code === undefined ? undefined : { rule: "un_number", strength: "strong", from: 0, code };
  },
  field: (label, text) => {
    const code = UN_LABEL.test(label) ? /^\D*(\d{4})\D*$/u.exec(text)?.[1] : undefined;
    return code === undefined ? [] : [{ rule: "un_number", strength: "strong", from: 0, code }];
  },
};

export function checkDangerousGoods(input: CheckInput): CheckResult {
  return runCheck(DANGEROUS_GOODS, input);
}
