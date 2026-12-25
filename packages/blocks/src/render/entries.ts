/**
 * Entries handed over to a process (ADR-0104): how a form names the process of
 * its table, what is said about each outcome, and the list of entries with
 * their state. The list shows every entry the person may read, also those
 * nobody handed over yet: the person who entered one can do that here, as
 * often as they like, because one entry starts at most one process.
 */
import type { EntryState, ProcessRequest, SubmitResult } from "@papaia-studio/sdk";
import { Component, type ComponentChild } from "preact";

import type { Column, FormBlock, FormProcess, RequestsBlock, StatusTone } from "../types.js";
import { formatAsOf } from "./data-facts.js";
import { cellText, html, tableByName, uid, type Env } from "./env.js";
import { errorKey, isKilled, type DataRow } from "./format.js";
import { REFRESH_ALL, requestKey } from "./hub.js";
import type { MessageKey, Translate } from "./i18n.js";
import { ToneMark } from "./marks.js";
import { RunState, runStatus } from "./requests.js";
import { Empty, Loading } from "./source-block.js";

/** Entries read at a time; the platform answers for at most 50. */
const PAGE = 20;
/** After the connection is back the shell sends what waited on the device; then the list is read again. */
const AFTER_ONLINE_MS = 4_000;

/** The hand-over as the SDK takes it; the link opens the screen that lists the entries. */
export function processRequest(process: FormProcess, table: string, env: Pick<Env, "screens" | "screenId">): ProcessRequest {
  const list = env.screens.screens.find((s) => s.blocks.some((b) => b.type === "requests" && b.table === table));
  return {
    target: process.target,
    fields: Object.fromEntries(process.fields.map((f) => [f.name, f.column])),
    ...(process.link === undefined ? {} : { link: { field: process.link, screen: list?.id ?? env.screenId } }),
  };
}

/** The process a form of this app hands the entries of `table` over to. */
export function processOfTable(env: Pick<Env, "screens" | "screenId">, table: string, target: string): ProcessRequest | undefined {
  const form = env.screens.screens.flatMap((s) => s.blocks).find((b): b is FormBlock => b.type === "form" && b.table === table && b.process?.target === target);
  return form?.process === undefined ? undefined : processRequest(form.process, table, env);
}

/** What an outcome that is not "started" says to the person. */
export function outcomeText(result: Exclude<SubmitResult, { status: "started" }>, t: Translate): string {
  if (result.status === "unclear") return t(result.repeatable ? "entry.unclear_help" : "entry.unclear_old");
  const key = errorKey({ code: result.code, messageKey: result.messageKey }, "error.generic");
  return key === "entry.no_process" ? t(key) : t("entry.not_handed_over", { reason: t(key) });
}

/** A refusal of `flow.submit` as an outcome: nothing was started. A lost answer is no refusal. */
export function refusedOutcome(error: unknown): SubmitResult {
  const { code, messageKey } = (typeof error === "object" && error !== null ? error : {}) as { code?: unknown; messageKey?: unknown };
  if (typeof code !== "string" || isUnanswered(error)) return { status: "unclear", repeatable: true };
  return { status: "open", code, messageKey: typeof messageKey === "string" ? messageKey : "" };
}

const UNANSWERED: ReadonlySet<string> = new Set(["transport_error", "timeout", "internal", "protocol_error", "cancelled"]);

/** Whether an error leaves open what the platform did: the answer was lost or makes no sense. */
export function isUnanswered(error: unknown): boolean {
  const code = typeof error === "object" && error !== null && "code" in error ? error.code : undefined;
  return typeof code !== "string" || UNANSWERED.has(code);
}

const TONES: Readonly<Partial<Record<EntryState["status"], readonly [StatusTone, MessageKey]>>> = {
  open: ["warn", "entry.open"],
  unclear: ["warn", "entry.unclear"],
  submitted: ["neutral", "entry.submitted"],
};

function State({ state, env }: { state: EntryState | undefined; env: Env }): ComponentChild {
  const own = state === undefined ? undefined : TONES[state.status];
  if (own !== undefined) return html`<span class="pb-run-state"><${ToneMark} tone=${own[0]} />${env.t(own[1])}</span>`;
  return html`<${RunState} status=${runStatus(state?.status ?? "unknown")} decision=${state?.decision} env=${env} />`;
}

