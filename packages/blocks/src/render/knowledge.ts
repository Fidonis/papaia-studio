/**
 * Blocks over connector tools (ADR-0070): documents, page and ask.
 *
 * A question box may keep a question the answer did not help with in an app
 * table (`unanswered`, ADR-0115). Only the person decides that, with a button;
 * only the question is stored, and the box is empty afterwards, so that the
 * next person at a shared terminal sees neither question nor answer.
 *
 * Every call goes through the SDK and the gateway (`data.call`), which checks
 * the manifest permission, the person's rights and the data class. Results are
 * shown as text only: nothing from a source is ever parsed as HTML, and links
 * open through the shell, which asks the person first.
 */
import { Component, type ComponentChild } from "preact";

import type { AskBlock, DocumentsBlock, PageBlock } from "../types.js";
import { cellText, fieldFormat, html, uid, type Env } from "./env.js";
import { errorKey, isKilled, type DataRow } from "./format.js";
import type { MessageKey } from "./i18n.js";
import { Empty, Failure, Loading, SourceBlock, type SourceState } from "./source-block.js";

/** Text of a field, in the format the app gave it; objects and lists are not shown as text. */
export function fieldText(row: DataRow | undefined, field: string | undefined, env?: Pick<Env, "screens" | "locale" | "t">): string {
  if (row === undefined || field === undefined) return "";
  const value = row[field];
  if (env !== undefined && typeof value !== "object" && fieldFormat(env.screens, field) !== undefined) return cellText(env, field, value, undefined);
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return "";
}

/** Paragraphs of a plain text: blank lines separate them. */
export function paragraphs(text: string): string[] {
  return text
    .split(/\n\s*\n/u)
    .map((p) => p.trim())
    .filter((p) => p !== "");
}

/** Only https links are offered; everything else is shown without a link. */
export function safeLink(value: string): string | undefined {
  try {
    const url = new URL(value);
    return url.protocol === "https:" ? url.href : undefined;
  } catch {
    return undefined;
  }
}

/** Titles of a citations field: strings, or objects with a `title` or `name`. */
export function citations(row: DataRow | undefined, field: string | undefined): string[] {
  if (row === undefined || field === undefined) return [];
  const value = row[field];
  if (!Array.isArray(value)) return [];
  return value
    .map((item: unknown) => {
      if (typeof item === "string") return item;
      if (typeof item === "object" && item !== null) {
        const record = item as Record<string, unknown>;
        const title = record["title"] ?? record["name"];
        return typeof title === "string" ? title : "";
      }
      return "";
    })
    .filter((t) => t !== "")
    .slice(0, 20);
}

interface DocumentsState extends SourceState {
  readonly query: string;
  readonly searched: boolean;
}

export class Documents extends SourceBlock<DocumentsBlock, { query: string; searched: boolean }> {
  override state: DocumentsState = { status: "loading", rows: [], error: undefined, query: "", searched: false };
  private readonly ids = { title: uid("docs"), search: uid("docs-search") };
  private searchGeneration = 0;

  /** Text of the search whose hits are shown. */
  private searchedFor = "";

  private search = (event: Event): void => {
    event.preventDefault();
    const query = this.state.query.trim();
    if (query === "" || this.props.block.searchArg === undefined) {
      this.load(true);
      this.setState({ searched: false });
      return;
    }
    this.searchedFor = query;
    this.setState({ status: "loading", error: undefined, searched: true });
    this.find(query);
  };

  /** A refresh keeps the hits of a search and only looks for them again. */
  protected override reload(): void {
    if (this.state.searched) this.find(this.searchedFor);
    else super.reload();
  }

  /** Loads and searches replace each other: only the answer to the latest of them is shown. */
  protected override load(showLoading: boolean): void {
    this.searchGeneration += 1;
    super.load(showLoading);
  }

  private find(query: string): void {
    const { block, env } = this.props;
    if (block.searchArg === undefined) return;
    this.outdate();
    const generation = ++this.searchGeneration;
    env.hub.callTool(block.source, { [block.searchArg]: query }).then(
      (rows) => {
        if (generation === this.searchGeneration) this.setState({ status: "ready", rows, error: undefined, cut: undefined, unclear: undefined, asOf: undefined });
      },
      (error: unknown) => {
        if (generation !== this.searchGeneration) return;
        if (isKilled(error)) env.killed();
        this.setState({ status: "error", rows: [], error: errorKey(error, "error.load") });
      },
    );
  }

