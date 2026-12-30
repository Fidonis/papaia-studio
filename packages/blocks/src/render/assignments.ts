/**
 * Entries given to a person (ADR-0104). `mine` lists what is assigned to the
 * signed-in person: what is due today and what is still open from before, with
 * one button for the next step. `all` lists every entry the person may read and
 * lets whoever may assign choose a person. Who may do which is decided by the
 * platform on every call; without the right to assign the list only shows.
 */
import type { Assignee, AssignmentState, AssignmentStep, PersonMark, Row, StepHandoverState, StoreCountResult, SubmitResult, Where } from "@papaia-studio/sdk";
import { Component, type ComponentChild } from "preact";

import type { AssignmentsBlock, AssignmentStepDef, Column } from "../types.js";
import { formatAsOf } from "./data-facts.js";
import { outcomeText, Photo, refusedOutcome } from "./entries.js";
import { cellText, html, tableByName, uid, type Env } from "./env.js";
import { errorKey, isKilled, localDate, type DataRow } from "./format.js";
import { REFRESH_ALL } from "./hub.js";
import type { MessageKey } from "./i18n.js";
import { ToneMark } from "./marks.js";
import { RunNotes, RunState, runStatus } from "./requests.js";
import { Empty, Loading } from "./source-block.js";

const PAGE = 20;
/** Entries of one day a person's list shows; the platform answers for 50 at a time. */
const DAY = 100;
const ASKED = 50;

type Filter = "today" | "every" | "nobody" | "somebody";

const FILTERS: Readonly<Record<AssignmentsBlock["view"], readonly (readonly [Filter, MessageKey])[]>> = {
  mine: [
    ["today", "assign.today"],
    ["every", "assign.every"],
  ],
  all: [
    ["nobody", "assign.nobody"],
    ["somebody", "assign.somebody"],
    ["every", "assign.every"],
  ],
};

interface Props {
  readonly block: AssignmentsBlock;
  readonly env: Env;
}

interface State {
  readonly status: "loading" | "ready" | "error";
  readonly filter: Filter;
  readonly rows: readonly DataRow[];
  readonly marks: ReadonlyMap<string, AssignmentState>;
  readonly next: string | undefined;
  readonly error: MessageKey | undefined;
  /** Id of the entry being written, or "list" while the list is read. */
  readonly busy: string | undefined;
  readonly message: { readonly kind: "success" | "problem"; readonly text: string } | undefined;
  /** People to choose from; `undefined` for a person who may not assign. */
  readonly people: readonly Assignee[] | undefined;
  /** The platform refused the list of people: only somebody else can assign. */
  readonly refused: boolean;
  readonly more: boolean;
  readonly chosen: Readonly<Record<string, string>>;
  /** Photo taken for the next step of an entry, not saved yet. */
  readonly photos: Readonly<Record<string, string>>;
  /** Entry whose confirmation would be removed: the next press goes ahead. */
  readonly warned: string | undefined;
}

function filled(value: unknown): boolean {
  return value !== null && value !== undefined && value !== "";
}

function idOf(row: DataRow): string {
  return typeof row["id"] === "string" ? row["id"] : "";
}

/** The condition "on this day" for a date, or for a time in the zone of the device. */
function onDay(column: Column, day: Date): Where[string] {
  if (column.type === "date") return localDate(day);
  const start = new Date(day.getFullYear(), day.getMonth(), day.getDate());
  const end = new Date(day.getFullYear(), day.getMonth(), day.getDate() + 1);
  return { gte: start.toISOString(), lt: end.toISOString() };
}

function before(column: Column, day: Date): Where[string] {
  return { lt: column.type === "date" ? localDate(day) : new Date(day.getFullYear(), day.getMonth(), day.getDate()).toISOString() };
}

export class Assignments extends Component<Props, State> {
  private readonly ids = { title: uid("assign"), filter: uid("assign-filter"), search: uid("assign-search") };
  private unsubscribe: (() => void) | undefined;
  private generation = 0;

  constructor(props: Props) {
    super(props);
    const { view } = props.block;
    this.state = {
      status: "loading",
      filter: view === "all" ? "nobody" : this.dateColumn() === undefined ? "every" : "today",
      rows: [],
      marks: new Map(),
      next: undefined,
      error: undefined,
      busy: undefined,
      message: undefined,
      people: undefined,
      refused: false,
      more: false,
      chosen: {},
      photos: {},
      warned: undefined,
    };
  }

