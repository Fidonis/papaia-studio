/**
 * Document block (ADR-0103): photograph a document or choose a PDF, have a model
 * copy it and fill in the fields, compare both side by side, correct, save.
 *
 * Nothing is saved before the person says so. A value the model did not read is
 * an empty field with a note, never a guess; a value that the copied text does
 * not hold is marked. The dangerous goods check runs here, on the copied text
 * and on what stands in the fields right now, so a correction changes it at
 * once. Saving adds a new row and changes none.
 */
import type { CapturedPhoto, DocumentFieldReading, DocumentFieldRequest, DocumentFieldType, DocumentReading, Row } from "@papaia-studio/sdk";
import { Component, createRef, type ComponentChild } from "preact";

import { checkDangerousGoods, type DangerousGoodsArticle, type DangerousGoodsResult, type DangerousGoodsSign, type DangerousGoodsState } from "../checks/dangerous-goods.js";
import type { Column, DocumentBlock, DocumentField, StatusTone } from "../types.js";
import { html, tableByName, uid, type Env } from "./env.js";
import { errorKey, isKilled, type Value } from "./format.js";
import type { MessageKey, Translate } from "./i18n.js";
import { columnInput, parseDraft, toDraft, type Draft } from "./inputs.js";
import { ToneMark } from "./marks.js";

export const DEFAULT_PAGES = 4;
/** Rows of the customer's list read at most, in pages of a thousand. */
const LIST_PAGES = 10;
const LIST_PAGE = 1000;

interface BoundField {
  readonly field: DocumentField;
  readonly column: Column;
  readonly label: string;
}

interface Articles {
  readonly rows: readonly DangerousGoodsArticle[];
  readonly missing: boolean;
}

interface State {
  readonly phase: "start" | "reading" | "review";
  readonly pages: readonly CapturedPhoto[];
  /** Object URLs of the pages; `null` when a page cannot be shown. */
  readonly images: readonly (string | null | undefined)[];
  readonly shown: number;
  readonly large: boolean;
  readonly reading: DocumentReading | undefined;
  readonly articles: Articles;
  readonly drafts: Readonly<Record<string, Draft>>;
  /** Fields the person has changed: the notes about the reading no longer apply. */
  readonly touched: Readonly<Record<string, true>>;
  readonly errors: Readonly<Record<string, MessageKey>>;
  readonly saving: boolean;
  readonly failure: MessageKey | undefined;
  readonly success: string;
  /** False once the platform said that the model of the block reads no images. */
  readonly canRead: boolean;
}

const EMPTY: Pick<State, "phase" | "pages" | "images" | "shown" | "large" | "reading" | "articles" | "drafts" | "touched" | "errors" | "saving" | "failure"> = {
  phase: "start",
  pages: [],
  images: [],
  shown: 0,
  large: false,
  reading: undefined,
  articles: { rows: [], missing: false },
  drafts: {},
  touched: {},
  errors: {},
  saving: false,
  failure: undefined,
};

const PARSE_ERRORS = { missing: "form.missing", number: "form.number", integer: "form.integer" } as const;

/** `none` is no green light: it gets the neutral mark. */
const TONES: Readonly<Record<DangerousGoodsState, StatusTone>> = { found: "bad", possible: "warn", none: "neutral", unreadable: "warn" };

/** Yes/no is asked in words: an empty box would look like a "no" that nobody read. */
function askedAs(column: Column, t: Translate): Column {
  return column.type === "boolean" ? { ...column, type: "choice", options: [t("value.yes"), t("value.no")] } : column;
}

/** A list cell as text; a list holds texts and numbers. */
function cell(value: unknown): string {
  return typeof value === "string" || typeof value === "number" ? String(value) : "";
}

