/** Voice bar: microphone and text field for commands; it matches the words and calls `env.voice.dispatch` (ADR-0090). */
import { Component, createRef, type ComponentChild } from "preact";

import type { FilterField, Screen, Voice } from "../types.js";
import { blockById, commandsIn, commandsOf, dateRangeOptions, draftFromWords, examplesOf, filledColumn, filterValue, matchCommand, matchOption, screenOfBlock, takesWords, withoutFullStop, type Command, type FilterOption } from "./commands.js";
import { fieldLabel, html, tableOfSource, uid, type Env, type FilterValue, type VoiceOutcome, type VoiceRequest } from "./env.js";
import { describeFilter, fieldValues } from "./filter.js";
import type { Translate } from "./i18n.js";
import { MicMark } from "./marks.js";
import { foldPhrase } from "../phrases.js";

export interface VoiceBarProps {
  readonly voice: Voice;
  readonly env: Env;
}

interface Choice {
  readonly label: string;
  choose(): void;
}

interface State {
  readonly text: string;
  readonly listening: boolean;
  /** Goes up with every answer, so that the same words are announced again. */
  readonly turn: number;
  /** The words the last command came from. */
  readonly understood: string | undefined;
  readonly message: string | undefined;
  readonly problem: boolean;
  readonly choices: { readonly title: string; readonly items: readonly Choice[] } | undefined;
}

type FilterAction = Extract<Command["action"], { kind: "filter" }>;
type FillAction = Extract<Command["action"], { kind: "fill" }>;

const EXAMPLES = 5;
const CHOICES = 12;
/** How long a command waits for a block on a screen that has just been opened. */
const WAIT_STEP_MS = 100;
const WAIT_STEPS = 50;
/** Longest text the shell reads aloud. */
const SPEAK_MAX = 500;

/** At most 500 characters, cut between two words. */
export function shortened(text: string): string {
  if (text.length <= SPEAK_MAX) return text;
  const cut = text.slice(0, SPEAK_MAX - 1);
  const space = cut.lastIndexOf(" ");
  return `${space > 0 ? cut.slice(0, space) : cut}…`;
}

/** Values a filter field can take: options of the table column, and what the entries behind the screen carry. */
export async function filterOptions(env: Env, screen: Screen | undefined, field: string): Promise<FilterOption[]> {
  const sources = new Set((screen?.blocks ?? []).flatMap((b) => ("source" in b && b.type !== "ask" ? [b.source] : [])));
  const declared = [...sources].flatMap((id) => tableOfSource(env.screens, id)?.columns.find((c) => c.name === field)?.options ?? []);
  const cells = (await fieldValues(env, [...sources], [field])).found[field] ?? [];
  const there = screen === undefined ? env : { ...env, screenId: screen.id };
  const values = new Map<string, FilterOption[]>();
  for (const cell of [...declared, ...cells]) {
    if (cell === "" || values.has(String(cell))) continue;
    const value = { kind: "one", value: cell } as const;
    const label = describeFilter(there, field, value);
    // Shown as in the filter block ("1,250"); the plain value ("1250") is understood as well.
    values.set(String(cell), label === String(cell) || typeof cell === "boolean" ? [{ label, value }] : [{ label, value }, { label: String(cell), value }]);
  }
  return [...values.values()].flat();
}

export class VoiceBar extends Component<VoiceBarProps, State> {
  override state: State = { text: "", listening: false, turn: 0, understood: undefined, message: undefined, problem: false, choices: undefined };
  private readonly ids = { title: uid("voice"), input: uid("voice-input"), hint: uid("voice-hint"), choices: uid("voice-choices") };
  private readonly inputRef = createRef<HTMLInputElement>();
  /** Goes up with every command, so that only the newest one reports. */
  private generation = 0;
  /** Words of the running command that it did not use; its answer names them. */
  private ignored = "";
  private timer: ReturnType<typeof setTimeout> | undefined;