interface PhotoState {
  readonly status: "closed" | "loading" | "shown" | "failed";
  readonly url?: string;
}

/** A photo opens on demand: a list on a phone must not load twenty of them. */
export class Photo extends Component<{ readonly id: string; readonly name: string; readonly label: string; readonly env: Env }, PhotoState> {
  override state: PhotoState = { status: "closed" };
  private url: string | undefined;
  private mounted = false;

  override componentDidMount(): void {
    this.mounted = true;
  }

  override componentWillUnmount(): void {
    this.mounted = false;
    this.release();
  }

  private release(): void {
    if (this.url !== undefined) URL.revokeObjectURL(this.url);
    this.url = undefined;
  }

  private async toggle(): Promise<void> {
    if (this.state.status === "loading") return;
    if (this.state.status === "shown") {
      this.release();
      this.setState({ status: "closed" });
      return;
    }
    this.setState({ status: "loading" });
    try {
      const blob = await this.props.env.hub.client.media.read(this.props.id);
      if (!this.mounted) return;
      this.url = URL.createObjectURL(blob);
      this.setState({ status: "shown", url: this.url });
    } catch (error) {
      if (isKilled(error)) this.props.env.killed();
      if (this.mounted) this.setState({ status: "failed" });
    }
  }

  override render(): ComponentChild {
    const { env, name, label } = this.props;
    const { status, url } = this.state;
    const alt = env.t("entry.photo_of", { name });
    return html`<div class="pb-entry-photo">
      <button type="button" class="pb-button" aria-expanded=${status === "shown" ? "true" : "false"} aria-label=${`${label}: ${env.t(status === "shown" ? "entry.photo_hide" : "entry.photo_show")} (${name})`} aria-disabled=${status === "loading" ? "true" : undefined} onClick=${() => void this.toggle()}>
        ${env.t(status === "shown" ? "entry.photo_hide" : "entry.photo_show")}
      </button>
      ${status === "loading" ? html`<${Loading} env=${env} />` : null}
      ${status === "shown" ? html`<img class="pb-entry-image" src=${url} alt=${alt} />` : null}
      <p class=${status === "failed" ? "pb-field-error" : undefined} role="alert">${status === "failed" ? env.t("entry.photo_failed") : ""}</p>
    </div>`;
  }
}

interface EntriesState {
  readonly status: "loading" | "ready" | "error";
  readonly rows: readonly DataRow[];
  readonly states: ReadonlyMap<string, EntryState>;
  readonly next: string | undefined;
  readonly error: MessageKey | undefined;
  /** Id of the entry being handed over, or "list" while the list is read. */
  readonly busy: string | undefined;
  readonly message: { readonly kind: "success" | "problem"; readonly text: string } | undefined;
  /** The entry named in the address; `null` when it cannot be read. */
  readonly linked: DataRow | null | undefined;
}

export class Entries extends Component<{ readonly block: RequestsBlock; readonly env: Env }, EntriesState> {
  override state: EntriesState = { status: "loading", rows: [], states: new Map(), next: undefined, error: undefined, busy: undefined, message: undefined, linked: undefined };
  private readonly ids = { title: uid("entries"), linked: uid("entries-linked") };
  private unsubscribe: (() => void) | undefined;
  private generation = 0;
  private timer: ReturnType<typeof setTimeout> | undefined;

  override componentDidMount(): void {
    const { env, block } = this.props;
    this.unsubscribe = env.hub.subscribe((changed) => {
      if (changed === REFRESH_ALL || changed === block.table || changed === requestKey(block.target)) void this.load(false);
    });
    window.addEventListener("online", this.onOnline);
    void this.load(false);
  }

  override componentDidUpdate(previous: { readonly block: RequestsBlock; readonly env: Env }): void {
    const { block, env } = this.props;
    if (previous.block.target !== block.target || previous.block.table !== block.table || previous.env.entryId !== env.entryId) void this.load(false);
  }

  override componentWillUnmount(): void {
    this.unsubscribe?.();
    window.removeEventListener("online", this.onOnline);
    if (this.timer !== undefined) clearTimeout(this.timer);
    this.generation += 1;
  }

  private onOnline = (): void => {
    if (this.timer !== undefined) clearTimeout(this.timer);
    this.timer = setTimeout(() => void this.load(false), AFTER_ONLINE_MS);
  };