export function signText(sign: DangerousGoodsSign, t: Translate): string {
  const what = sign.un !== undefined && sign.rule !== "un_number" ? `${t(`dangerous.rule.${sign.rule}`)} (UN ${sign.un})` : t(`dangerous.rule.${sign.rule}`);
  if (sign.rule === "model") return t(sign.text === "yes" ? "dangerous.model_yes" : "dangerous.model_unclear");
  const place = sign.field !== undefined ? t("dangerous.in_field", { field: sign.field }) : sign.page !== undefined ? t("dangerous.on_page", { page: sign.page }) : "";
  return `${what}: ${t("dangerous.quote", { text: sign.text })}${place === "" ? "" : ` (${place})`}`;
}

export class DocumentReader extends Component<{ readonly block: DocumentBlock; readonly env: Env }, State> {
  private readonly prefix = uid("document");
  private readonly reviewRef = createRef<HTMLElement>();
  private readonly formRef = createRef<HTMLFormElement>();
  private abort: AbortController | undefined;
  private mounted = false;
  /** Counts documents: an answer that belongs to an earlier one is dropped. */
  private generation = 0;

  override state: State = { ...EMPTY, success: "", canRead: true };

  override componentDidMount(): void {
    this.mounted = true;
    void this.askForModel();
  }

  override componentDidUpdate(previous: { readonly block: DocumentBlock }): void {
    if (previous.block.model !== this.props.block.model) void this.askForModel();
    if (previous.block.table !== this.props.block.table) this.reset();
  }

  override componentWillUnmount(): void {
    this.mounted = false;
    this.reset();
  }

  /** Whether the model reads images, so that nobody photographs three pages in vain. */
  private async askForModel(): Promise<void> {
    const { block, env } = this.props;
    try {
      const { imageModels } = await env.hub.client.app.info();
      if (this.mounted) this.setState({ canRead: imageModels === undefined || imageModels.includes(block.model) });
    } catch {
      // Not known: the reading itself will say it.
    }
  }

  private reset(success = ""): void {
    this.generation += 1;
    this.abort?.abort();
    this.abort = undefined;
    for (const url of this.state.images) if (typeof url === "string") URL.revokeObjectURL(url);
    if (this.mounted) this.setState({ ...EMPTY, success });
  }

  private fields(): BoundField[] {
    const table = tableByName(this.props.env.screens, this.props.block.table);
    return this.props.block.fields.flatMap((field) => {
      const column = table?.columns.find((c) => c.name === field.column);
      return column === undefined ? [] : [{ field, column, label: field.label ?? column.label ?? column.name }];
    });
  }

  private fieldId(column: string): string {
    return `${this.prefix}-${column}`;
  }

  // ---------------------------------------------------------------- reading
  private readonly start = async (): Promise<void> => {
    const { block, env } = this.props;
    if (this.state.phase === "reading" || env.isKilled) return;
    this.setState({ failure: undefined, success: "" });
    const generation = this.generation;
    let pages: readonly CapturedPhoto[];
    try {
      ({ pages } = await env.hub.client.media.captureDocument({ maxPages: block.maxPages ?? DEFAULT_PAGES }));
    } catch (error) {
      const code = typeof error === "object" && error !== null && "code" in error ? error.code : undefined;
      if (code === "media_cancelled" || code === "cancelled" || generation !== this.generation) return;
      this.fail(error);
      return;
    }
    if (generation !== this.generation) return;
    this.reset();
    this.setState({ pages, images: pages.map(() => undefined), success: "" });
    await this.read(pages);
  };

  private async read(pages: readonly CapturedPhoto[]): Promise<void> {
    const { block, env } = this.props;
    const generation = this.generation;
    const abort = new AbortController();
    this.abort = abort;
    this.setState({ phase: "reading", failure: undefined });
    env.announce(env.t("document.reading"));
    void this.loadImages(pages, generation);
    const articles = this.loadArticles();
    let reading: DocumentReading | undefined;
    let failure: MessageKey | undefined;
    try {
      reading = await env.hub.client.documents.read(
        { model: block.model, pages: pages.map((p) => p.attachmentId), fields: this.requests(), ...(block.check === undefined ? {} : { checks: [block.check.kind] }) },
        { signal: abort.signal },
      );
    } catch (error) {
      if (generation !== this.generation) return;
      if (isKilled(error)) env.killed();
      failure = abort.signal.aborted ? undefined : errorKey(error, "document.failed");
    }
    const list = await articles;
    if (generation !== this.generation) return;
    this.review(reading, list, failure);
  }