  override componentDidMount(): void {
    this.unsubscribe = this.props.env.hub.subscribe((changed) => {
      if (changed === REFRESH_ALL || changed === this.props.block.table) this.load();
    });
    document.addEventListener("visibilitychange", this.onVisible);
    this.load();
    if (this.props.block.view === "all") void this.loadPeople("");
  }

  override componentWillUnmount(): void {
    this.unsubscribe?.();
    document.removeEventListener("visibilitychange", this.onVisible);
    this.generation += 1;
    this.props.env.hub.forget(this.props.block.id);
  }

  /** A phone taken out of the pocket shows what was assigned in the meantime. */
  private onVisible = (): void => {
    if (document.visibilityState === "visible" && this.state.busy === undefined) this.load();
  };

  private get steps(): readonly AssignmentStepDef[] {
    return tableByName(this.props.env.screens, this.props.block.table)?.assignment?.steps ?? [];
  }

  private allColumns(): readonly Column[] {
    return tableByName(this.props.env.screens, this.props.block.table)?.columns ?? [];
  }

  private dateColumn(): Column | undefined {
    return this.allColumns().find((c) => c.name === this.props.block.dateColumn);
  }

  /** What to ask for: several questions when a day and what is left over belong together. */
  private questions(filter: Filter): readonly Where[] {
    const mine = this.props.block.view === "mine";
    const date = this.dateColumn();
    const last = this.steps.at(-1);
    if (filter === "today" && date !== undefined) {
      const now = new Date();
      const day: Where = { _assigned: "me", [date.name]: onDay(date, now) };
      return last === undefined ? [day] : [{ _assigned: "me", [date.name]: before(date, now), [last.column]: { is_null: true } }, day];
    }
    if (mine) return [{ _assigned: "me" }];
    return [filter === "every" ? {} : { _assigned: filter }];
  }

  private async ask(filter: Filter, pageToken?: string): Promise<{ rows: DataRow[]; marks: Map<string, AssignmentState>; next: string | undefined }> {
    const { env, block } = this.props;
    const store = env.hub.client.store;
    const date = this.dateColumn();
    const today = filter === "today" && date !== undefined;
    const pages = await Promise.all(
      this.questions(filter).map((where) =>
        store.query(block.table, {
          ...(Object.keys(where).length === 0 ? {} : { where }),
          ...(today ? { orderBy: [{ column: date.name }], limit: DAY } : { newestFirst: true, limit: PAGE }),
          ...(pageToken === undefined ? {} : { pageToken }),
        }),
      ),
    );
    const rows = pages.flatMap((p) => p.rows);
    const ids = rows.map(idOf).filter((id) => id !== "");
    const asked = Array.from({ length: Math.ceil(ids.length / ASKED) }, (_, i) => store.assignments(block.table, ids.slice(i * ASKED, (i + 1) * ASKED)));
    const states = (await Promise.all(asked)).flat();
    return { rows, marks: new Map(states.map((s) => [s.id, s])), next: today ? undefined : (pages[0]?.nextPageToken ?? undefined) };
  }

  private load(filter: Filter = this.state.filter): void {
    void this.props.env.hub.reads(this.props.block.id, this.read(filter));
  }

  /** Whether the list is there now; the line about the last refresh asks. */
  private async read(filter: Filter): Promise<boolean> {
    const { env } = this.props;
    const generation = ++this.generation;
    this.setState({ busy: "list", filter });
    try {
      const page = await this.ask(filter);
      if (generation !== this.generation) return false;
      this.setState({ status: "ready", ...page, error: undefined, busy: undefined, warned: undefined });
      return true;
    } catch (error) {
      if (generation !== this.generation) return false;
      if (isKilled(error)) env.killed();
      this.setState({ status: "error", rows: [], marks: new Map(), next: undefined, error: errorKey(error, "error.load"), busy: undefined });
      return false;
    }
  }

