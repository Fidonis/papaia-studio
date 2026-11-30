/**
 * Checklist block. One row per item and period in the block's table
 * (`item`, `done`, `period`, optionally `note`); the period key is the local
 * date (`day`), the date plus shift (`shift`, early 06–14, late 14–22, night
 * 22–06) or `all` (`none`). A new period starts with an empty list.
 */
import { Component, type ComponentChild } from "preact";

import type { ChecklistBlock } from "../types.js";
import { html, tableByName, uid, type Env } from "./env.js";
import { errorKey, formatDayLabel, isKilled, periodKey, shiftOf, type DataRow } from "./format.js";
import type { MessageKey } from "./i18n.js";
import { Failure, Loading } from "./source-block.js";

interface Props {
  readonly block: ChecklistBlock;
  readonly env: Env;
  /** Clock, replaceable in tests. */
  readonly now?: () => Date;
}

interface Entry {
  readonly id: string | undefined;
  readonly done: boolean;
  readonly note: string;
}

interface State {
  readonly status: "loading" | "ready" | "error";
  readonly period: string;
  readonly entries: Readonly<Record<string, Entry>>;
  readonly notes: Readonly<Record<string, string>>;
  readonly busy: string | undefined;
  readonly failure: MessageKey | undefined;
  readonly message: string;
}

export class Checklist extends Component<Props, State> {
  private readonly prefix = uid("check");
  private timer: ReturnType<typeof setInterval> | undefined;
  private unsubscribe: (() => void) | undefined;
  private generation = 0;
  private loadedKey = "";
  private ownChange = false;

  override state: State = { status: "loading", period: "", entries: {}, notes: {}, busy: undefined, failure: undefined, message: "" };

  private now(): Date {
    return this.props.now?.() ?? new Date();
  }

  private key(): string {
    return periodKey(this.props.block.period ?? "day", this.now());
  }

  override componentDidMount(): void {
    this.load();
    this.unsubscribe = this.props.env.hub.subscribe((table) => {
      if (table === this.props.block.table && !this.ownChange) this.load();
    });
    // Shared terminals stay open across shifts: start the next period on time.
    this.timer = setInterval(() => {
      if (this.key() !== this.state.period) this.load();
    }, 60_000);
  }

  override componentDidUpdate(): void {
    const key = `${this.props.block.table}|${this.props.block.period ?? "day"}`;
    if (key !== this.loadedKey) this.load();
  }

  override componentWillUnmount(): void {
    this.unsubscribe?.();
    if (this.timer !== undefined) clearInterval(this.timer);
    this.generation += 1;
  }

  private load(): void {
    const { block, env } = this.props;
    this.loadedKey = `${block.table}|${block.period ?? "day"}`;
    const period = this.key();
    const generation = ++this.generation;
    this.setState({ status: "loading", period, failure: undefined });
    env.hub.client.store.query(block.table, { where: { period }, limit: 1000 }).then(
      (result) => {
        if (generation !== this.generation) return;
        const entries: Record<string, Entry> = {};
        for (const row of result.rows as readonly DataRow[]) {
          const item = row["item"];
          if (typeof item !== "string") continue;
          const id = row["id"];
          entries[item] = {
            id: typeof id === "string" || typeof id === "number" ? String(id) : undefined,
            done: row["done"] === true,
            note: typeof row["note"] === "string" ? row["note"] : "",
          };
        }
        const notes = Object.fromEntries(Object.entries(entries).map(([item, e]) => [item, e.note]));
        this.setState({ status: "ready", entries, notes });
      },
      (error: unknown) => {
        if (generation !== this.generation) return;
        if (isKilled(error)) env.killed();
        this.setState({ status: "error", failure: errorKey(error, "error.load") });
      },
    );
  }