  /** Opens the fields: filled from a reading, or empty when there is none. */
  private review(reading: DocumentReading | undefined, articles: Articles, failure: MessageKey | undefined): void {
    const { env } = this.props;
    const drafts = Object.fromEntries(this.fields().map(({ column }) => [column.name, this.draftOf(column, reading?.fields[column.name])]));
    this.abort = undefined;
    this.setState({ phase: "review", reading, articles, drafts, touched: {}, errors: {}, failure }, () => {
      this.reviewRef.current?.focus();
    });
    env.announce(env.t(reading === undefined ? "document.fill_in" : "document.compare"));
  }

  private readonly byHand = async (): Promise<void> => {
    if (this.props.env.isKilled) return;
    this.reset();
    const generation = this.generation;
    const articles = await this.loadArticles();
    if (generation === this.generation) this.review(undefined, articles, undefined);
  };

  private requests(): DocumentFieldRequest[] {
    return this.fields().flatMap(({ field, column, label }) =>
      column.type === "photo"
        ? []
        : [{ name: column.name, label, type: column.type satisfies DocumentFieldType, ...(column.type === "choice" ? { options: column.options ?? [] } : {}), ...(field.hint === undefined || field.hint === "" ? {} : { hint: field.hint }) }],
    );
  }

  private draftOf(column: Column, read: DocumentFieldReading | undefined): Draft {
    const { env } = this.props;
    if (read?.status !== "read" || read.value === null) return "";
    if (column.type === "boolean") return env.t(read.value === true ? "value.yes" : "value.no");
    // The model names a time as printed: it is the local one, as the input shows it.
    if (column.type === "datetime") return String(read.value).slice(0, 16);
    return toDraft(column, read.value, env.locale);
  }

  private async loadImages(pages: readonly CapturedPhoto[], generation: number): Promise<void> {
    const { env } = this.props;
    for (const [index, page] of pages.entries()) {
      let url: string | null = null;
      try {
        const blob = await env.hub.client.media.read(page.attachmentId);
        if (blob.size > 0) url = URL.createObjectURL(blob);
      } catch {
        // The page is stored; only its picture is missing here, and the block says so.
      }
      if (generation !== this.generation) {
        if (url !== null) URL.revokeObjectURL(url);
        return;
      }
      this.setState((state) => ({ images: state.images.map((old, i) => (i === index ? url : old)) }));
    }
  }

  /** The customer's list. A list that is only partly known must not look complete. */
  private async loadArticles(): Promise<Articles> {
    const { block, env } = this.props;
    const list = block.check?.articles;
    if (list === undefined) return { rows: [], missing: false };
    const rows: DangerousGoodsArticle[] = [];
    try {
      let pageToken: string | undefined;
      for (let page = 0; page < LIST_PAGES; page += 1) {
        const found = await env.hub.client.store.query(list.table, { limit: LIST_PAGE, ...(pageToken === undefined ? {} : { pageToken }) });
        for (const row of found.rows) rows.push({ article: cell(row[list.articleColumn]), un: cell(row[list.unColumn]) });
        if (found.nextPageToken === null) return { rows, missing: false };
        pageToken = found.nextPageToken;
      }
    } catch (error) {
      if (isKilled(error)) env.killed();
    }
    return { rows, missing: true };
  }

  private fail(error: unknown): void {
    const { env } = this.props;
    if (isKilled(error)) env.killed();
    this.setState({ failure: errorKey(error, "document.failed") });
  }

  // ----------------------------------------------------------------- saving
  private check(): DangerousGoodsResult | undefined {
    if (this.props.block.check === undefined) return undefined;
    const { reading, articles, drafts } = this.state;
    return checkDangerousGoods({
      pages: reading?.pages ?? [],
      complete: reading?.complete ?? false,
      fields: this.fields().map(({ column, label }) => ({ label, value: String(drafts[column.name] ?? "") })),
      opinion: reading?.opinions.dangerous_goods,
      articles: articles.rows,
      articlesMissing: articles.missing,
    });
  }

