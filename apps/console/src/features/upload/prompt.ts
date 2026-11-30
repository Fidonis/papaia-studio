/**
 * "Copy instruction for your chat assistant" (contract §4 M5, §5 S3).
 *
 * Most people who upload an app did not write its code: a chat assistant did.
 * For them a code example is no help; what helps is a text they can paste
 * back into that assistant. The instruction contains the platform's build
 * rules (the same prompt pack the builder offers under "Build rules") and the
 * findings with file, line, what is wrong and how the platform wants it done.
 * The person then uploads the corrected files into the same draft, and the
 * server checks them again.
 *
 * The text is written in the interface language, because the person reads it
 * too and most assistants answer in the language they are addressed in. If
 * the prompt pack cannot be loaded, a short built-in summary of the rules
 * takes its place, so copying never fails for that reason.
 */
import type { FixHint } from "../../api/contract02";
import type { CheckFinding } from "../../api/types";
import type { Locale } from "../../i18n";
import { foldedHosts } from "./findings";

/** One finding as the assistant reads it. */
export interface PromptItem {
  readonly location: string | null;
  readonly title: string;
  readonly problem: string | null;
  readonly howTo: string | null;
  readonly hosts: readonly string[];
}

/**
 * Built-in summary of the build rules, used when the prompt pack cannot be
 * loaded. Like the prompt pack it is an instruction for the chat assistant
 * and names the SDK calls, browser interfaces and attributes the code has to
 * use or avoid, so it is kept next to the prompt and not in the catalogues of
 * interface texts.
 */
export const RULES_FALLBACK: Readonly<Record<Locale, string>> = {
  de: "- Daten nur über das Plattform-SDK lesen und schreiben (studio.data.view, studio.data.call, studio.store); keine eigenen Netzwerkaufrufe (fetch, XMLHttpRequest, WebSocket).\n- Kein Browser-Speicher (localStorage, sessionStorage, IndexedDB); stattdessen studio.store.\n- Kein Skript direkt im HTML und keine Attribute wie onclick; Code in .js-Dateien, geladen mit <script type=\"module\" src=\"...\">, Ereignisse mit addEventListener.\n- Kein innerHTML; Elemente mit document.createElement erzeugen und textContent setzen.\n- Nichts aus dem Internet laden; Bibliotheken nur aus dem Ordner vendor/.",
  en: "- Read and write data only through the platform SDK (studio.data.view, studio.data.call, studio.store); no network calls of your own (fetch, XMLHttpRequest, WebSocket).\n- No browser storage (localStorage, sessionStorage, IndexedDB); use studio.store instead.\n- No script directly in the HTML and no attributes such as onclick; put code in .js files loaded with <script type=\"module\" src=\"...\">, and attach events with addEventListener.\n- No innerHTML; create elements with document.createElement and set textContent.\n- Load nothing from the internet; libraries only from the vendor/ folder.",
};

/** Localized frame of the instruction. */
export interface PromptTexts {
  readonly intro: string;
  readonly problem: string;
  readonly howTo: string;
  readonly hosts: string;
  readonly rules: string;
  readonly rulesFallback: string;
  readonly closing: string;
}

/** Builds the plain-text instruction from findings that are already put into words. */
export function buildAssistantPrompt(items: readonly PromptItem[], rules: string | null, texts: PromptTexts): string {
  const lines: string[] = [texts.intro, ""];
  items.forEach((item, index) => {
    const head = item.location === null ? item.title : `${item.location}: ${item.title}`;
    lines.push(`${String(index + 1)}. ${head}`);
    if (item.problem !== null && item.problem !== item.title) lines.push(`   ${texts.problem}: ${item.problem}`);
    if (item.howTo !== null) lines.push(`   ${texts.howTo}: ${item.howTo}`);
    if (item.hosts.length > 0) lines.push(`   ${texts.hosts}: ${item.hosts.join(", ")}`);
  });
  lines.push("", `${texts.rules}:`, "", (rules ?? texts.rulesFallback).trim(), "", texts.closing);
  return lines.join("\n");
}

/** Everything needed to put one finding into words. */
export interface ItemWords {
  readonly coreText: (key: string | null | undefined) => string | null;
  readonly location: (file: string, line: number | null) => string;
  readonly fixFor: (finding: CheckFinding) => FixHint | undefined;
}

/** Turns findings into prompt items; `all` is the full report, for addresses folded into network findings. */
export function promptItems(findings: readonly CheckFinding[], all: readonly CheckFinding[], words: ItemWords): readonly PromptItem[] {
  return findings.map((finding) => {
    const fix = words.fixFor(finding);
    const problem = words.coreText(finding.message_key);
    return {
      location: finding.file === null || finding.file === "" ? null : words.location(finding.file, finding.line),
      title: words.coreText(fix?.title_key) ?? problem ?? finding.code,
      problem,
      howTo: words.coreText(fix?.explain_key),
      hosts: foldedHosts(finding, all),
    };
  });
}