  private async more(): Promise<void> {
    const { env } = this.props;
    const { next, busy, filter } = this.state;
    if (next === undefined || busy !== undefined) return;
    const generation = ++this.generation;
    this.setState({ busy: "list" });
    try {
      const page = await this.ask(filter, next);
      if (generation !== this.generation) return;
      this.setState((state) => {
        const known = new Set(state.rows.map(idOf));
        return { rows: [...state.rows, ...page.rows.filter((r) => !known.has(idOf(r)))], marks: new Map([...state.marks, ...page.marks]), next: page.next, busy: undefined };
      });
    } catch (error) {
      if (generation !== this.generation) return;
      if (isKilled(error)) env.killed();
      this.setState({ busy: undefined, message: { kind: "problem", text: env.t(errorKey(error, "error.load")) } });
    }
  }

  private async loadPeople(search: string): Promise<void> {
    const { env, block } = this.props;
    try {
      const { people, more } = await env.hub.client.store.assignees(block.table, search);
      this.setState((state) => ({ people, more: more || (state.more && search !== "") }));
    } catch (error) {
      if (isKilled(error)) env.killed();
      // Without the right to assign, or without the directory, the list still shows.
      if (search === "") this.setState({ people: undefined, refused: true });
    }
  }

  /** Runs one write; a refusal is told, and the list shows what is true now. */
  private async write(id: string, action: () => Promise<StoreCountResult>, done: string, confirmedOnly = done): Promise<void> {
    const { env, block } = this.props;
    if (this.state.busy !== undefined || env.isKilled || env.editor) return;
    this.setState({ busy: id, message: undefined, warned: undefined });
    let message: State["message"];
    try {
      const { count, handovers } = await action();
      // A confirmation that goes on to a process says what became of the start (ADR-0113).
      const missed = handovers?.find((h) => h.status !== "started");
      message = count === 0 ? { kind: "problem", text: env.t("assign.changed_meanwhile") } : missed === undefined ? { kind: "success", text: done } : { kind: "problem", text: `${confirmedOnly} ${outcomeText(missed, env.t)}` };
      if (count > 0) this.setState((state) => ({ photos: Object.fromEntries(Object.entries(state.photos).filter(([key]) => key !== id)) }));
    } catch (error) {
      if (isKilled(error)) env.killed();
      message = { kind: "problem", text: env.t(errorKey(error, "error.save")) };
    }
    this.setState({ busy: undefined, message });
    env.hub.changed(block.table);
  }

  private confirm(id: string, name: string, step: AssignmentStepDef): void {
    const { env, block } = this.props;
    const photo = this.state.photos[id];
    const set: Row = { [step.column]: new Date().toISOString(), ...(step.photo === undefined || photo === undefined ? {} : { [step.photo]: photo }) };
    // Only while the step is open: pressing twice, or again after a lost answer, never changes the first time.
    const where: Where = { id, _assigned: "me", [step.column]: { is_null: true } };
    const confirmed = env.t("assign.confirmed", { name, step: step.label });
    const done = step.process === undefined ? confirmed : env.t("assign.handover.done", { name, step: step.label });
    // A step whose hand-over did not start was confirmed, not handed over.
    void this.write(id, () => env.hub.client.store.update(block.table, where, set), done, confirmed);
  }

  /** Hands a confirmation over once more; the platform starts at most one process for it. */
  private async handOver(id: string, name: string, step: AssignmentStepDef): Promise<void> {
    const { env, block } = this.props;
    if (this.state.busy !== undefined || env.isKilled || env.editor) return;
    this.setState({ busy: id, message: undefined });
    let result: SubmitResult;
    try {
      result = await env.hub.client.flow.submitStep(block.table, id, step.column);
    } catch (error) {
      if (isKilled(error)) env.killed();
      result = refusedOutcome(error);
    }
    const text = result.status === "started" ? env.t("assign.handover.done", { name, step: step.label }) : outcomeText(result, env.t);
    this.setState({ busy: undefined, message: { kind: result.status === "started" ? "success" : "problem", text } });
    env.hub.changed(block.table);
  }