  private async write(item: string, change: { done?: boolean; note?: string }): Promise<void> {
    const { block, env } = this.props;
    if (env.isKilled) return;
    const period = this.state.period;
    const current = this.state.entries[item];
    const next: Entry = { id: current?.id, done: change.done ?? current?.done ?? false, note: change.note ?? current?.note ?? "" };
    // Optimistic: the box changes at once, a failure puts it back.
    this.setState({ busy: item, failure: undefined, entries: { ...this.state.entries, [item]: next } });
    const withNote = block.notes ?? true;
    try {
      let id = current?.id;
      if (id === undefined) {
        const row: Record<string, string | boolean> = { item, done: next.done, period };
        if (withNote && next.note !== "") row["note"] = next.note;
        const result = await env.hub.client.store.insert(block.table, row);
        id = result.ids[0];
      } else {
        const set: Record<string, string | boolean> = { done: next.done };
        if (withNote) set["note"] = next.note;
        await env.hub.client.store.update(block.table, { id }, set);
      }
      this.setState({ busy: undefined, entries: { ...this.state.entries, [item]: { ...next, id } }, message: env.t("check.saved") });
      // Other blocks on the table refresh; this list already shows the change.
      this.ownChange = true;
      env.hub.changed(block.table);
      this.ownChange = false;
    } catch (error) {
      if (isKilled(error)) env.killed();
      const entries = Object.fromEntries(Object.entries(this.state.entries).filter(([key]) => key !== item));
      if (current !== undefined) entries[item] = current;
      this.setState({ busy: undefined, entries, failure: errorKey(error, "error.save"), message: "" });
    }
  }

  private periodLabel(): string {
    const { env, block } = this.props;
    const kind = block.period ?? "day";
    const now = this.now();
    if (kind === "none") return env.t("check.period_none");
    if (kind === "day") return env.t("check.period_day", { date: formatDayLabel(periodKey("day", now), env.locale) });
    const { shift, date } = shiftOf(now);
    return env.t("check.period_shift", { shift: env.t(`shift.${shift}`), date: formatDayLabel(date, env.locale) });
  }

  override render(): ComponentChild {
    const { block, env } = this.props;
    const table = tableByName(env.screens, block.table);
    const title = block.title ?? table?.label ?? block.table;
    const titleId = `${this.prefix}-title`;
    const withNote = block.notes ?? true;
    const done = block.items.filter((item) => this.state.entries[item]?.done === true).length;
    let body: ComponentChild;
    if (this.state.status === "loading" && Object.keys(this.state.entries).length === 0) {
      body = html`<${Loading} env=${env} />`;
    } else if (this.state.status === "error") {
      body = html`<${Failure} env=${env} error=${this.state.failure ?? "error.load"} retry=${() => {
        this.load();
      }} />`;
    } else {
      body = html`<ul class="pb-checklist">
        ${block.items.map((item, i) => {
          const id = `${this.prefix}-${String(i)}`;
          const entry = this.state.entries[item];
          const checked = entry?.done === true;
          return html`<li class=${`pb-check-item${checked ? " pb-done" : ""}`}>
            <div class="pb-check-row">
              <input type="checkbox" class="pb-check" id=${id} checked=${checked} disabled=${this.state.busy === item || env.isKilled} onChange=${(e: Event) => {
                void this.write(item, { done: (e.currentTarget as HTMLInputElement).checked });
              }} />
              <label for=${id}>${item}</label>
            </div>
            ${withNote
              ? html`<input type="text" class="pb-input pb-note" id=${`${id}-note`} maxlength="1000" autocomplete="off" aria-label=${env.t("check.note", { item })}
                  value=${this.state.notes[item] ?? ""} disabled=${env.isKilled}
                  onInput=${(e: Event) => {
                    const note = (e.currentTarget as HTMLInputElement).value;
                    this.setState((state) => ({ notes: { ...state.notes, [item]: note } }));
                  }}
                  onChange=${(e: Event) => {
                    const note = (e.currentTarget as HTMLInputElement).value.trim();
                    if (note !== (this.state.entries[item]?.note ?? "")) void this.write(item, { note });
                  }} />`
              : null}
          </li>`;
        })}
      </ul>`;
    }
    return html`<section class="pb-card pb-checklist-block" aria-labelledby=${titleId}>
      <div class="pb-card-head">
        <${env.heading(1)} class="pb-card-title" id=${titleId}>${title}<//>
        <span class="pb-count">${this.periodLabel()}</span>
      </div>
      <div class="pb-progress-row">
        <progress class="pb-progress" max=${block.items.length} value=${done} aria-labelledby=${`${this.prefix}-progress`}></progress>
        <span id=${`${this.prefix}-progress`}>${env.t("check.progress", { done, total: block.items.length })}</span>
      </div>
      ${body}
      <p class="pb-status" role="status" aria-live="polite">${this.state.message}</p>
      ${this.state.failure !== undefined && this.state.status !== "error" ? html`<p class="pb-state pb-state-error" role="alert">${env.t(this.state.failure)}</p>` : null}
    </section>`;
  }
}