  private set(column: string, value: Draft): void {
    this.setState((state) => ({
      drafts: { ...state.drafts, [column]: value },
      touched: { ...state.touched, [column]: true },
      errors: Object.fromEntries(Object.entries(state.errors).filter(([key]) => key !== column)),
    }));
  }

  /** What the fields say as a row, or what is wrong with them. */
  private row(): { readonly row: Row; readonly errors: Readonly<Record<string, MessageKey>> } {
    const { env } = this.props;
    const row: Record<string, Exclude<Value, object | undefined>> = {};
    const errors: Record<string, MessageKey> = {};
    for (const { column } of this.fields()) {
      const parsed = parseDraft(askedAs(column, env.t), this.state.drafts[column.name] ?? "", env.locale);
      if (!parsed.ok) errors[column.name] = PARSE_ERRORS[parsed.error];
      // Empty fields are left out instead of written as null.
      else if (parsed.value !== null) row[column.name] = column.type === "boolean" ? parsed.value === env.t("value.yes") : parsed.value;
    }
    return { row, errors };
  }

  private readonly save = async (event: Event): Promise<void> => {
    event.preventDefault();
    const { block, env } = this.props;
    if (this.state.saving || this.state.phase !== "review" || env.isKilled) return;
    const { row, errors } = this.row();
    const wrong = this.fields().find((f) => f.column.name in errors);
    if (wrong !== undefined) {
      this.setState({ errors, failure: "form.errors" });
      this.formRef.current?.querySelector<HTMLElement>(`#${this.fieldId(wrong.column.name)}`)?.focus();
      return;
    }
    const { reading, pages } = this.state;
    const result = this.check();
    const text = (reading?.pages ?? []).join("\n\n").trim();
    const [first] = pages;
    const extra: Record<string, string> = {};
    if (block.pageColumn !== undefined && first !== undefined) extra[block.pageColumn] = first.attachmentId;
    if (block.textColumn !== undefined && text !== "") extra[block.textColumn] = text;
    if (result !== undefined && block.check?.resultColumn !== undefined) extra[block.check.resultColumn] = result.state;
    if (result !== undefined && block.check?.signsColumn !== undefined) extra[block.check.signsColumn] = this.lines(result).join("\n");
    this.setState({ saving: true, failure: undefined });
    try {
      const { queued } = await env.hub.client.store.insert(block.table, { ...row, ...extra });
      this.reset(queued === true ? env.t("form.queued") : block.successMessage !== undefined && block.successMessage !== "" ? block.successMessage : env.t("form.success"));
      env.hub.changed(block.table);
    } catch (error) {
      if (isKilled(error)) env.killed();
      this.setState({ saving: false, failure: errorKey(error, "error.save") });
    }
  };

  /** Everything the check has to say, one sentence per line. */
  private lines(result: DangerousGoodsResult): string[] {
    const { t } = this.props.env;
    return [
      ...result.signs.map((s) => signText(s, t)),
      ...(result.statement === undefined ? [] : [t("dangerous.statement", { text: result.statement })]),
      ...result.gaps.map((gap) => t(`dangerous.gap.${gap}`)),
    ];
  }

  // -------------------------------------------------------------- rendering
  private startView(): ComponentChild {
    const { block, env } = this.props;
    const { canRead } = this.state;
    const most = block.maxPages ?? DEFAULT_PAGES;
    return html`<div class="pb-document-start">
      ${canRead
        ? html`<p class="pb-help" id=${`${this.prefix}-hint`}>${env.t(most === 1 ? "document.hint_one" : "document.hint", { count: most })}</p>`
        : html`<p class="pb-note" role="status">${env.t("document.no_model")}</p>`}
      <div class="pb-form-actions">
        ${canRead
          ? html`<button type="button" class="pb-button pb-button-primary pb-button-large" aria-describedby=${`${this.prefix}-hint`} disabled=${env.isKilled} onClick=${() => void this.start()}>${env.t("document.start")}</button>`
          : null}
        <button type="button" class=${`pb-button${canRead ? " pb-button-quiet" : ""}`} disabled=${env.isKilled} onClick=${() => void this.byHand()}>${env.t("document.by_hand")}</button>
      </div>
    </div>`;
  }

