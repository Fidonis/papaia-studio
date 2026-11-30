/**
 * Fixed texts and rules of the contract kit for empty, loading and error
 * states (interface specification, patterns 6 to 8; PLT-07, PLT-73, PLT-76).
 *
 * `kit-messages.json` is generated from the vendored kit by
 * `scripts/export_core_messages.py`; the console never translates these texts
 * itself, so every module shows the same words for the same situation.
 */
import data from "./kit-messages.json";
import type { Locale } from "./locale";

type LocaleTexts = (typeof data)["de"];

/** A kit code listed in the kit's error table (or one of its aliases). */
export type KitCode = keyof typeof data.classes;
/** A consequence sentence of the kit's closed list. */
export type Consequence = keyof LocaleTexts["consequences"];
/** A state text key of the kit, for example `no_access.title`. */
export type KitStateKey = keyof LocaleTexts["states"];
/** A pattern text key the console uses, for example `loading_slow`. */
export type KitPatternKey = keyof LocaleTexts["patterns"];

const TEXTS: Readonly<Record<Locale, LocaleTexts>> = { de: data.de, en: data.en };
const CLASSES: Readonly<Record<string, string>> = data.classes;
const CODES: Readonly<Record<Locale, Readonly<Record<string, { what: string; todo: string; consequence?: string }>>>> = {
  de: data.de.codes,
  en: data.en.codes,
};

/** Generic code whose class and texts apply to every code the kit does not know. */
export const GENERIC_CODE = data.generic_code as KitCode;

/** Times of pattern 7 (milliseconds). */
export const KIT_TIMING = {
  indicatorDelayMs: data.timing.loading_indicator_delay_ms,
  slowAfterMs: data.timing.loading_slow_after_s * 1000,
  abortAfterMs: data.timing.loading_abort_after_s * 1000,
} as const;

/** True when `code` is listed in the kit's error table. */
export function isKitCode(code: string): code is KitCode {
  return Object.hasOwn(CLASSES, code);
}

/** Error class of a kit code; unknown codes get the class of the generic code. */
export function kitClass(code: string): string {
  return CLASSES[code] ?? CLASSES[GENERIC_CODE] ?? "internal_error";
}

/** Replaces `{name}` placeholders; every value is plain text and React escapes it. */
export function kitFill(template: string, values: Readonly<Record<string, string>> = {}): string {
  return template.replace(/\{([a-z_]+)\}/gu, (match, name: string) => values[name] ?? match);
}

/** Label of part 3 of a message ("Kennung" / "Reference"). */
export function referenceLabel(locale: Locale): string {
  return TEXTS[locale].reference_label;
}

/** The contact point named when the installation configured none. */
export function contactDefault(locale: Locale): string {
  return TEXTS[locale].contact_default;
}

/** Title of an error class ("Dienst nicht erreichbar" ...). */
export function kitTitle(locale: Locale, errorClass: string): string {
  const titles: Readonly<Record<string, string>> = TEXTS[locale].titles;
  return titles[errorClass] ?? titles[kitClass(GENERIC_CODE)] ?? "";
}

/** A consequence sentence of the closed list. */
export function consequenceText(locale: Locale, key: Consequence): string {
  return TEXTS[locale].consequences[key];
}

/**
 * The phrase that names a role in a kit todo ("mit der Rolle {role}"). When
 * the failure names no role, the sentence is used without it: "Bitten Sie
 * eine zweite Person um die Prüfung." instead of a gap.
 */
const ROLE_PHRASE: Readonly<Record<Locale, RegExp>> = {
  de: /\s+mit der Rolle \{role\}/u,
  en: /\s+with the role \{role\}/u,
};