  /** What became of the confirmations that go on to a process, and the way to hand one over again. */
  private handovers(id: string, name: string, state: AssignmentState | undefined): ComponentChild {
    const { env } = this.props;
    const shown = (state?.handovers ?? []).flatMap((h) => {
      const step = this.steps.find((s) => s.column === h.step && s.process !== undefined);
      return step === undefined ? [] : [[step, h] as const];
    });
    if (shown.length === 0) return null;
    const idle = this.state.busy === undefined && !env.editor;
    const line = (step: AssignmentStepDef, h: StepHandoverState): ComponentChild => {
      if (h.status !== "open" && h.status !== "unclear" && h.status !== "submitted") {
        // The person's own run, as Flow gives it to them now (ADR-0113): state, decision and notes.
        return html`<li key=${h.step}>
          <span>${env.t("assign.handover.run", { step: step.label })}</span> <${RunState} status=${runStatus(h.status)} decision=${h.decision} env=${env} /><${RunNotes} notes=${h.notes} />
        </li>`;
      }
      const again = h.mine && (h.status === "open" || (h.status === "unclear" && h.repeatable === true));
      const action = h.status === "open" ? "entry.submit" : "entry.check";
      return html`<li key=${h.step}>
        <span class="pb-run-state"><${ToneMark} tone=${h.status === "submitted" ? "neutral" : "warn"} />${env.t(`assign.handover.${h.status}`, { step: step.label })}</span>
        ${again
          ? html`<button type="button" class="pb-button" aria-label=${`${env.t(action)}: ${name}, ${step.label}`} aria-disabled=${idle ? undefined : "true"} disabled=${env.isKilled} onClick=${() => {
              if (idle) void this.handOver(id, name, step);
            }}>${env.t(action)}</button>`
          : null}
      </li>`;
    };
    return html`<ul class="pb-entry-handovers">${shown.map(([step, h]) => line(step, h))}</ul>`;
  }

  private async capture(id: string): Promise<void> {
    const { env } = this.props;
    if (this.state.busy !== undefined || env.isKilled) return;
    this.setState({ busy: id, message: undefined });
    try {
      const photo = await env.hub.client.media.capturePhoto();
      this.setState((state) => ({ busy: undefined, photos: { ...state.photos, [id]: photo.attachmentId } }));
      env.announce(env.t("form.photo_added"));
    } catch (error) {
      if (isKilled(error)) env.killed();
      const code = typeof error === "object" && error !== null && "code" in error ? error.code : undefined;
      this.setState({ busy: undefined, message: code === "cancelled" || code === "media_cancelled" ? undefined : { kind: "problem", text: env.t(errorKey(error, "error.generic")) } });
    }
  }

  private assign(row: DataRow, name: string, ref: string | null): void {
    const { env, block } = this.props;
    const id = idOf(row);
    const person = this.state.people?.find((p) => p.ref === ref)?.name ?? "";
    const holder = this.state.marks.get(id)?.assignee;
    if (this.steps.some((s) => filled(row[s.column])) && holder?.ref !== ref && this.state.warned !== id) {
      this.setState({ warned: id });
      return;
    }
    void this.write(id, () => env.hub.client.store.assign(block.table, id, ref), ref === null ? env.t("assign.withdrawn", { name }) : env.t("assign.assigned", { name, person }));
  }

  private personName(mark: PersonMark | undefined): string {
    const { t } = this.props.env;
    if (mark === undefined) return "";
    // The list of people tells two with the same name apart.
    const listed = mark.ref === undefined ? undefined : this.state.people?.find((p) => p.ref === mark.ref)?.name;
    if (listed !== undefined && listed !== "") return listed;
    if (mark.name !== undefined && mark.name !== "") return mark.name;
    if (mark.me) return t("assign.you");
    return t(mark.name === undefined ? "assign.other" : "assign.gone");
  }

  private history(state: AssignmentState): ComponentChild {
    const { env } = this.props;
    const labels = new Map(this.steps.flatMap((s) => [[s.column, s.label] as const, ...(s.photo === undefined ? [] : [[s.photo, s.label] as const])]));
    const line = (step: AssignmentStep): string => {
      const steps = [...new Set((step.columns ?? []).flatMap((c) => labels.get(c) ?? []))].join(", ");
      return env.t(`assign.history.${step.kind}`, { by: this.personName(step.by), to: this.personName(step.to), step: steps });
    };
    if (state.steps.length === 0) return null;
    return html`<details class="pb-entry-history">
      <summary>${env.t("assign.history")}</summary>
      <ol>${state.steps.map((step, i) => html`<li key=${i}>${formatAsOf(step.at, env)}: ${line(step)}</li>`)}</ol>
    </details>`;
  }