  override componentWillUnmount(): void {
    this.generation += 1;
    if (this.timer !== undefined) clearTimeout(this.timer);
  }

  private get t(): Translate {
    return this.props.env.t;
  }

  private say(message: string, choices?: State["choices"], problem = false): void {
    this.setState((state) => ({ message, problem, choices, turn: state.turn + 1 }));
  }

  /** Puts words into the text field for the person to complete. */
  private prepare(text: string): void {
    this.setState({ text });
    this.inputRef.current?.focus();
  }

  private commandChoices(commands: readonly Command[]): Choice[] {
    return commands.map((command, index) => {
      const open = takesWords(command.action);
      // Two screens can have the same title; their order tells them apart.
      const twin = commands.some((c) => c !== command && c.phrase === command.phrase);
      return {
        label: open ? this.t("voice.with_words", { phrase: command.phrase }) : twin ? `${command.phrase} (${String(index + 1)})` : command.phrase,
        choose: () => {
          if (open) this.prepare(`${command.phrase} `);
          else this.choose(command.phrase, (generation) => {
            this.perform(command, "", false, generation);
          });
        },
      };
    });
  }

  private help(): void {
    const { env } = this.props;
    this.generation += 1;
    this.setState({ understood: undefined });
    this.say(this.t(env.voice.canListen || env.editor ? "voice.hint" : "voice.hint_typed"), { title: this.t("voice.all"), items: this.commandChoices(examplesOf(env.screens, env.locale)) });
  }

  /** Runs a choice from the list. The list goes, so the keyboard moves to the text field first. */
  private choose(understood: string, run: (generation: number) => void): void {
    this.inputRef.current?.focus();
    this.start(understood, run);
  }

  private start(understood: string, run: (generation: number) => void): void {
    if (this.props.env.isKilled) return;
    const generation = ++this.generation;
    this.ignored = "";
    if (this.timer !== undefined) clearTimeout(this.timer);
    this.setState({ understood, message: undefined, problem: false, choices: undefined });
    run(generation);
  }

  /** Finds the command in the words and runs it. */
  private run(text: string, spoken: boolean): void {
    this.start(text, (generation) => {
      const { env } = this.props;
      const match = matchCommand(text, commandsOf(env.screens, env.locale));
      switch (match.kind) {
        case "unknown":
          this.say(this.t("voice.unknown"), { title: this.t("voice.examples"), items: this.commandChoices(examplesOf(env.screens, env.locale).slice(0, EXAMPLES)) }, true);
          return;
        case "ambiguous":
          this.say(this.t("voice.ambiguous"), { title: this.t("voice.choose"), items: this.commandChoices(match.commands) }, true);
          return;
        case "command":
          // A figure or a reset for "customers in Hamburg" that leaves out Hamburg would be wrong and look confirmed.
          if (match.ignored !== "" && (match.command.action.kind === "read" || match.command.action.kind === "reset")) {
            this.say(this.t("voice.condition", { words: match.ignored }), { title: this.t("voice.choose"), items: this.commandChoices(commandsIn(text, commandsOf(env.screens, env.locale))) }, true);
            return;
          }
          this.ignored = match.ignored;
          this.perform(match.command, match.rest, spoken, generation);
      }
    });
  }

  private perform({ action, phrase }: Command, rest: string, spoken: boolean, generation: number): void {
    const { env } = this.props;
    switch (action.kind) {
      case "help":
        this.help();
        return;
      case "screen": {
        const title = env.screens.screens.find((s) => s.id === action.screen)?.title ?? action.screen;
        this.finish(env.voice.dispatch(action), this.t("voice.done_screen", { title }));
        return;
      }
      case "reset":
        this.finish(env.voice.dispatch(action), this.t("voice.done_reset"));
        return;
      case "refresh":
        this.finish(env.voice.dispatch(action), this.t("voice.done_refresh"));
        return;
      case "read":
        this.onScreen(action, generation, (outcome) => {
          this.finish(outcome, "", this.t("voice.nothing_to_read"));
          if (outcome.status === "done" && outcome.text !== undefined && spoken) {
            // The shell speaks only right after a recording; without a voice on the device the text is enough.
            env.hub.client.ui.speak(shortened(outcome.text), { language: this.language() }).catch(() => undefined);
          }
        });
        return;
      case "filter":
        void this.filter(action, phrase, rest, generation);
        return;
      case "fill":
        void this.fill(action, phrase, rest, spoken, generation);
    }
  }