/** Parts 1 and 2 of a kit code: what happened, its consequence key, what to do. */
export function kitCodeText(
  locale: Locale,
  code: string,
  values: { readonly contact?: string; readonly role?: string } = {},
): { readonly what: string; readonly todo: string; readonly consequence: Consequence | null } {
  const entry = CODES[locale][isKitCode(code) ? code : GENERIC_CODE] ?? { what: "", todo: "" };
  const contact = values.contact ?? contactDefault(locale);
  const role = values.role ?? "";
  let todo = entry.todo;
  if (role === "" && todo.includes("{role}")) {
    todo = todo.replace(ROLE_PHRASE[locale], "");
    // A kit sentence the phrase does not match falls back to the contact point.
    if (todo.includes("{role}")) todo = kitFill(TEXTS[locale].states["no_access.todo"], { contact });
  }
  return {
    what: entry.what,
    todo: kitFill(todo, { contact, role }),
    consequence: (entry.consequence ?? null) as Consequence | null,
  };
}

/** A state text (`states.<lang>.yaml`) with its placeholders filled. */
export function kitState(locale: Locale, key: KitStateKey, values: Readonly<Record<string, string>> = {}): string {
  return kitFill(TEXTS[locale].states[key], values);
}

/** A pattern text (`patterns.<lang>.yaml`). */
export function kitPattern(locale: Locale, key: KitPatternKey): string {
  return TEXTS[locale].patterns[key];
}

const ASCII_LETTER = /[A-Za-z]/;
/** Escapes that mean the same with and without case folding (no letters follow them). */
const CASELESS_ESCAPE = /[bBdDwWsS]|[^A-Za-z0-9]/;

/**
 * The kit writes its patterns for Python's `re`, which knows scoped flag groups
 * such as `(?i:https?://)`. Engines without regular expression modifiers
 * (Node 22 and older browsers) reject them, so every `(?i:...)` group becomes a
 * plain group whose ASCII letters match both cases (`[hH][tT]...`). Any other
 * flag group, an escape that carries letters or a character class with letters
 * inside such a group is refused instead of being translated loosely.
 */
export function jsPattern(source: string): string {
  let out = "";
  const groups: boolean[] = [];
  let inClass = false;
  for (let i = 0; i < source.length; i += 1) {
    const caseless = groups.includes(true);
    const ch = source.charAt(i);
    if (ch === "\\") {
      const next = source[i + 1] ?? "";
      if (caseless && !CASELESS_ESCAPE.test(next)) {
        throw new Error(`kit pattern: escape \\${next} inside (?i:...) is not supported`);
      }
      out += ch + next;
      i += 1;
    } else if (inClass) {
      if (caseless && ASCII_LETTER.test(ch)) {
        throw new Error("kit pattern: a character class with letters inside (?i:...) is not supported");
      }
      if (ch === "]") inClass = false;
      out += ch;
    } else if (ch === "[") {
      inClass = true;
      out += ch;
    } else if (ch === "(") {
      const flags = /^\(\?([A-Za-z-]+)[:)]/.exec(source.slice(i));
      if (flags === null) {
        groups.push(false);
        out += ch;
      } else if (flags[1] === "i" && source[i + 3] === ":") {
        groups.push(true);
        out += "(?:";
        i += 3;
      } else {
        throw new Error(`kit pattern: flag group (?${flags[1] ?? ""}...) is not supported`);
      }
    } else if (ch === ")") {
      groups.pop();
      out += ch;
    } else if (caseless && ASCII_LETTER.test(ch)) {
      out += `[${ch.toLowerCase()}${ch.toUpperCase()}]`;
    } else {
      out += ch;
    }
  }
  return out;
}

const FORBIDDEN = data.forbidden_patterns.map((p) => ({
  id: p.id,
  regex: new RegExp(jsPattern(p.regex), p.ignore_case ? "iu" : "u"),
}));

/**
 * Ids of the kit's forbidden patterns that `text` matches (status code alone,
 * stack trace, key name, markup ...). Parts 1 and 2 of a message and every
 * visible state text must give an empty list.
 */
export function forbiddenPatterns(text: string): readonly string[] {
  return FORBIDDEN.filter((p) => p.regex.test(text)).map((p) => p.id);
}