  private open(url: string): void {
    void this.props.env.hub.client.ui.openLink(url).catch(() => undefined);
  }

  override render(): ComponentChild {
    const { block, env } = this.props;
    const { rows: filtered, ignored } = this.filtered();
    const rows = filtered.slice(0, block.pageSize ?? 10);
    const title = block.title ?? env.t("documents.title");
    let body = this.stateView();
    if (body === undefined) {
      body =
        rows.length === 0
          ? html`<${Empty} text=${env.t(this.state.rows.length > 0 ? "empty.filter" : this.state.searched ? "empty.search" : "empty.rows")} />`
          : html`<ul class="pb-docs">
              ${rows.map((row) => {
                const name = fieldText(row, block.titleField, env) || env.t("documents.untitled");
                const link = safeLink(fieldText(row, block.linkField));
                const date = block.dateField === undefined ? "" : cellText(env, block.dateField, row[block.dateField], undefined);
                const text = fieldText(row, block.textField, env);
                return html`<li class="pb-doc">
                  ${link === undefined
                    ? html`<p class="pb-doc-title">${name}</p>`
                    : html`<button type="button" class="pb-link pb-doc-title" onClick=${() => {
                        this.open(link);
                      }}>${name}</button>`}
                  ${date === "" ? null : html`<p class="pb-doc-meta">${date}</p>`}
                  ${text === "" ? null : html`<p class="pb-doc-text">${text.slice(0, 400)}</p>`}
                </li>`;
              })}
            </ul>`;
    }
    return html`<section class="pb-card pb-docs-block" aria-labelledby=${this.ids.title}>
      <${env.heading(1)} class="pb-card-title" id=${this.ids.title}>${title}<//>
      ${block.searchArg === undefined
        ? null
        : html`<form class="pb-search pb-toolbar" role="search" onSubmit=${this.search}>
            <label for=${this.ids.search}>${env.t("table.search")}</label>
            <input id=${this.ids.search} class="pb-input" type="search" autocomplete="off" maxlength="200" value=${this.state.query} onInput=${(e: Event) => {
              this.setState({ query: (e.currentTarget as HTMLInputElement).value });
            }} />
            <button type="submit" class="pb-button">${env.t("documents.search")}</button>
          </form>`}
      <div aria-live="polite">${body}</div>
      ${this.notes(ignored)}
    </section>`;
  }
}

export class Page extends SourceBlock<PageBlock> {
  override state: SourceState = { status: "loading", rows: [], error: undefined };
  private readonly titleId = uid("page");

  override render(): ComponentChild {
    const { block, env } = this.props;
    const { rows, ignored } = this.filtered();
    const row = rows[0];
    const title = block.title ?? (fieldText(row, block.titleField, env) || env.t("page.title"));
    const text = paragraphs(fieldText(row, block.field, env));
    const body =
      this.stateView() ??
      (text.length === 0 ? html`<${Empty} text=${env.t("page.empty")} />` : html`<div class="pb-text">${text.map((p) => html`<p>${p}</p>`)}</div>`);
    return html`<section class="pb-card pb-page" aria-labelledby=${this.titleId}>
      <${env.heading(1)} class="pb-card-title" id=${this.titleId}>${title}<//>
      ${body}
      ${this.notes(ignored)}
    </section>`;
  }
}

interface AskState {
  readonly question: string;
  readonly status: "idle" | "loading" | "ready" | "error";
  readonly answer: DataRow | undefined;
  readonly error: MessageKey | undefined;
  /** The question that was answered, as it was asked; what is passed on. */
  readonly asked: string;
  readonly passing: "idle" | "busy" | "done" | "error";
  readonly passError: MessageKey | undefined;
}

export class Ask extends Component<{ readonly block: AskBlock; readonly env: Env }, AskState> {
  override state: AskState = { question: "", status: "idle", answer: undefined, error: undefined, asked: "", passing: "idle", passError: undefined };
  private readonly ids = { title: uid("ask"), input: uid("ask-input") };
  private generation = 0;

  override componentWillUnmount(): void {
    this.generation += 1;
  }