  private readingView(): ComponentChild {
    const { env } = this.props;
    return html`<div class="pb-document-wait">
      <p class="pb-document-busy" role="status">${env.t("document.reading")}</p>
      <p class="pb-help">${env.t("document.reading_hint")}</p>
      <button type="button" class="pb-button" onClick=${() => this.abort?.abort()}>${env.t("document.stop")}</button>
    </div>`;
  }

  private pagesView(): ComponentChild {
    const { env } = this.props;
    const { pages, images, shown, large } = this.state;
    if (pages.length === 0) return null;
    const image = images[shown];
    const step = (to: number) => () => {
      this.setState({ shown: to });
    };
    return html`<div class="pb-document-pages">
      <div class=${`pb-document-page${large ? " pb-document-page-large" : ""}`} tabindex="0" role="group" aria-label=${env.t("document.page_of", { page: shown + 1, pages: pages.length })}>
        ${typeof image === "string"
          ? html`<img src=${image} alt=${env.t("document.page_alt", { page: shown + 1 })} />`
          : html`<p class="pb-help">${env.t(image === null ? (env.editor ? "document.page_sample" : "document.page_missing") : "document.page_loading")}</p>`}
      </div>
      <div class="pb-document-tools">
        ${pages.length > 1
          ? html`<button type="button" class="pb-button" disabled=${shown === 0} onClick=${step(shown - 1)}>${env.t("table.prev")}</button>
              <span role="status">${env.t("document.page_of", { page: shown + 1, pages: pages.length })}</span>
              <button type="button" class="pb-button" disabled=${shown === pages.length - 1} onClick=${step(shown + 1)}>${env.t("table.next")}</button>`
          : null}
        ${typeof image === "string" ? html`<button type="button" class="pb-button" aria-pressed=${large ? "true" : "false"} onClick=${() => { this.setState({ large: !large }); }}>${env.t("document.enlarge")}</button>` : null}
      </div>
    </div>`;
  }

  /** What has to be said about how a field was read. */
  private noteOf(name: string): MessageKey | undefined {
    const read = this.state.reading?.fields[name];
    if (read === undefined || this.state.touched[name] === true) return undefined;
    if (read.status === "not_read") return "document.not_read";
    if (read.status === "unusable") return "document.unusable";
    return read.inText === false ? "document.not_in_text" : undefined;
  }

  private fieldView({ field, column, label }: BoundField): ComponentChild {
    const { env } = this.props;
    const id = this.fieldId(column.name);
    const error = this.state.errors[column.name];
    const note = this.noteOf(column.name);
    const ids = { help: field.hint === undefined || field.hint === "" ? undefined : `${id}-help`, note: note === undefined ? undefined : `${id}-note`, error: error === undefined ? undefined : `${id}-error` };
    const describedBy = Object.values(ids).filter((x) => x !== undefined).join(" ") || undefined;
    return html`<div class=${`pb-field${note === undefined ? "" : " pb-field-unsure"}`} key=${column.name}>
      <label class="pb-label" for=${id}>${label}${column.required === true ? html` <span class="pb-required">(${env.t("form.required")})</span>` : null}</label>
      ${columnInput({ id, column: askedAs(column, env.t), value: this.state.drafts[column.name] ?? "", invalid: error !== undefined, describedBy, t: env.t, disabled: this.state.saving, onChange: (v) => {
        this.set(column.name, v);
      } })}
      ${ids.note === undefined || note === undefined ? null : html`<p class="pb-field-note" id=${ids.note}><${ToneMark} tone="warn" />${env.t(note)}</p>`}
      ${ids.help === undefined ? null : html`<p class="pb-help" id=${ids.help}>${field.hint}</p>`}
      ${ids.error === undefined || error === undefined ? null : html`<p class="pb-field-error" id=${ids.error}>${env.t(error, { field: label })}</p>`}
    </div>`;
  }

