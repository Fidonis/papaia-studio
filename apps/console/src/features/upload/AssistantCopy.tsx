/**
 * Copying the chat-assistant instruction (see `prompt.ts`), once for a single
 * finding and once for every finding of the report.
 *
 * Clipboard access can be refused (permissions, an embedded browser). Then the
 * instruction is shown in a text block so the person can still select and copy
 * it by hand instead of being left with an error.
 */
import { createContext, type ReactNode, useContext, useState } from "react";

import type { FixHint } from "../../api/contract02";
import { useRead } from "../../api/queries";
import type { CheckFinding } from "../../api/types";
import { Button } from "../../components/Button";
import { CodeBlock } from "../../components/CodeBlock";
import { useI18n } from "../../i18n";
import { buildAssistantPrompt, promptItems, RULES_FALLBACK } from "./prompt";

/** Builds the instruction for some findings of the current report. */
export type InstructionFor = (findings: readonly CheckFinding[]) => string;

const InstructionContext = createContext<InstructionFor | null>(null);

/** Core text for `key`, or `null` when the core catalogue does not have it (yet). */
export function useCoreText(): (key: string | null | undefined) => string | null {
  const { core, t } = useI18n();
  const generic = t("errors.generic");
  return (key) => {
    const text = core(key);
    return text === generic ? null : text;
  };
}

/** The fix that belongs to a finding (same code, file and line). */
export function fixFor(finding: CheckFinding, fixes: readonly FixHint[]): FixHint | undefined {
  return fixes.find((fix) => fix.code === finding.code && fix.file === (finding.file ?? "") && fix.line === finding.line)
    ?? fixes.find((fix) => fix.code === finding.code && fix.file === (finding.file ?? "") && finding.line === null);
}

/** Provides the instruction builder for one report; the prompt pack is fetched once in the interface language. */
export function InstructionProvider({ findings, fixes, children }: {
  readonly findings: readonly CheckFinding[];
  readonly fixes: readonly FixHint[];
  readonly children: ReactNode;
}): ReactNode {
  const { t, locale } = useI18n();
  const coreText = useCoreText();
  const pack = useRead("promptPack", [locale]);
  const build: InstructionFor = (chosen) => buildAssistantPrompt(
    promptItems(chosen, findings, {
      coreText,
      location: (file, line) => (line === null ? file : t("upload.fileLine", { file, line })),
      fixFor: (finding) => fixFor(finding, fixes),
    }),
    pack.data?.markdown ?? null,
    {
      intro: t("upload.assistant.prompt.intro"),
      problem: t("upload.assistant.prompt.problem"),
      howTo: t("upload.assistant.prompt.howTo"),
      hosts: t("upload.assistant.prompt.hosts"),
      rules: t("upload.assistant.prompt.rules"),
      rulesFallback: RULES_FALLBACK[locale],
      closing: t("upload.assistant.prompt.closing"),
    },
  );
  return <InstructionContext.Provider value={build}>{children}</InstructionContext.Provider>;
}

/**
 * Button "Copy instruction for your chat assistant" for `findings`. After
 * copying it says what to do next (paste, then upload the corrected files);
 * the note is a polite live region so screen readers hear it too.
 */
export function CopyInstruction({ findings, label, variant = "secondary" }: {
  readonly findings: readonly CheckFinding[];
  readonly label?: string;
  readonly variant?: "primary" | "secondary";
}): ReactNode {
  const { t } = useI18n();
  const build = useContext(InstructionContext);
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  const [text, setText] = useState("");
  if (build === null || findings.length === 0) return null;
  const copy = (): void => {
    const instruction = build(findings);
    setText(instruction);
    const clipboard = navigator.clipboard as Clipboard | undefined;
    if (clipboard === undefined) {
      setState("failed");
      return;
    }
    clipboard.writeText(instruction).then(() => { setState("copied"); }, () => { setState("failed"); });
  };
  return (
    <div className="assistant-copy">
      <Button size="sm" variant={variant} icon={state === "copied" ? "check" : "copy"} onClick={copy}>
        {label ?? t("upload.assistant.copyOne")}
      </Button>
      <p className="meta assistant-copy__note" role="status">
        {state === "copied" ? t("upload.assistant.copied") : state === "failed" ? t("upload.assistant.copyFailed") : ""}
      </p>
      {state === "failed" ? <CodeBlock code={text} title={t("upload.assistant.instruction")} wrap maxHeight="16rem" copyable={false} /> : null}
    </div>
  );
}
