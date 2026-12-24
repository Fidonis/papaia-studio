/**
 * Inspectors of "Start process" and "My requests" (ADR-0095): the author
 * chooses a process of papaia Flow, takes over its fields and edits only
 * texts. A process that is not enabled for apps yet can be requested here; a
 * process that has changed is taken over again. Without Flow the block keeps
 * its settings, and one sentence says why nothing can be chosen.
 */
import { type ReactNode, useId } from "react";

import { useWrite } from "../../../api/queries";
import { Button } from "../../../components/Button";
import { Alert } from "../../../components/Feedback";
import { SelectField, TextField } from "../../../components/Form";
import { useI18n } from "../../../i18n";
import { fieldsOf, type FlowProcess, hasChanged, NO_PROCESSES, processOf, startOf, targetOf } from "../processes/api";
import { useBlockName, useDefaultTexts, useEditor } from "./context";
import { type Patch, usePatch } from "./fields";
import { addBlock, compact, findBlock, processTargets, type RequestsBlock, updateBlock, type WorkflowBlock, type WorkflowField } from "./model";
import { fieldId } from "./RequiredText";

const optional = (value: string): string | undefined => (value.trim() === "" ? undefined : value);

/** Whether the block no longer says what the process asks for. */
export function isOutdated(block: WorkflowBlock, process: FlowProcess): boolean {
  return process.unsupported.length === 0 && (block.target !== targetOf(process) || hasChanged(process, block.fields ?? []));
}

/** What keeps the process blocks of an app from working, for the light above the workspace. */
export function useProcessWarnings(): (blocks: readonly { readonly type: string }[], processes: readonly FlowProcess[]) => string[] {
  const { t } = useI18n();
  const blockName = useBlockName();
  return (blocks, processes) =>
    (blocks as readonly (WorkflowBlock | { readonly type: "" })[]).flatMap((block) => {
      if (block.type !== "workflow") return [];
      const process = processOf(processes, block.target);
      if (process === undefined) return [];
      if (process.target === null) return [t("simple.process.warnEnable", { name: blockName(block) })];
      return isOutdated(block, process) ? [t("simple.process.warnChanged", { name: blockName(block) })] : [];
    });
}

function Enabling({ process }: { readonly process: FlowProcess }): ReactNode {
  const { t, date } = useI18n();
  const request = useWrite("requestFlowEnabling");
  const requested = process.requested || request.isSuccess;
  // The answer to the last request, so nobody asks again without knowing it.
  const answer = process.declined ?? null;
  return (
    <Alert
      tone="info"
      live="polite"
      actions={
        requested ? undefined : (
          <Button
            size="sm"
            busy={request.isPending}
            onClick={() => {
              request.mutate([process.workflow]);
            }}
          >
            {t("simple.process.enable")}
          </Button>
        )
      }
    >
      <p>{t("simple.process.enableText")}</p>
      {answer === null || requested ? null : (
        <p>
          {t(answer.expired ? "simple.process.expired" : "simple.process.declined", { date: date(answer.at) })}
          {answer.reason === null ? null : ` ${t("simple.process.declinedReason", { reason: answer.reason })}`}
        </p>
      )}
      {requested ? <p>{t("simple.process.requested")}</p> : null}
      {request.isError ? <p>{t("simple.process.enableFailed")}</p> : null}
    </Alert>
  );
}

function FieldLabels({ block }: { readonly block: WorkflowBlock }): ReactNode {
  const { t } = useI18n();
  const patch = usePatch(block);
  const id = useId();
  const fields = block.fields ?? [];
  if (fields.length === 0) return null;
  const set = (name: string, label: string | undefined): void => {
    patch(t("simple.process.fields"), {
      fields: fields.map((f): WorkflowField => {
        return f.name === name ? compact({ ...f, label }) : f;
      }),
    });
  };
  return (
    <fieldset className="simple-fieldset" aria-describedby={`${id}-hint`}>
      <legend>{t("simple.process.fields")}</legend>
      <p id={`${id}-hint`} className="meta">
        {t("simple.process.fieldsHint")}
      </p>
      {fields.map((f, i) => {
        const type = t(`simple.process.fieldTypes.${f.type}`);
        return (
          <TextField
            key={f.name}
            id={fieldId(block.id, "fields", i)}
            label={t("simple.process.fieldLabel", { name: f.name })}
            hint={f.required === true ? t("simple.process.fieldRequired", { type }) : type}
            value={f.label ?? ""}
            maxLength={120}
            onChange={(v) => {
              set(f.name, optional(v));
            }}
          />
        );
      })}
    </fieldset>
  );
}

/** "My requests" for the process of this block, when the app has none yet. */
function OfferRequests({ block }: { readonly block: WorkflowBlock }): ReactNode {
  const { t } = useI18n();
  const { screens, change, added } = useEditor();
  const texts = useDefaultTexts();
  if (screens.screens.some((s) => s.blocks.some((b) => b.type === "requests" && b.target === block.target))) return null;
  const step = t("simple.history.added", { name: t("simple.blocks.requests") });
  return (
    <div className="stack-sm">
      <p className="meta">{t("simple.process.noRequests")}</p>
      <Button
        size="sm"
        icon="plus"
        onClick={() => {
          let id: string | undefined;
          change(
            step,
            (s) => {
              const here = findBlock(s, block.id);
              if (here === undefined) return s;
              const next = addBlock(s, here.screen.id, "requests", texts, here.index + 1, { target: block.target, title: "", fields: [] });
              id = next.id;
              const made = findBlock(next.screens, next.id);
              // Of this process, also when the app starts others as well.
              return made?.block.type === "requests" ? updateBlock(next.screens, { ...made.block, target: block.target }) : next.screens;
            },
            { separate: true },
          );
          if (id !== undefined) added?.(id, step);
        }}
      >
        {t("simple.process.addRequests")}
      </Button>
    </div>
  );
}

