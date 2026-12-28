/**
 * What the app as a whole is: an ordinary app, optionally operated by voice
 * (ADR-0090), or a display that only shows data (ADR-0089).
 *
 * Turning an app into a display removes everything that acts. The author
 * sees what goes before it goes, and one undo brings it back.
 */
import { type ReactNode, useRef, useState } from "react";

import { Button, IconButton } from "../../../components/Button";
import { Alert } from "../../../components/Feedback";
import { SelectField, Switch, TextArea } from "../../../components/Form";
import { useI18n } from "../../../i18n";
import { focusEntry, useBlockName, useEditor } from "./context";
import {
  type ColumnType,
  DATA_CLASSES,
  type DataClass,
  DATE_RANGES,
  type Display,
  displayConflicts,
  displayedTables,
  endDisplay,
  type FilterBlock,
  findBlock,
  type FormBlock,
  freePhrase,
  makeDisplay,
  MAX_COMMANDS,
  MAX_PHRASES,
  newCommandId,
  removeVoice,
  type Scalar,
  screenFields,
  type Screens,
  setDisplay,
  setVoice,
  spokenColumns,
  suggestCommands,
  type Voice,
  type VoiceAction,
  type VoiceCommand,
} from "./model";
import { fieldId } from "./RequiredText";
import { voiceTexts } from "./voiceTexts";

const REFRESH = [30, 60, 300, 900, 1800, 3600] as const;
const ROTATE = [10, 15, 20, 30, 60, 120] as const;

/** Settings tab: whether the app only shows data. */
export function AppKind({ onDone }: { readonly onDone: () => void }): ReactNode {
  const { t } = useI18n();
  const { screens, change, select } = useEditor();
  const blockName = useBlockName();
  const [asking, setAsking] = useState(false);
  const conflicts = displayConflicts(screens);
  const on = screens.display !== undefined;
  const clean = conflicts.blocks.length === 0 && conflicts.options.length === 0 && !conflicts.voice;
  const convert = (): void => {
    change(t("simple.history.displayOn"), (s) => makeDisplay(s), { separate: true });
    setAsking(false);
    select(undefined);
    onDone();
  };
  return (
    <section className="simple-kind" aria-label={t("simple.display.kindTitle")}>
      <Switch
        label={t("simple.display.only")}
        description={t("simple.display.onlyHint")}
        checked={on}
        onChange={(next) => {
          if (!next) change(t("simple.history.displayOff"), endDisplay, { separate: true });
          else if (clean) convert();
          else setAsking(true);
        }}
      />
      {asking && !on ? (
        <Alert
          tone="warning"
          live="polite"
          title={t("simple.display.askTitle")}
          actions={
            <>
              <Button size="sm" variant="primary" onClick={convert}>{t("simple.display.askConfirm")}</Button>
              <Button size="sm" variant="ghost" onClick={() => { setAsking(false); }}>{t("simple.display.askCancel")}</Button>
            </>
          }
        >
          <ul>
            {conflicts.blocks.map((b) => <li key={b.id}>{t("simple.display.askBlock", { name: blockName(b) })}</li>)}
            {conflicts.options.map((b) => <li key={b.id}>{t("simple.display.askOption", { name: blockName(b) })}</li>)}
            {conflicts.voice ? <li>{t("simple.display.askVoice")}</li> : null}
          </ul>
          <p>{t("simple.display.askUndo")}</p>
        </Alert>
      ) : null}
    </section>
  );
}