  private resultView(): ComponentChild {
    const { env } = this.props;
    const result = this.check();
    if (result === undefined) return null;
    const lines = this.lines(result);
    const titleId = `${this.prefix}--check`;
    return html`<section class=${`pb-dangerous pb-dangerous-${result.state}`} aria-labelledby=${titleId}>
      <${env.heading(2)} class="pb-dangerous-title" id=${titleId}><${ToneMark} tone=${TONES[result.state]} />${env.t("dangerous.title")}: ${env.t(`dangerous.${result.state}`)}<//>
      <p>${env.t(`dangerous.${result.state}_text`)}</p>
      ${lines.length === 0 ? null : html`<ul class="pb-dangerous-signs">${lines.map((line) => html`<li key=${line}>${line}</li>`)}</ul>`}
      <p class="pb-dangerous-advice">${env.t("dangerous.advice")}</p>
    </section>`;
  }

  private reviewView(): ComponentChild {
    const { block, env } = this.props;
    const { reading, pages, saving, failure } = this.state;
    const text = reading?.pages.join("\n\n") ?? "";
    return html`<div class=${`pb-document-review${pages.length === 0 ? " pb-document-alone" : ""}`}>
      ${this.pagesView()}
      <div class="pb-document-values">
        <p class="pb-document-lead" ref=${this.reviewRef} tabindex="-1">${env.t(reading === undefined ? "document.fill_in" : "document.compare")}</p>
        ${reading !== undefined && env.editor ? html`<p><span class="pb-badge">${env.t("document.sample")}</span></p>` : null}
        ${reading !== undefined && !reading.complete ? html`<p class="pb-note" role="status">${env.t("document.incomplete")}</p>` : null}
        <form class="pb-form" ref=${this.formRef} novalidate aria-labelledby=${`${this.prefix}--Heading`} onSubmit=${this.save}>
          ${this.fields().map((f) => this.fieldView(f))}
          ${this.resultView()}
          ${text.trim() === "" ? null : html`<details class="pb-document-text"><summary>${env.t("document.text")}</summary><pre>${text}</pre></details>`}
          <div class="pb-form-actions">
            <button type="submit" class="pb-button pb-button-primary pb-button-large" disabled=${saving || env.isKilled}>${block.submitLabel !== undefined && block.submitLabel !== "" ? block.submitLabel : env.t("document.save")}</button>
            ${reading === undefined && pages.length > 0 && this.state.canRead
              ? html`<button type="button" class="pb-button" disabled=${saving || env.isKilled} onClick=${() => void this.read(pages)}>${env.t("document.again")}</button>`
              : null}
            <button type="button" class="pb-button pb-button-quiet" disabled=${saving} onClick=${() => { this.reset(); }}>${env.t("document.discard")}</button>
          </div>
        </form>
        <p class="pb-form-error" role="alert">${failure === undefined ? "" : env.t(failure)}</p>
      </div>
    </div>`;
  }

  override render(): ComponentChild {
    const { block, env } = this.props;
    const { phase, failure, success } = this.state;
    const title = block.title ?? env.t("document.title");
    return html`<section class="pb-card pb-document" aria-labelledby=${`${this.prefix}--Heading`} aria-busy=${phase === "reading" ? "true" : undefined}>
      <${env.heading(1)} class="pb-card-title" id=${`${this.prefix}--Heading`}>${title}<//>
      ${phase === "start" ? this.startView() : phase === "reading" ? this.readingView() : this.reviewView()}
      <p class=${`pb-status${success === "" ? "" : " pb-status-success"}`} role="status" aria-live="polite">${success}</p>
      ${phase === "review" ? null : html`<p class="pb-form-error" role="alert">${failure === undefined ? "" : env.t(failure)}</p>`}
    </section>`;
  }
}