export function WorkflowInspector({ block }: { readonly block: WorkflowBlock }): ReactNode {
  const { t, locale } = useI18n();
  const { processes = NO_PROCESSES, change } = useEditor();
  const patch = usePatch(block);
  const { state, items } = processes;
  const current = processOf(items, block.target);
  const unfit = items.filter((p) => p.unsupported.length > 0);
  const name = (p: FlowProcess): string => p.title[locale];

  /** The block and every "My requests" of the same process follow a new target together. */
  const take = (step: string, process: FlowProcess, settings: Patch): void => {
    const target = targetOf(process);
    change(t("simple.history.changedField", { name: t("simple.blocks.workflow"), field: step }), (s) => {
      const found = findBlock(s, block.id);
      if (found === undefined) return s;
      const alone = s.screens.flatMap((x) => x.blocks).filter((b) => b.type === "workflow" && b.target === block.target).length === 1;
      const next = updateBlock(s, { ...found.block, ...settings, target } as WorkflowBlock);
      return alone ? { ...next, screens: next.screens.map((x) => ({ ...x, blocks: x.blocks.map((b) => (b.type === "requests" && b.target === block.target ? { ...b, target } : b)) })) } : next;
    });
  };

  return (
    <>
      {state !== "ready" ? (
        <Alert tone="info">
          <p>{t(`simple.process.reasons.${state}`)}</p>
          <p>{t("simple.process.kept")}</p>
        </Alert>
      ) : (
        <>
          <SelectField
            id={fieldId(block.id, "target")}
            label={t("simple.process.choose")}
            hint={current === undefined ? t("simple.process.unknownTarget", { target: block.target }) : t("simple.process.chooseHint")}
            value={current?.workflow ?? ""}
            emptyLabel={t("simple.process.chooseEmpty")}
            options={items.map((p) => ({
              value: p.workflow,
              label: p.unsupported.length > 0 ? t("simple.process.unfit", { title: name(p) }) : p.target === null ? t("simple.process.notEnabled", { title: name(p) }) : name(p),
              disabled: p.unsupported.length > 0,
            }))}
            onChange={(workflow) => {
              const process = items.find((p) => p.workflow === workflow);
              if (process === undefined || process.unsupported.length > 0) return;
              // A title the author wrote stays; the name of the process before goes with it.
              const own = block.title !== undefined && (current === undefined || (block.title !== current.title.de && block.title !== current.title.en));
              const start = startOf(process, locale);
              take(t("simple.process.historyChosen"), process, { fields: start.fields, ...(own ? {} : { title: start.title }) });
            }}
          />
          {unfit.map((p) => (
            <Alert key={p.workflow} tone={p === current ? "warning" : "info"}>
              <p>{t("simple.process.unsupported", { title: name(p), names: p.unsupported.join(", ") })}</p>
            </Alert>
          ))}
          {current?.target === null && current.unsupported.length === 0 ? <Enabling key={current.workflow} process={current} /> : null}
          {current !== undefined && isOutdated(block, current) ? (
            <Alert
              tone="warning"
              live="polite"
              actions={
                <Button
                  size="sm"
                  onClick={() => {
                    take(t("simple.process.historyTaken"), current, { fields: fieldsOf(current, block.fields) });
                  }}
                >
                  {t("simple.process.takeOver")}
                </Button>
              }
            >
              <p>{t("simple.process.changed")}</p>
            </Alert>
          ) : null}
        </>
      )}
      <TextField label={t("simple.inspector.title")} value={block.title ?? ""} maxLength={120} onChange={(v) => { patch(t("simple.inspector.title"), { title: optional(v) }); }} />
      <FieldLabels block={block} />
      <TextField label={t("simple.process.button")} value={block.label ?? ""} maxLength={60} onChange={(v) => { patch(t("simple.process.button"), { label: optional(v) }); }} />
      <TextField label={t("simple.process.confirmation")} hint={t("simple.process.confirmationHint")} value={block.successMessage ?? ""} maxLength={200} onChange={(v) => { patch(t("simple.process.confirmation"), { successMessage: optional(v) }); }} />
      <OfferRequests block={block} />
    </>
  );
}

export function RequestsInspector({ block }: { readonly block: RequestsBlock }): ReactNode {
  const { t, locale } = useI18n();
  const { screens, processes = NO_PROCESSES } = useEditor();
  const patch = usePatch(block);
  // Processes of this app first, then others that are enabled.
  const targets = [...new Set([block.target, ...processTargets(screens), ...processes.items.flatMap((p) => p.target ?? [])])];
  return (
    <>
      <SelectField
        id={fieldId(block.id, "target")}
        label={t("simple.process.requestsOf")}
        hint={t("simple.process.requestsNote")}
        value={block.target}
        options={targets.map((target) => ({ value: target, label: processOf(processes.items, target)?.title[locale] ?? target }))}
        onChange={(target) => {
          patch(t("simple.process.requestsOf"), { target });
        }}
      />
      <TextField label={t("simple.inspector.title")} value={block.title ?? ""} maxLength={120} onChange={(v) => { patch(t("simple.inspector.title"), { title: optional(v) }); }} />
    </>
  );
}