/** Display tab: how often the screen refreshes, whether pages take turns, clock and colours. */
export function DisplayPanel({ display }: { readonly display: Display }): ReactNode {
  const { t, tp } = useI18n();
  const { screens, change } = useEditor();
  const set = (field: string, patch: Partial<Display>): void => {
    change(t("simple.history.displayChanged", { field }), (s) => setDisplay(s, patch));
  };
  const span = (seconds: number): string => (seconds < 60 || seconds % 60 !== 0 ? tp("simple.display.seconds", seconds) : tp("simple.display.minutes", seconds / 60));
  const options = (values: readonly number[], current: number | undefined): { value: string; label: string }[] =>
    [...new Set([...values, ...(current === undefined ? [] : [current])])].sort((a, b) => a - b).map((s) => ({ value: String(s), label: span(s) }));
  const refresh = display.refreshSeconds ?? 300;
  const own = displayedTables(screens);
  return (
    <div className="simple-inspector">
      <p className="meta">{t("simple.display.intro")}</p>
      {own.length === 0 ? null : (
        <Alert tone="warning" title={t("simple.display.ownTitle")}>
          <p>{t("simple.display.ownText", { tables: own.map((x) => x.label ?? x.name).join(", ") })}</p>
        </Alert>
      )}
      <SelectField label={t("simple.display.refresh")} value={String(refresh)} options={options(REFRESH, refresh)} onChange={(v) => { set(t("simple.display.refresh"), { refreshSeconds: Number(v) }); }} />
      <SelectField
        label={t("simple.display.rotate")}
        hint={screens.screens.length > 1 ? t("simple.display.rotateHint") : t("simple.display.rotateOnePage")}
        value={String(display.rotateSeconds ?? "")}
        emptyLabel={t("simple.display.rotateOff")}
        options={options(ROTATE, display.rotateSeconds)}
        onChange={(v) => { set(t("simple.display.rotate"), { rotateSeconds: v === "" ? undefined : Number(v) }); }}
      />
      <SelectField label={t("simple.display.theme")} value={display.theme ?? "auto"} options={(["auto", "light", "dark"] as const).map((x) => ({ value: x, label: t(`simple.display.themes.${x}`) }))} onChange={(v) => { set(t("simple.display.theme"), { theme: v as "auto" | "light" | "dark" }); }} />
      <Switch label={t("simple.display.clock")} checked={display.clock ?? true} onChange={(on) => { set(t("simple.display.clock"), { clock: on }); }} />
      <Alert tone="warning" title={t("simple.display.audienceTitle")}>
        <p>{t("simple.display.audienceText")}</p>
      </Alert>
      <p className="meta">{t("simple.display.howTo")}</p>
    </div>
  );
}

/** The phrases of one command, one per line; only lines with words reach the app. */
function PhrasesField({ id, phrases, onCommit }: { readonly id: string; readonly phrases: readonly string[]; readonly onCommit: (phrases: string[]) => void }): ReactNode {
  const { t } = useI18n();
  const joined = phrases.join("\n");
  const [text, setText] = useState(joined);
  const [synced, setSynced] = useState(joined);
  if (joined !== synced) {
    setSynced(joined);
    setText(joined);
  }
  const blank = text.trim() === "";
  return (
    <TextArea
      id={id}
      label={t("simple.voice.phrases")}
      hint={t("simple.voice.phrasesHint")}
      value={text}
      rows={Math.min(4, phrases.length + 1)}
      maxLength={700}
      {...(blank ? { error: t("simple.validation.required", { kept: phrases[0] ?? "" }) } : {})}
      onChange={(next) => {
        setText(next);
        const lines = [...new Set(next.split("\n").map((l) => l.trim().slice(0, 80)).filter((l) => /[\p{L}\p{N}]/u.test(l)))].slice(0, MAX_PHRASES);
        if (lines.length === 0) return;
        setSynced(lines.join("\n"));
        onCommit(lines);
      }}
    />
  );
}

interface Targets {
  readonly read: readonly { readonly value: string; readonly label: string }[];
  readonly filters: readonly FilterBlock[];
  readonly forms: readonly FormBlock[];
}

function targetsOf(screens: Screens, name: (block: Screens["screens"][number]["blocks"][number]) => string): Targets {
  const blocks = screens.screens.flatMap((s) => s.blocks);
  return {
    read: blocks.filter((b) => b.type === "kpi" || b.type === "status").map((b) => ({ value: b.id, label: name(b) })),
    filters: blocks.filter((b) => b.type === "filter"),
    forms: blocks.filter((b) => b.type === "form").filter((b) => spokenColumns(screens, b).length > 0),
  };
}