  /** How far the entry is, in words and shape. */
  private progress(row: DataRow, state: AssignmentState | undefined): ComponentChild {
    const { env, block } = this.props;
    const done = this.steps.filter((s) => filled(row[s.column]));
    const last = done.at(-1);
    if (last !== undefined) {
      const tone = done.length === this.steps.length ? "good" : "neutral";
      return html`<span class="pb-run-state"><${ToneMark} tone=${tone} />${env.t("assign.step_at", { step: last.label, date: cellText(env, last.column, row[last.column], "datetime") })}</span>`;
    }
    const open: MessageKey = block.view === "all" && state?.assignee === undefined ? "assign.nobody" : "assign.new";
    return html`<span class="pb-run-state"><${ToneMark} tone="warn" />${env.t(open)}</span>`;
  }

  private nextStep(row: DataRow, id: string, name: string): ComponentChild {
    const { env } = this.props;
    const step = this.steps.find((s) => !filled(row[s.column]));
    if (step === undefined) return null;
    const idle = this.state.busy === undefined && !env.editor;
    const photo = this.state.photos[id];
    return html`<div class="pb-entry-actions">
      ${step.photo === undefined
        ? null
        : html`<button type="button" class="pb-button" aria-label=${`${env.t(photo === undefined ? "assign.photo_add" : "form.photo_retake")}: ${name}`} aria-disabled=${idle ? undefined : "true"} disabled=${env.isKilled} onClick=${() => void this.capture(id)}>
              ${env.t(photo === undefined ? "assign.photo_add" : "form.photo_retake")}
            </button>
            ${photo === undefined ? null : html`<span class="pb-photo-status">${env.t("form.photo_added")}</span>`}`}
      <button type="button" class="pb-button pb-button-primary" aria-label=${env.t("assign.confirm_named", { step: step.label, name })} aria-disabled=${idle ? undefined : "true"} disabled=${env.isKilled} onClick=${() => {
        this.confirm(id, name, step);
      }}>${step.label}</button>
    </div>`;
  }

  private choice(row: DataRow, id: string, name: string, state: AssignmentState | undefined): ComponentChild {
    const { env } = this.props;
    const { people, chosen, busy, warned } = this.state;
    if (people === undefined) return null;
    const holder = state?.assignee;
    const value = chosen[id] ?? holder?.ref ?? "";
    const idle = busy === undefined && !env.editor;
    const field = `${this.ids.title}-${id}`;
    const listed = holder?.ref === undefined || people.some((p) => p.ref === holder.ref) ? people : [{ ref: holder.ref, name: this.personName(holder) }, ...people];
    const ready = idle && value !== "" && value !== holder?.ref;
    return html`<div class="pb-entry-actions">
        <label class="pb-label" for=${field}>${env.t("assign.person")}</label>
        <select id=${field} class="pb-input" aria-label=${env.t("assign.person_named", { name })} value=${value} disabled=${env.isKilled} onChange=${(e: Event) => {
          const ref = (e.currentTarget as HTMLSelectElement).value;
          this.setState((s) => ({ chosen: { ...s.chosen, [id]: ref }, warned: undefined }));
        }}>
          <option value="" disabled>${env.t("assign.choose")}</option>
          ${listed.map((p) => html`<option key=${p.ref} value=${p.ref}>${p.name === "" ? env.t("assign.gone") : p.name}</option>`)}
        </select>
        <button type="button" class="pb-button pb-button-primary" aria-label=${env.t("assign.assign_named", { name })} aria-disabled=${ready ? undefined : "true"} disabled=${env.isKilled} onClick=${() => {
          if (ready) this.assign(row, name, value);
        }}>${env.t("assign.assign")}</button>
        ${holder === undefined
          ? null
          : html`<button type="button" class="pb-button" aria-label=${env.t("assign.withdraw_named", { name })} aria-disabled=${idle ? undefined : "true"} disabled=${env.isKilled} onClick=${() => {
              if (idle) this.assign(row, name, null);
            }}>${env.t("assign.withdraw")}</button>`}
      </div>
      <p class="pb-help" role="status">${warned === id ? env.t("assign.replace") : ""}</p>`;
  }