  private get table(): string {
    return this.props.block.table ?? "";
  }

  /** State per entry; without an answer the entries stay readable and their state is unknown. */
  private async statesOf(rows: readonly DataRow[]): Promise<Map<string, EntryState>> {
    const { env, block } = this.props;
    const ids = [...new Set(rows.flatMap((r) => (typeof r["id"] === "string" ? [r["id"]] : [])))];
    try {
      return new Map((await env.hub.client.flow.entries(this.table, ids, block.target)).map((s) => [s.id, s]));
    } catch (error) {
      if (isKilled(error)) env.killed();
      return new Map();
    }
  }

  private async load(announce: boolean): Promise<void> {
    const { env } = this.props;
    const generation = ++this.generation;
    this.setState({ busy: "list" });
    try {
      const store = env.hub.client.store;
      const [page, linked] = await Promise.all([
        store.query(this.table, { newestFirst: true, limit: PAGE }),
        env.entryId === undefined ? undefined : store.query(this.table, { where: { id: env.entryId }, limit: 1 }).then((r) => r.rows[0] ?? null),
      ]);
      const states = await this.statesOf(linked === undefined || linked === null ? page.rows : [linked, ...page.rows]);
      if (generation !== this.generation) return;
      this.setState({ status: "ready", rows: page.rows, states, next: page.nextPageToken ?? undefined, error: undefined, busy: undefined, linked });
      if (announce) env.announce(env.t("requests.refreshed"));
    } catch (error) {
      if (generation !== this.generation) return;
      if (isKilled(error)) env.killed();
      this.setState({ status: "error", rows: [], states: new Map(), next: undefined, error: errorKey(error, "error.load"), busy: undefined });
    }
  }

  private async more(): Promise<void> {
    const { env } = this.props;
    const { next, busy } = this.state;
    if (next === undefined || busy !== undefined) return;
    const generation = ++this.generation;
    this.setState({ busy: "list" });
    try {
      const page = await env.hub.client.store.query(this.table, { newestFirst: true, limit: PAGE, pageToken: next });
      const states = await this.statesOf(page.rows);
      if (generation !== this.generation) return;
      this.setState((state) => {
        const known = new Set(state.rows.map((r) => r["id"]));
        return { rows: [...state.rows, ...page.rows.filter((r) => !known.has(r["id"]))], states: new Map([...state.states, ...states]), next: page.nextPageToken ?? undefined, busy: undefined };
      });
    } catch (error) {
      if (generation !== this.generation) return;
      if (isKilled(error)) env.killed();
      this.setState({ busy: undefined, message: { kind: "problem", text: env.t(errorKey(error, "error.load")) } });
    }
  }

  private async submit(id: string, name: string, process: ProcessRequest): Promise<void> {
    const { env, block } = this.props;
    if (this.state.busy !== undefined || env.isKilled || env.editor) return;
    this.setState({ busy: id, message: undefined });
    let result: SubmitResult;
    try {
      result = await env.hub.client.flow.submit(this.table, id, process);
    } catch (error) {
      if (isKilled(error)) env.killed();
      result = refusedOutcome(error);
    }
    this.setState({
      busy: undefined,
      message: result.status === "started" ? { kind: "success", text: env.t("entry.handed_over", { name }) } : { kind: "problem", text: `${name}: ${outcomeText(result, env.t)}` },
    });
    env.hub.requested(block.target);
  }

  private columns(): { readonly label: Column | undefined; readonly shown: readonly Column[] } {
    const { block, env } = this.props;
    const all = tableByName(env.screens, block.table)?.columns ?? [];
    const label = all.find((c) => c.name === block.labelColumn) ?? all.find((c) => c.type !== "photo");
    const shown = block.columns === undefined ? all.filter((c) => c !== label) : block.columns.flatMap((name) => all.find((c) => c.name === name) ?? []);
    return { label, shown };
  }