const KINDS = ["read", "filter", "fill", "screen", "reset", "refresh"] as const;

/** The first possible action of a kind; `undefined` when the app has nothing it could act on. */
function firstAction(kind: VoiceAction["kind"], screens: Screens, targets: Targets): VoiceAction | undefined {
  switch (kind) {
    case "read": {
      const target = targets.read[0];
      return target === undefined ? undefined : { kind, block: target.value };
    }
    case "filter": {
      const filter = targets.filters[0];
      const field = filter?.fields[0];
      return filter === undefined || field === undefined ? undefined : { kind, filter: filter.id, field: field.field, ...(field.control === "daterange" ? { value: "this_month" } : {}) };
    }
    case "fill": {
      const form = targets.forms[0];
      const column = form === undefined ? undefined : spokenColumns(screens, form)[0];
      return form === undefined || column === undefined ? undefined : { kind, block: form.id, column: column.name };
    }
    case "screen": {
      const page = screens.screens[0];
      return page === undefined ? undefined : { kind, screen: page.id };
    }
    case "reset":
    case "refresh":
      return { kind };
  }
}

/** Two ids in one select value; neither holds a space. */
const pair = (a: string, b: string): string => `${a} ${b}`;
function unpair(value: string): [string, string] {
  const cut = value.indexOf(" ");
  return [value.slice(0, cut), value.slice(cut + 1)];
}

function FilterValue({ action, screens, onChange }: { readonly action: Extract<VoiceAction, { kind: "filter" }>; readonly screens: Screens; readonly onChange: (value: Scalar | undefined) => void }): ReactNode {
  const { t } = useI18n();
  const { viewFields } = useEditor();
  const found = findBlock(screens, action.filter);
  const control = found?.block.type === "filter" ? found.block.fields.find((f) => f.field === action.field)?.control : undefined;
  const known = found === undefined ? undefined : screenFields(screens, found.screen, viewFields).find((f) => f.name === action.field);
  const type: ColumnType | undefined = known?.type;
  const spoken = { value: "spoken:", label: t("simple.voice.valueSpoken") };
  const fixed: { value: string; label: string }[] =
    control === "daterange"
      ? DATE_RANGES.map((r) => ({ value: `=${r}`, label: t(`simple.inspector.ranges.${r}`) }))
      : type === "boolean"
        ? [{ value: "=true", label: t("common.yes") }, { value: "=false", label: t("common.no") }]
        : (known?.options ?? []).map((o) => ({ value: `=${o}`, label: o }));
  const current = action.value === undefined ? "spoken:" : `=${String(action.value)}`;
  if (action.value !== undefined && !fixed.some((o) => o.value === current)) fixed.push({ value: current, label: String(action.value) });
  return (
    <SelectField
      label={t("simple.voice.value")}
      {...(action.value === undefined ? { hint: t("simple.voice.valueHint") } : {})}
      value={current}
      options={[spoken, ...fixed]}
      onChange={(v) => {
        const text = v.slice(1);
        onChange(v === "spoken:" ? undefined : type === "boolean" ? text === "true" : text);
      }}
    />
  );
}

