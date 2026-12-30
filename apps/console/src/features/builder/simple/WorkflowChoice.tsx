/**
 * "Start workflow" names its workflow before it is added (SK-7): with more than
 * one workflow to choose from, nothing is picked for the author. A short
 * dialog asks which one, and says what to do when the right one is missing.
 * With a single workflow the block takes it, as before.
 */
import { type ReactNode, useState } from "react";

import { Button } from "../../../components/Button";
import { Dialog } from "../../../components/Dialog";
import { SelectField } from "../../../components/Form";
import { useI18n } from "../../../i18n";
import { NO_PROCESSES, type ProcessStart, startOf } from "../processes/api";
import { useEditor } from "./context";

export interface WorkflowChoice {
  /** Asks for the workflow when there is a choice; `false` when the caller goes on with the only one. */
  readonly ask: (go: (start: ProcessStart) => void) => boolean;
  readonly dialog: ReactNode;
}

export function useWorkflowChoice(): WorkflowChoice {
  const { t, locale } = useI18n();
  const { processes = NO_PROCESSES } = useEditor();
  const [pending, setPending] = useState<{ readonly go: (start: ProcessStart) => void } | undefined>();
  const [chosen, setChosen] = useState("");
  const offered = processes.items.filter((p) => p.unsupported.length === 0);
  const close = (): void => {
    setPending(undefined);
    setChosen("");
  };
  const ask = (go: (start: ProcessStart) => void): boolean => {
    if (processes.state !== "ready" || offered.length < 2) return false;
    setChosen("");
    setPending({ go });
    return true;
  };
  const process = offered.find((p) => p.workflow === chosen);
  const dialog = (
    <Dialog
      open={pending !== undefined}
      title={t("simple.process.chooseFirst")}
      onClose={close}
      size="sm"
      footer={
        <Button
          variant="primary"
          disabled={process === undefined}
          onClick={() => {
            if (process === undefined || pending === undefined) return;
            const { go } = pending;
            close();
            go(startOf(process, locale));
          }}
        >
          {t("simple.process.add")}
        </Button>
      }
    >
      <div className="stack-sm">
        <SelectField
          label={t("simple.process.choose")}
          hint={t("simple.process.chooseHint")}
          value={chosen}
          emptyLabel={t("simple.process.chooseEmpty")}
          options={offered.map((p) => ({ value: p.workflow, label: p.target === null ? t("simple.process.notEnabled", { title: p.title[locale] }) : p.title[locale] }))}
          onChange={setChosen}
        />
        <p className="meta">{t("simple.process.missing")}</p>
      </div>
    </Dialog>
  );
  return { ask, dialog };
}