  private entry(row: DataRow): ComponentChild {
    const { env, block } = this.props;
    const all = this.allColumns();
    const label = all.find((c) => c.name === block.labelColumn) ?? all.find((c) => c.type !== "photo");
    // The times of the steps are in the state line; their photos are worth showing.
    const times = new Set(this.steps.map((s) => s.column));
    const photos = this.steps.flatMap((s) => (s.photo === undefined ? [] : [s.photo]));
    const wanted = block.columns === undefined ? all.filter((c) => c !== label && !times.has(c.name)) : [...new Set([...block.columns, ...photos])].flatMap((name) => all.find((c) => c.name === name) ?? []);
    const id = idOf(row);
    const name = (label === undefined ? "" : cellText(env, label.name, row[label.name], label.type)) || env.t("entry.untitled");
    const state = this.state.marks.get(id);
    const facts = wanted.filter((c) => filled(row[c.name]));
    return html`<li class="pb-entry" key=${id}>
      <div class="pb-entry-head">
        <span class="pb-entry-name">${name}</span>
        ${this.progress(row, state)}
      </div>
      ${block.view === "all" && state?.assignee !== undefined ? html`<p class="pb-help">${env.t("assign.to", { person: this.personName(state.assignee) })}</p>` : null}
      ${facts.length === 0
        ? null
        : html`<dl class="pb-entry-facts">
            ${facts.map((c) => {
              const text = c.label ?? c.name;
              const value = row[c.name];
              return html`<div key=${c.name}><dt>${text}</dt><dd>${c.type === "photo" && typeof value === "string" ? html`<${Photo} key=${value} id=${value} name=${name} label=${text} env=${env} />` : cellText(env, c.name, value, c.type)}</dd></div>`;
            })}
          </dl>`}
      ${this.handovers(id, name, state)}
      ${block.view === "mine" ? this.nextStep(row, id, name) : this.choice(row, id, name, state)}
      ${state === undefined ? null : this.history(state)}
    </li>`;
  }

  private body(): ComponentChild {
    const { env } = this.props;
    const { status, rows, error, next, busy, filter } = this.state;
    if (status === "loading") return html`<${Loading} env=${env} />`;
    if (status === "error") return html`<p class="pb-state pb-state-error" role="alert">${env.t(error ?? "error.load")}</p>`;
    if (rows.length === 0) return html`<${Empty} text=${env.t(filter === "today" ? "assign.empty_today" : filter === "nobody" ? "assign.empty_nobody" : "assign.empty")} />`;
    return html`<ul class="pb-entries" aria-labelledby=${this.ids.title}>${rows.map((row) => this.entry(row))}</ul>
      ${next === undefined ? null : html`<button type="button" class="pb-button" aria-disabled=${busy === undefined ? undefined : "true"} onClick=${() => void this.more()}>${env.t("entry.more")}</button>`}`;
  }

  override render(): ComponentChild {
    const { block, env } = this.props;
    const title = block.title ?? env.t(block.view === "mine" ? "assign.title_mine" : "assign.title_all");
    const { message, filter, people, more, refused } = this.state;
    const filters = FILTERS[block.view].filter(([name]) => name !== "today" || this.dateColumn() !== undefined);
    return html`<section class="pb-card pb-requests" aria-labelledby=${this.ids.title}>
      <div class="pb-card-head">
        <${env.heading(1)} class="pb-card-title" id=${this.ids.title}>${title}<//>
        ${env.editor ? html`<span class="pb-badge">${env.t("requests.sample")}</span>` : null}
      </div>
      ${filters.length < 2
        ? null
        : html`<div class="pb-entry-actions" role="group" aria-label=${env.t("assign.show")}>
            ${filters.map(([name, key]) => html`<button key=${name} type="button" class="pb-button" aria-pressed=${filter === name ? "true" : "false"} onClick=${() => {
              // A choice made while the list is still being read counts; the older answer is dropped.
              if ((this.state.busy === undefined || this.state.busy === "list") && filter !== name) this.load(name);
            }}>${env.t(key)}</button>`)}
          </div>`}
      ${refused ? html`<p class="pb-help">${env.t("assign.no_right")}</p>` : null}
      ${people === undefined || !more
        ? null
        : html`<div class="pb-entry-actions">
            <label class="pb-label" for=${this.ids.search}>${env.t("assign.search")}</label>
            <input id=${this.ids.search} class="pb-input" type="search" maxlength="100" onChange=${(e: Event) => void this.loadPeople((e.currentTarget as HTMLInputElement).value.trim())} />
          </div>`}
      <p class=${`pb-status${message?.kind === "success" ? " pb-status-success" : ""}`} role="status" aria-live="polite">${message?.kind === "success" ? message.text : ""}</p>
      <p class="pb-form-error" role="alert">${message?.kind === "problem" ? message.text : ""}</p>
      ${this.body()}
    </section>`;
  }
}
