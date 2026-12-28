/**
 * "What is still missing": the problems that keep the app from being saved,
 * above the preview, each a link to the field to fix (M3).
 */
import type { ReactNode } from "react";

import { useI18n } from "../../../i18n";
import { useBlockName } from "./context";
import { findBlock, type Screens } from "./model";
import { fieldLabel, type Problem, TABLE_FIELD_LABELS } from "./problems";

/** Plain text of each problem, in the author's language and with the author's names. */
export function useProblemText(screens: Screens): (problem: Problem) => string {
  const { t } = useI18n();
  const blockName = useBlockName();
  return ({ target }) => {
    switch (target.kind) {
      case "block": {
        const found = findBlock(screens, target.blockId);
        const block = found === undefined ? target.blockId : blockName(found.block);
        const key = target.field === undefined ? undefined : fieldLabel(target.field, found?.block.type);
        return key === undefined ? t("simple.problems.blockAny", { name: block }) : t("simple.problems.block", { name: block, field: t(key) });
      }
      case "screen": {
        const screen = screens.screens.find((s) => s.id === target.screenId);
        return t("simple.problems.screen", { screen: screen?.title === undefined || screen.title === "" ? target.screenId : screen.title });
      }
      case "table": {
        const table = (screens.tables ?? []).find((x) => x.name === target.table);
        const tableLabel = table?.label ?? target.table;
        if (target.column !== undefined) {
          const column = table?.columns.find((c) => c.name === target.column);
          const fieldKey = target.field === "label" ? "simple.data.columnName" : target.field === undefined ? undefined : TABLE_FIELD_LABELS[target.field];
          const names = { table: tableLabel, column: column?.label ?? t("simple.problems.unnamedColumn") };
          return fieldKey === undefined ? t("simple.problems.columnAny", names) : t("simple.problems.column", { ...names, field: t(fieldKey) });
        }
        return t("simple.problems.table", { table: tableLabel });
      }
      case "source":
        return t("simple.problems.source");
      case "voice": {
        const command = screens.voice?.commands?.find((c) => c.id === target.command);
        return command === undefined ? t("simple.problems.voice") : t("simple.problems.command", { phrase: command.phrases[0] ?? command.id });
      }
      case "display":
        return t("simple.problems.display");
      case "app":
        return t("simple.problems.other");
    }
  };
}

export function ProblemList({ problems, screens, onGo }: { readonly problems: readonly Problem[]; readonly screens: Screens; readonly onGo: (problem: Problem) => void }): ReactNode {
  const { t, tp } = useI18n();
  const text = useProblemText(screens);
  if (problems.length === 0) return null;
  return (
    <section className="simple-problems" aria-labelledby="simple-problems-title">
      <h3 id="simple-problems-title" className="simple-problems__title">
        {tp("simple.problems.title", problems.length)}
      </h3>
      <p className="meta">{t("simple.problems.intro")}</p>
      <ul className="simple-problems__list">
        {problems.map((problem) => (
          <li key={problem.path}>
            <button
              type="button"
              className="btn btn--link btn--sm simple-problems__go"
              onClick={() => {
                onGo(problem);
              }}
            >
              {text(problem)}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