function CommandCard({ command, screens, targets, fresh, onChange, onRemove }: {
  readonly command: VoiceCommand;
  readonly screens: Screens;
  readonly targets: Targets;
  /** Just added by hand: opened, so that it can be filled in. */
  readonly fresh: boolean;
  readonly onChange: (command: VoiceCommand) => void;
  readonly onRemove: () => void;
}): ReactNode {
  const { t } = useI18n();
  const blockName = useBlockName();
  const { action } = command;
  const first = command.phrases[0] ?? command.id;
  const setAction = (next: VoiceAction): void => {
    onChange({ ...command, action: next });
  };
  const fieldName = (filter: FilterBlock, field: string, own: string | undefined): string => {
    const page = findBlock(screens, filter.id)?.screen;
    return own ?? (page === undefined ? undefined : screenFields(screens, page).find((f) => f.name === field)?.label) ?? field;
  };
  return (
    <li aria-label={t("simple.voice.command", { phrase: first })}>
      <details className="simple-command" open={fresh}>
        <summary>
          <span className="simple-command__phrase">{first}</span> <span className="meta">{t(`simple.voice.actions.${action.kind}`)}</span>
        </summary>
        <div className="simple-command__body">
      <PhrasesField id={fieldId("voice", command.id, "phrases")} phrases={command.phrases} onCommit={(phrases) => { onChange({ ...command, phrases }); }} />
      <SelectField
        id={fieldId("voice", command.id, "action")}
        label={t("simple.voice.action")}
        value={action.kind}
        options={KINDS.map((kind) => ({ value: kind, label: t(`simple.voice.actions.${kind}`), disabled: kind !== action.kind && firstAction(kind, screens, targets) === undefined }))}
        onChange={(v) => {
          const next = firstAction(v as VoiceAction["kind"], screens, targets);
          if (next !== undefined) setAction(next);
        }}
      />
      {action.kind === "read" ? <SelectField label={t("simple.voice.readTarget")} value={action.block} options={targets.read} onChange={(v) => { setAction({ kind: "read", block: v }); }} /> : null}
      {action.kind === "screen" ? <SelectField label={t("simple.voice.screenTarget")} value={action.screen} options={screens.screens.map((s) => ({ value: s.id, label: s.title }))} onChange={(v) => { setAction({ kind: "screen", screen: v }); }} /> : null}
      {action.kind === "filter" ? (
        <>
          <SelectField
            label={t("simple.voice.filterTarget")}
            value={pair(action.filter, action.field)}
            options={targets.filters.flatMap((b) => b.fields.map((f) => ({ value: pair(b.id, f.field), label: targets.filters.length > 1 ? `${blockName(b)} – ${fieldName(b, f.field, f.label)}` : fieldName(b, f.field, f.label) })))}
            onChange={(v) => {
              const [filter, field] = unpair(v);
              setAction({ kind: "filter", filter, field });
            }}
          />
          <FilterValue
            action={action}
            screens={screens}
            onChange={(value) => {
              setAction({ kind: "filter", filter: action.filter, field: action.field, ...(value === undefined ? {} : { value }) });
            }}
          />
        </>
      ) : null}
      {action.kind === "fill" ? (
        <SelectField
          label={t("simple.voice.fillTarget")}
          hint={t("simple.voice.fillHint")}
          value={pair(action.block, action.column)}
          options={targets.forms.flatMap((b) => spokenColumns(screens, b).map((c) => ({ value: pair(b.id, c.name), label: targets.forms.length > 1 ? `${blockName(b)} – ${c.label ?? c.name}` : (c.label ?? c.name) })))}
          onChange={(v) => {
            const [block, column] = unpair(v);
            setAction({ kind: "fill", block, column });
          }}
        />
      ) : null}
      <IconButton icon="trash-2" size="sm" label={t("simple.voice.remove", { phrase: first })} onClick={onRemove} />
        </div>
      </details>
    </li>
  );
}