  private language(): "de" | "en" {
    return this.props.voice.language ?? this.props.env.locale;
  }

  private finish(outcome: VoiceOutcome, done: string, impossible = this.t("voice.no_block")): void {
    if (outcome.status === "done") {
      this.setState({ text: "" });
      const said = outcome.text ?? done;
      this.say(this.ignored === "" ? said : `${said} ${this.t("voice.ignored", { words: this.ignored })}`);
    } else {
      this.say(outcome.status === "no_target" ? this.t("voice.no_block") : impossible, undefined, true);
    }
  }

  /**
   * Runs a request for one block. A block on another screen is opened first and
   * gets a few seconds to appear and to load its figures.
   */
  private onScreen(request: Extract<VoiceRequest, { kind: "read" | "fill" }>, generation: number, done: (outcome: VoiceOutcome) => void): void {
    const { env } = this.props;
    const screen = screenOfBlock(env.screens, env.screenId, request.block);
    const moved = screen !== undefined && screen !== env.screenId;
    if (moved) env.voice.dispatch({ kind: "screen", screen });
    const attempt = (left: number): void => {
      if (generation !== this.generation) return;
      const outcome: VoiceOutcome = moved && this.props.env.screenId !== screen ? { status: "no_target" } : this.props.env.voice.dispatch(request);
      const wait = outcome.status !== "done" && left > 0 && (outcome.status === "no_target" ? moved : request.kind === "read");
      if (!wait) {
        done(outcome);
        return;
      }
      if (left === WAIT_STEPS) this.say(this.t("loading"));
      this.timer = setTimeout(() => {
        attempt(left - 1);
      }, WAIT_STEP_MS);
    };
    attempt(WAIT_STEPS);
  }

  /**
   * The filter of the current screen that is called like the command, with the
   * value the words name: "date last 7 days" next to a date filter means it,
   * not a form on another screen.
   */
  private async filterMeant(action: FillAction, phrase: string, words: string): Promise<{ action: FilterAction; label: string; value: FilterValue; shown: string } | undefined> {
    const { env } = this.props;
    const screen = env.screens.screens.find((s) => s.id === env.screenId);
    if (screen === undefined || screen.blocks.some((b) => b.id === action.block)) return undefined;
    for (const block of screen.blocks) {
      if (block.type !== "filter") continue;
      const field = block.fields.find((f) => f.control !== "search" && f.field === action.column && foldPhrase(this.filterLabel(f, screen)) === foldPhrase(phrase));
      if (field === undefined) continue;
      const match = matchOption(words, field.control === "daterange" ? dateRangeOptions(env.locale) : await filterOptions(env, screen, field.field));
      if (match.kind !== "one") return undefined;
      const { value, label } = match.option;
      return { action: { kind: "filter", filter: block.id, field: field.field }, label: this.filterLabel(field, screen), value: value.kind === "one" ? filterValue(field, value.value) : value, shown: label };
    }
    return undefined;
  }