  private entry(row: DataRow, heading: string | undefined): ComponentChild {
    const { env, block } = this.props;
    const { label, shown } = this.columns();
    const id = typeof row["id"] === "string" ? row["id"] : "";
    const name = (label === undefined ? "" : cellText(env, label.name, row[label.name], label.type)) || env.t("entry.untitled");
    const state = this.state.states.get(id);
    const process = processOfTable(env, this.table, block.target);
    const again = state?.own === true && process !== undefined && (state.status === "open" || (state.status === "unclear" && state.repeatable === true)) ? state.status : undefined;
    const filled = shown.filter((c) => row[c.name] !== null && row[c.name] !== undefined && row[c.name] !== "");
    return html`<li class="pb-entry" key=${id} aria-label=${heading}>
      <div class="pb-entry-head">
        <span class="pb-entry-name">${name}</span>
        <${State} state=${state} env=${env} />
      </div>
      ${filled.length === 0
        ? null
        : html`<dl class="pb-entry-facts">
            ${filled.map((c) => {
              const text = c.label ?? c.name;
              const value = row[c.name];
              return html`<div key=${c.name}><dt>${text}</dt><dd>${c.type === "photo" && typeof value === "string" ? html`<${Photo} key=${value} id=${value} name=${name} label=${text} env=${env} />` : cellText(env, c.name, value, c.type)}</dd></div>`;
            })}
          </dl>`}
      ${state?.runId === undefined ? null : html`<p class="pb-help">${state.at === undefined ? "" : `${env.t("entry.at", { date: formatAsOf(state.at, env) })} · `}${env.t("workflow.other_run", { run: state.runId })}</p>`}
      ${state?.status === "unclear" && state.repeatable !== true ? html`<p class="pb-help">${env.t("entry.unclear_old")}</p>` : null}
      ${again === undefined || process === undefined
        ? null
        : html`<button type="button" class="pb-button" aria-label=${env.t(again === "open" ? "entry.submit_named" : "entry.check_named", { name })} aria-disabled=${this.state.busy !== undefined || env.editor ? "true" : undefined} disabled=${env.isKilled} onClick=${() => void this.submit(id, name, process)}>
            ${env.t(again === "open" ? "entry.submit" : "entry.check")}
          </button>`}
    </li>`;
  }

  private body(): ComponentChild {
    const { env } = this.props;
    const { status, rows, error, next, linked, busy } = this.state;
    if (status === "loading") return html`<${Loading} env=${env} />`;
    if (status === "error") return html`<p class="pb-state pb-state-error" role="alert">${env.t(error ?? "error.load")}</p>`;
    const others = rows.filter((r) => linked === undefined || linked === null || r["id"] !== linked["id"]);
    return html`
      ${linked === null ? html`<p class="pb-state">${env.t("entry.linked_missing")}</p>` : null}
      ${linked === undefined || linked === null ? null : html`<ul class="pb-entries pb-entries-linked">${this.entry(linked, env.t("entry.linked"))}</ul>`}
      ${others.length === 0 && (linked === undefined || linked === null) ? html`<${Empty} text=${env.t("empty.rows")} />` : html`<ul class="pb-entries" aria-labelledby=${this.ids.title}>${others.map((row) => this.entry(row, undefined))}</ul>`}
      ${next === undefined ? null : html`<button type="button" class="pb-button" aria-disabled=${busy === undefined ? undefined : "true"} onClick=${() => void this.more()}>${env.t("entry.more")}</button>`}`;
  }

  override render(): ComponentChild {
    const { block, env } = this.props;
    const title = block.title ?? tableByName(env.screens, block.table)?.label ?? env.t("requests.title");
    const { message, busy } = this.state;
    return html`<section class="pb-card pb-requests" aria-labelledby=${this.ids.title}>
      <div class="pb-card-head">
        <${env.heading(1)} class="pb-card-title" id=${this.ids.title}>${title}<//>
        ${env.editor ? html`<span class="pb-badge">${env.t("requests.sample")}</span>` : null}
        <button type="button" class="pb-button" aria-label=${env.t("requests.refresh_named", { title })} aria-disabled=${busy === undefined ? undefined : "true"} onClick=${() => {
          if (this.state.busy === undefined) void this.load(true);
        }}>${env.t("requests.refresh")}</button>
      </div>
      <p class=${`pb-status${message?.kind === "success" ? " pb-status-success" : ""}`} role="status" aria-live="polite">${message?.kind === "success" ? message.text : ""}</p>
      <p class="pb-form-error" role="alert">${message?.kind === "problem" ? message.text : ""}</p>
      ${this.body()}
    </section>`;
  }
}