  private submit = (event: Event): void => {
    event.preventDefault();
    const { block, env } = this.props;
    const question = this.state.question.trim();
    if (question === "" || env.editor || env.isKilled) return;
    const generation = ++this.generation;
    this.setState({ status: "loading", error: undefined, asked: question, passing: "idle", passError: undefined });
    env.hub.callTool(block.source, { [block.questionArg]: question }).then(
      (rows) => {
        if (generation === this.generation) this.setState({ status: "ready", answer: rows[0], error: undefined });
      },
      (error: unknown) => {
        if (generation !== this.generation) return;
        if (isKilled(error)) env.killed();
        this.setState({ status: "error", error: errorKey(error, "error.generic") });
      },
    );
  };

  /** Keeps the question in the app table and empties the box (ADR-0115). */
  private passOn = async (): Promise<void> => {
    const { block, env } = this.props;
    const target = block.unanswered;
    const question = this.state.asked;
    if (target === undefined || question === "" || env.editor || env.isKilled || this.state.passing === "busy") return;
    const generation = this.generation;
    this.setState({ passing: "busy", passError: undefined });
    try {
      await env.hub.client.store.insert(target.table, { [target.column]: question });
      if (generation !== this.generation) return;
      this.setState({ question: "", status: "idle", answer: undefined, asked: "", passing: "done" });
      env.hub.changed(target.table);
    } catch (error) {
      if (isKilled(error)) env.killed();
      if (generation === this.generation) this.setState({ passing: "error", passError: errorKey(error, "error.save") });
    }
  };

  /** The offer to pass the question on, after an answer that may not have helped. */
  private passOffer(answered: boolean): ComponentChild {
    const { block, env } = this.props;
    if (block.unanswered === undefined) return null;
    const busy = this.state.passing === "busy";
    return html`<div class="pb-ask-pass">
      ${this.state.passing === "error" ? html`<${Failure} env=${env} error=${this.state.passError ?? "error.save"} />` : null}
      <button type="button" class=${`pb-button${answered ? " pb-button-quiet" : " pb-button-primary"}`} disabled=${busy || env.isKilled} onClick=${() => void this.passOn()}>
        ${answered ? env.t("ask.not_helped") : env.t("ask.pass_on")}
      </button>
    </div>`;
  }

  override render(): ComponentChild {
    const { block, env } = this.props;
    const answer = paragraphs(fieldText(this.state.answer, block.answerField, env));
    const sources = citations(this.state.answer, block.citationsField);
    let result: ComponentChild = null;
    if (this.state.status === "loading") result = html`<${Loading} env=${env} />`;
    else if (this.state.status === "error") result = html`<${Failure} env=${env} error=${this.state.error ?? "error.generic"} />`;
    else if (this.state.status === "ready")
      result =
        answer.length === 0
          ? html`<${Empty} text=${env.t("ask.none")} />${this.passOffer(false)}`
          : html`<div class="pb-answer">
                ${answer.map((p) => html`<p>${p}</p>`)}
                ${sources.length === 0
                  ? null
                  : html`<p class="pb-doc-meta">${env.t("ask.sources")}</p>
                      <ul class="pb-citations">${sources.map((s) => html`<li>${s}</li>`)}</ul>`}
              </div>
              ${this.passOffer(true)}`;
    else if (this.state.passing === "done") result = html`<p class="pb-status pb-status-success" role="status" aria-live="polite">${env.t("ask.passed_on")}</p>`;
    return html`<section class="pb-card pb-ask" aria-labelledby=${this.ids.title}>
      <${env.heading(1)} class="pb-card-title" id=${this.ids.title}>${block.label ?? env.t("ask.title")}<//>
      <form class="pb-ask-form" onSubmit=${this.submit}>
        <label for=${this.ids.input}>${env.t("ask.question")}</label>
        <textarea id=${this.ids.input} class="pb-input" rows="2" maxlength="1000" value=${this.state.question} onInput=${(e: Event) => {
          this.setState({ question: (e.currentTarget as HTMLTextAreaElement).value });
        }}></textarea>
        <button type="submit" class="pb-button pb-button-primary" disabled=${this.state.status === "loading" || env.isKilled}>${env.t("ask.submit")}</button>
      </form>
      <div aria-live="polite">${result}</div>
    </section>`;
  }
}