  private async fill(action: FillAction, phrase: string, rest: string, spoken: boolean, generation: number): Promise<void> {
    const { env } = this.props;
    const column = filledColumn(env.screens, action);
    const form = blockById(env.screens, action.block, "form");
    const label = form?.fields.find((f) => f.column === action.column)?.label ?? column?.label ?? action.column;
    const text = spoken && column?.type !== "longtext" ? withoutFullStop(rest) : rest;
    if (text === "") {
      this.say(this.t("voice.words_missing", { field: label }), undefined, true);
      return;
    }
    const filter = await this.filterMeant(action, phrase, withoutFullStop(rest));
    if (generation !== this.generation) return;
    if (filter !== undefined) {
      this.setFilter(filter.action, filter.label, filter.value, filter.shown);
      return;
    }
    const unfit = this.t("voice.words_unfit", { field: label, value: text });
    // Checked before a screen is opened: what cannot be filled in changes nothing.
    if (column !== undefined && draftFromWords(column, text, env.locale) === undefined) {
      this.say(unfit, undefined, true);
      return;
    }
    this.onScreen({ kind: "fill", block: action.block, column: action.column, text }, generation, (outcome) => {
      this.finish(outcome, this.t("voice.done_fill", { field: label }), unfit);
    });
  }

  private setFilter(action: FilterAction, label: string, value: FilterValue, shown: string): void {
    const { env } = this.props;
    const screen = screenOfBlock(env.screens, env.screenId, action.filter);
    if (screen === undefined) {
      this.finish({ status: "no_target" }, "");
      return;
    }
    this.finish(env.voice.dispatch({ kind: "filter", screen, field: action.field, value }), this.t("voice.done_filter", { field: label, value: shown }));
  }

  private async filter(action: FilterAction, phrase: string, rest: string, generation: number): Promise<void> {
    const { env } = this.props;
    const field = blockById(env.screens, action.filter, "filter")?.fields.find((f) => f.field === action.field);
    if (field === undefined) {
      this.finish({ status: "no_target" }, "");
      return;
    }
    const screen = env.screens.screens.find((s) => s.id === screenOfBlock(env.screens, env.screenId, action.filter));
    const label = this.filterLabel(field, screen);
    if (action.value !== undefined) {
      const value = filterValue(field, action.value);
      const named = value.kind === "named" ? dateRangeOptions(env.locale).find((o) => JSON.stringify(o.value) === JSON.stringify(value))?.label : undefined;
      // Named as the filter block names it ("Key accounts"), not as it is stored ("key_account").
      this.setFilter(action, label, value, named ?? describeFilter(screen === undefined ? env : { ...env, screenId: screen.id }, action.field, value));
      return;
    }
    const words = withoutFullStop(rest);
    if (field.control === "search") {
      if (words === "") this.say(this.t("voice.words_missing", { field: label }), undefined, true);
      else this.setFilter(action, label, { kind: "search", text: words }, words);
      return;
    }
    const options = field.control === "daterange" ? dateRangeOptions(env.locale) : await filterOptions(env, screen, field.field);
    if (generation !== this.generation) return;
    const set = (option: FilterOption): void => {
      const value: FilterValue = option.value.kind === "one" ? filterValue(field, option.value.value) : option.value;
      // A value can have two forms ("1,250" and "1250"); the first is the one the filter block shows.
      const shown = options.find((o) => JSON.stringify(o.value) === JSON.stringify(option.value)) ?? option;
      this.setFilter(action, label, value, field.control === "daterange" ? option.label : shown.label);
    };
    const match = matchOption(words, options);
    if (match.kind === "one") {
      set(match.option);
      return;
    }
    const offered = (match.kind === "many" ? match.options : options).filter((o, i, all) => all.findIndex((x) => JSON.stringify(x.value) === JSON.stringify(o.value)) === i);
    const message = words === "" ? this.t("voice.value_missing", { field: label }) : this.t(match.kind === "many" ? "voice.value_ambiguous" : "voice.value_unknown", { field: label, value: words });
    const items = offered.slice(0, CHOICES).map((option) => ({
      label: option.label,
      choose: () => {
        this.choose(`${phrase} ${option.label}`, () => {
          set(option);
        });
      },
    }));
    this.say(message, items.length === 0 ? undefined : { title: this.t("voice.choose"), items }, true);
  }