/** Voice tab: switch voice on, take over suggested commands, change them. */
export function VoicePanel({ announce }: { readonly announce: (message: string) => void }): ReactNode {
  const { t, tp, locale } = useI18n();
  const { screens, change } = useEditor();
  const blockName = useBlockName();
  const { voice } = screens;
  const [added, setAdded] = useState<string | undefined>();
  const commands = voice?.commands ?? [];
  const set = (field: string, patch: Partial<Voice>): void => {
    change(t("simple.history.voiceChanged", { field }), (s) => setVoice(s, patch));
  };
  const texts = voiceTexts(voice?.language ?? locale);
  const suggested = voice === undefined ? [] : suggestCommands(screens, texts);
  const targets = targetsOf(screens, blockName);
  const list = useRef<HTMLOListElement>(null);
  const adder = useRef<HTMLButtonElement>(null);
  return (
    <div className="simple-inspector">
      <Switch
        label={t("simple.voice.on")}
        description={t("simple.voice.onHint")}
        checked={voice !== undefined}
        onChange={(on) => {
          if (!on) change(t("simple.history.voiceOff"), removeVoice, { separate: true });
          else {
            change(
              t("simple.history.voiceOn"),
              (s) => {
                const next = setVoice(s, { class: "internal", language: locale, dictation: s.screens.some((p) => p.blocks.some((b) => b.type === "form")) });
                return setVoice(next, { commands: suggestCommands(next, voiceTexts(locale)) });
              },
              { separate: true },
            );
          }
        }}
      />
      {voice === undefined ? null : (
        <>
          <p className="meta">{t("simple.voice.builtIn")}</p>
          <Switch label={t("simple.voice.dictation")} description={t("simple.voice.dictationHint")} checked={voice.dictation === true} onChange={(on) => { set(t("simple.voice.dictation"), { dictation: on }); }} />
          <SelectField label={t("simple.voice.language")} value={voice.language ?? ""} emptyLabel={t("simple.voice.languageApp")} options={(["de", "en"] as const).map((l) => ({ value: l, label: t(`simple.voice.languages.${l}`) }))} onChange={(v) => { set(t("simple.voice.language"), { language: v === "" ? undefined : (v as "de" | "en") }); }} />
          <SelectField label={t("simple.voice.class")} hint={t("simple.voice.classHint")} value={voice.class ?? "internal"} options={DATA_CLASSES.map((c) => ({ value: c, label: t(`dataClass.${c}`) }))} onChange={(v) => { set(t("simple.voice.class"), { class: v as DataClass }); }} />
          <section className="simple-commands" aria-labelledby="simple-commands-title">
            <h3 id="simple-commands-title" className="simple-inspector__title">{tp("simple.voice.commands", commands.length)}</h3>
            <p className="meta">{t("simple.voice.commandsHint")}</p>
            {suggested.length === 0 ? null : (
              <Button
                size="sm"
                icon="lightbulb"
                onClick={() => {
                  change(t("simple.history.commandsSuggested"), (s) => setVoice(s, { commands: [...(s.voice?.commands ?? []), ...suggestCommands(s, texts)] }), { separate: true });
                  announce(tp("simple.voice.suggestedAnnounce", suggested.length));
                  // The button goes with the last suggestion: on to the first of the new commands.
                  focusEntry(() => list.current, commands.length, () => adder.current);
                }}
              >
                {tp("simple.voice.suggest", suggested.length)}
              </Button>
            )}
            {commands.length === 0 ? null : (
              <ol ref={list} className="simple-rules">
                {commands.map((command, index) => (
                  <CommandCard
                    key={command.id}
                    command={command}
                    screens={screens}
                    targets={targets}
                    fresh={command.id === added}
                    onChange={(next) => {
                      change(t("simple.history.commandChanged", { phrase: next.phrases[0] ?? next.id }), (s) => setVoice(s, { commands: (s.voice?.commands ?? []).map((c) => (c.id === next.id ? next : c)) }));
                    }}
                    onRemove={() => {
                      change(t("simple.history.commandRemoved", { phrase: command.phrases[0] ?? command.id }), (s) => setVoice(s, { commands: (s.voice?.commands ?? []).filter((c) => c.id !== command.id) }), { separate: true });
                      announce(t("simple.removedAnnounce", { name: command.phrases[0] ?? command.id }));
                      focusEntry(() => list.current, index, () => adder.current);
                    }}
                  />
                ))}
              </ol>
            )}
            <Button
              ref={adder}
              size="sm"
              icon="plus"
              disabled={commands.length >= MAX_COMMANDS}
              onClick={() => {
                setAdded(newCommandId(screens));
                change(
                  t("simple.history.commandAdded"),
                  (s) => {
                    const action = firstAction("read", s, targets) ?? firstAction("screen", s, targets);
                    if (action === undefined) return s;
                    return setVoice(s, { commands: [...(s.voice?.commands ?? []), { id: newCommandId(s), phrases: [freePhrase(s, t("simple.voice.newPhrase"))], action }] });
                  },
                  { separate: true },
                );
              }}
            >
              {t("simple.voice.add")}
            </Button>
          </section>
        </>
      )}
    </div>
  );
}