  private filterLabel(field: FilterField, screen: Screen | undefined): string {
    if (field.label !== undefined && field.label !== "") return field.label;
    const { screens } = this.props.env;
    const sources = (screen?.blocks ?? []).flatMap((b) => ("source" in b ? [b.source] : []));
    return sources.map((id) => fieldLabel(screens, id, field.field)).find((label) => label !== field.field) ?? field.field;
  }

  private async listen(): Promise<void> {
    if (this.state.listening || this.props.env.isKilled) return;
    const generation = ++this.generation;
    this.setState({ listening: true, understood: undefined, message: undefined, problem: false, choices: undefined });
    const heard = await this.props.env.voice.listen();
    this.setState({ listening: false });
    // A command typed in the meantime counts more than the recording.
    if (generation !== this.generation) return;
    if (heard.status === "heard") {
      this.setState({ text: heard.text });
      this.run(heard.text, true);
      return;
    }
    this.say(this.t(heard.status === "failed" ? heard.error : "voice.nothing"), undefined, heard.status === "failed");
    // The button may be gone now; keep the keyboard where the person can go on.
    if (heard.status === "failed" && !this.props.env.voice.canListen) this.inputRef.current?.focus();
  }

  override render(): ComponentChild {
    const { env } = this.props;
    const { text, listening, turn, understood, message, problem, choices } = this.state;
    const { t } = env;
    return html`<section class="pb-voice" aria-labelledby=${this.ids.title}>
      <${env.heading(1)} class="pb-voice-title" id=${this.ids.title}>${t("voice.title")}<//>
      <form class="pb-voice-form" onSubmit=${(event: Event) => {
        event.preventDefault();
        if (text.trim() !== "") this.run(text.trim(), false);
      }}>
        ${env.voice.canListen
          ? html`<button type="button" class="pb-button pb-button-primary pb-voice-mic" disabled=${env.isKilled} aria-disabled=${listening ? "true" : undefined} onClick=${() => void this.listen()}><${MicMark} />${t("voice.speak")}</button>`
          : null}
        <label for=${this.ids.input}>${t("voice.label")}</label>
        <input ref=${this.inputRef} id=${this.ids.input} class="pb-input" type="text" autocomplete="off" maxlength="4000" aria-describedby=${this.ids.hint} disabled=${env.isKilled} value=${text} onInput=${(event: Event) => {
          this.setState({ text: (event.currentTarget as HTMLInputElement).value });
        }} />
        <button type="submit" class="pb-button" disabled=${env.isKilled}>${t("voice.run")}</button>
        <button type="button" class="pb-button" disabled=${env.isKilled} onClick=${() => {
          this.help();
        }}>${t("voice.help")}</button>
      </form>
      ${env.voice.canListen || env.editor
        ? html`<p class="pb-visually-hidden" id=${this.ids.hint}>${t("voice.hint")}</p>`
        : html`<p class="pb-help pb-voice-typed" id=${this.ids.hint}>${t("voice.not_set_up")}</p>`}
      <div class=${`pb-voice-result${problem ? " pb-voice-problem" : ""}`} role="status" aria-live="polite">
        ${understood === undefined ? null : html`<p key=${`text-${String(turn)}`} class="pb-voice-understood">${t("voice.text", { text: understood })}</p>`}
        ${message === undefined ? null : html`<p key=${`answer-${String(turn)}`}>${message}</p>`}
      </div>
      ${choices === undefined
        ? null
        : html`<div class="pb-voice-choices">
            <p id=${this.ids.choices}>${choices.title}</p>
            <ul aria-labelledby=${this.ids.choices}>
              ${choices.items.map(
                (choice) => html`<li key=${choice.label}>
                  <button type="button" class="pb-button" disabled=${env.isKilled} onClick=${() => {
                    choice.choose();
                  }}>${choice.label}</button>
                </li>`,
              )}
            </ul>
          </div>`}
    </section>`;
  }
}
