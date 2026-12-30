/**
 * Form block: one field per column, validation in plain language, insert into
 * the app table, result announced in a live region, optional reset for shared
 * terminals.
 *
 * With `process` the entry is handed over to papaia Flow in the same step
 * (ADR-0104). The form keeps one key per entry until it knows the outcome:
 *
 * - no answer: the fields are locked and the same entry is sent again, so that
 *   it is never entered twice;
 * - saved, but refused for its content: the fields stay, the next "send" corrects
 *   the saved entry and hands it over;
 * - saved, but not handed over for another reason, or without an answer of Flow:
 *   the form is free for the next entry, and a button hands this one over.
 */
import { Component, createRef, type ComponentChild } from "preact";

import type { SubmitResult } from "@papaia-studio/sdk";

import type { Column, FormBlock, FormField } from "../types.js";
import { draftFromWords, withoutFullStop } from "./commands.js";
import { FileEntry, isUnanswered, outcomeText, processRequest, refusedOutcome } from "./entries.js";
import { html, tableByName, uid, type Env } from "./env.js";
import { errorKey, fileSize, isKilled } from "./format.js";
import type { MessageKey } from "./i18n.js";
import { MicMark } from "./marks.js";
import { columnInput, defaultDraft, rowFromDrafts, type Draft } from "./inputs.js";
import { problemText } from "./workflow.js";

interface Props {
  readonly block: FormBlock;
  readonly env: Env;
}

interface State {
  readonly drafts: Readonly<Record<string, Draft>>;
  readonly errors: Readonly<Record<string, string>>;
  readonly busy: boolean;
  /** Column that is being dictated. */
  readonly dictating: string | undefined;
  readonly result: { readonly kind: "success" | "error"; readonly text: string } | undefined;
  /** An entry sent without an answer: it is sent again as it is, or given up. */
  readonly unknown: Attempt | undefined;
  /** A saved entry that is not handed over yet and can be, from here. */
  readonly waiting: { readonly id: string; readonly check: boolean } | undefined;
}

type RowValues = Readonly<Record<string, string | number | boolean>>;

/** One entry on its way, with the key the platform recognises it by. */
interface Attempt {
  readonly key: string;
  readonly values: RowValues;
}

interface BoundField {
  readonly field: FormField;
  readonly column: Column;
  readonly label: string;
}

function codeOf(error: unknown): unknown {
  return typeof error === "object" && error !== null && "code" in error ? error.code : undefined;
}

const PARSE_ERRORS: Readonly<Record<string, MessageKey>> = {
  missing: "form.missing",
  number: "form.number",
  integer: "form.integer",
};

export class Form extends Component<Props, State> {
  private readonly prefix = uid("form");
  private readonly formRef = createRef<HTMLFormElement>();
  private drafts: Readonly<Record<string, Draft>>;
  private unregister: (() => void) | undefined;
  /** The saved entry whose content the process refused; the next "send" corrects it. */
  private correcting: string | undefined;

  constructor(props: Props) {
    super(props);
    this.drafts = this.initialDrafts();
    this.state = { drafts: this.drafts, errors: {}, busy: false, dictating: undefined, result: undefined, unknown: undefined, waiting: undefined };
  }

  override componentDidMount(): void {
    this.unregister = this.props.env.voice.register(this.props.block.id, { fill: (column, text) => this.fill(column, text) });
  }

  override componentWillUnmount(): void {
    this.unregister?.();
  }

  /** Nothing may change while an entry is on its way or nobody knows whether it arrived. */
  private locked(): boolean {
    return this.state.busy || this.state.unknown !== undefined;
  }

  private fields(): BoundField[] {
    const table = tableByName(this.props.env.screens, this.props.block.table);
    if (table === undefined) return [];
    return this.props.block.fields.flatMap((field) => {
      const column = table.columns.find((c) => c.name === field.column);
      return column === undefined ? [] : [{ field, column, label: field.label ?? column.label ?? column.name }];
    });
  }

  private initialDrafts(): Record<string, Draft> {
    return Object.fromEntries(this.fields().map(({ field, column }) => [column.name, defaultDraft(column, field.default, this.props.env.locale)]));
  }

  private fieldId(column: string): string {
    return `${this.prefix}-${column}`;
  }

  private set(column: string, value: Draft): void {
    // `this.drafts` is current at once; `this.state` only after the next render.
    this.drafts = { ...this.drafts, [column]: value };
    const drafts = this.drafts;
    this.setState((state) => {
      const errors = Object.fromEntries(Object.entries(state.errors).filter(([key]) => key !== column));
      return { drafts, errors };
    });
  }

  /** Words of a voice command go into the field; nothing is saved. A long text is continued, other fields are replaced. */
  private fill(name: string, text: string): boolean {
    const { env } = this.props;
    const column = this.fields().find((f) => f.column.name === name)?.column;
    if (column === undefined || this.locked() || env.isKilled) return false;
    const draft = draftFromWords(column, column.type === "longtext" ? this.continued(name, text) : text, env.locale);
    if (draft === undefined) return false;
    this.set(name, draft);
    return true;
  }

  private continued(name: string, text: string): string {
    const before = this.drafts[name];
    return typeof before === "string" && before.trim() !== "" ? `${before.trimEnd()} ${text.trim()}` : text;
  }

  private async dictate({ column, label }: BoundField): Promise<void> {
    const { env } = this.props;
    if (this.state.dictating !== undefined || this.locked() || env.isKilled) return;
    this.setState({ dictating: column.name, result: undefined });
    const heard = await env.voice.listen();
    this.setState({ dictating: undefined });
    const field = (): HTMLElement | null | undefined => this.formRef.current?.querySelector<HTMLElement>(`#${this.fieldId(column.name)}`);
    if (heard.status === "nothing") return;
    if (heard.status === "failed") {
      // The button is gone where speech turned out not to be set up; the field is the next best place.
      if (!this.props.env.voice.canListen) field()?.focus();
      this.setState({ result: { kind: "error", text: env.t(heard.error) } });
      return;
    }
    const draft = draftFromWords(column, this.continued(column.name, column.type === "longtext" ? heard.text : withoutFullStop(heard.text)), env.locale);
    if (draft === undefined) {
      this.setState({ result: { kind: "error", text: env.t("form.dictate_too_long", { field: label }) } });
      return;
    }
    this.set(column.name, draft);
    env.announce(env.t("form.dictated", { field: label }));
    field()?.focus();
  }

  private dictateButton(bound: BoundField): ComponentChild {
    const { env } = this.props;
    if (env.screens.voice?.dictation !== true || !env.voice.canListen || (bound.column.type !== "text" && bound.column.type !== "longtext")) return null;
    const { dictating } = this.state;
    return html`<button type="button" class="pb-button pb-dictate" aria-label=${env.t("form.dictate_field", { field: bound.label })} disabled=${env.isKilled} aria-disabled=${this.locked() || dictating !== undefined ? "true" : undefined}
      onClick=${() => void this.dictate(bound)}><${MicMark} />${env.t("form.dictate")}</button>`;
  }

  private async capture(column: string): Promise<void> {
    const { env } = this.props;
    try {
      const photo = await env.hub.client.media.capturePhoto();
      this.set(column, photo.attachmentId);
      env.announce(env.t("form.photo_added"));
    } catch (error) {
      const code = typeof error === "object" && error !== null && "code" in error ? (error).code : undefined;
      if (code === "media_cancelled" || code === "cancelled") return;
      if (isKilled(error)) env.killed();
      this.setState({ result: { kind: "error", text: env.t(errorKey(error, "error.generic")) } });
    }
  }

  private submit = async (event: Event): Promise<void> => {
    event.preventDefault();
    const { env } = this.props;
    if (this.locked() || env.isKilled) return;
    const fields = this.fields();
    const columns = fields.map((f) => f.column);
    const { row, errors } = rowFromDrafts(columns, this.drafts, env.locale);
    const messages = Object.fromEntries(
      Object.entries(errors).map(([name, kind]) => [name, env.t(PARSE_ERRORS[kind] ?? "form.missing", { field: fields.find((f) => f.column.name === name)?.label ?? name })]),
    );
    if (Object.keys(messages).length > 0) {
      this.refuse(messages, env.t("form.errors"));
      return;
    }
    if (this.correcting !== undefined) {
      await this.correct(this.correcting, row);
      return;
    }
    // Empty optional fields are left out instead of written as null.
    const values = Object.fromEntries(Object.entries(row).filter(([, v]) => v !== null)) as Record<string, string | number | boolean>;
    await this.send({ key: crypto.randomUUID(), values });
  };

  /** Marks the fields, says what is wrong and goes to the first one. */
  private refuse(errors: Readonly<Record<string, string>>, text: string): void {
    // Once the fields can be used again.
    this.setState({ busy: false, errors, result: { kind: "error", text } }, () => {
      const first = this.fields().find((f) => f.column.name in errors);
      if (first !== undefined) this.formRef.current?.querySelector<HTMLElement>(`#${this.fieldId(first.column.name)}`)?.focus();
    });
  }

  private async send(attempt: Attempt): Promise<void> {
    const { env, block } = this.props;
    const process = block.process;
    this.setState({ busy: true, result: undefined, waiting: undefined });
    try {
      const result =
        process === undefined
          ? await env.hub.client.store.insert(block.table, attempt.values)
          : await env.hub.client.store.insert(block.table, attempt.values, { process: { ...processRequest(process, block.table, env), key: attempt.key } });
      this.setState({ unknown: undefined });
      if (result.queued === true || process === undefined) {
        this.saved(result.queued === true ? env.t("form.queued") : this.ownText() ?? env.t("form.success"));
      } else {
        // A platform that knows no hand-over saved the entry and said nothing about it.
        this.handled(result.ids[0], result.process ?? { status: "open", code: "unsupported", messageKey: "gateway.flow_not_connected" });
      }
      env.hub.changed(block.table);
    } catch (error) {
      if (isKilled(error)) env.killed();
      if (process !== undefined && isUnanswered(error)) {
        this.setState({ busy: false, unknown: attempt, result: { kind: "error", text: env.t("form.unknown") } });
        return;
      }
      const declined = process !== undefined && codeOf(error) === "confirmation_required";
      this.setState({ busy: false, unknown: undefined, result: { kind: "error", text: env.t(declined ? "form.declined" : errorKey(error, "error.save")) } });
    }
  }

  /** Writes the corrected values into the saved entry, then hands it over. */
  private async correct(id: string, row: Readonly<Record<string, string | number | boolean | null>>): Promise<void> {
    const { env, block } = this.props;
    this.setState({ busy: true, result: undefined });
    try {
      await env.hub.client.store.update(block.table, { id }, row);
    } catch (error) {
      if (isKilled(error)) env.killed();
      this.setState({ busy: false, result: { kind: "error", text: env.t(errorKey(error, "error.save")) } });
      return;
    }
    env.hub.changed(block.table);
    await this.handOver(id);
  }

  private async handOver(id: string): Promise<void> {
    const { env, block } = this.props;
    if (block.process === undefined || env.isKilled) return;
    this.setState({ busy: true, result: undefined });
    let result: SubmitResult;
    try {
      result = await env.hub.client.flow.submit(block.table, id, processRequest(block.process, block.table, env));
    } catch (error) {
      if (isKilled(error)) env.killed();
      result = refusedOutcome(error);
      const fields = typeof error === "object" && error !== null && "fields" in error ? error.fields : undefined;
      if (result.status === "open" && Array.isArray(fields)) result = { ...result, fields: fields as NonNullable<Extract<SubmitResult, { status: "open" }>["fields"]> };
    }
    this.handled(id, result);
  }

  /** Says what became of the hand-over of a saved entry. */
  private handled(id: string | undefined, result: SubmitResult): void {
    const { env, block } = this.props;
    env.hub.requested(block.process?.target ?? "");
    if (result.status === "started") {
      const list = env.screens.screens.flatMap((s) => s.blocks).find((b) => b.type === "requests" && b.target === block.process?.target);
      const title = list?.type === "requests" ? (list.title ?? tableByName(env.screens, list.table)?.label ?? env.t("requests.title")) : undefined;
      this.saved(this.ownText() ?? (title === undefined ? env.t("form.handed_over", { run: result.runId }) : env.t("form.handed_over_list", { title })));
      return;
    }
    const problems = result.status === "open" ? (result.fields ?? []) : [];
    if (id !== undefined && problems.length > 0) {
      const errors: Record<string, string> = {};
      const shown = this.fields();
      for (const problem of problems) {
        const column = block.process?.fields.find((f) => f.name === problem.field)?.column;
        const field = shown.find((f) => f.column.name === column);
        if (field !== undefined) errors[field.column.name] ??= problemText(problem, field.label, env.t, env.locale);
      }
      if (Object.keys(errors).length > 0) {
        this.correcting = id;
        this.refuse(errors, env.t("form.correct"));
        return;
      }
      // The process asks for something this form does not have.
      this.reset();
      this.setState({ busy: false, waiting: { id, check: false }, result: { kind: "error", text: env.t("entry.not_handed_over", { reason: env.t("workflow.unlisted") }) } });
      return;
    }
    this.reset();
    const again = id !== undefined && (result.status === "open" || result.repeatable);
    this.setState({ busy: false, waiting: again ? { id, check: result.status === "unclear" } : undefined, result: { kind: "error", text: outcomeText(result, env.t) } });
  }

  private ownText(): string | undefined {
    const text = this.props.block.successMessage;
    return text === undefined || text === "" ? undefined : text;
  }

  private reset(): void {
    this.correcting = undefined;
    this.drafts = this.initialDrafts();
    this.setState({ errors: {}, drafts: this.drafts, unknown: undefined });
  }

  private saved(text: string): void {
    this.correcting = undefined;
    const clear = this.props.block.clearAfterSubmit ?? true;
    if (clear) this.drafts = this.initialDrafts();
    this.setState({ busy: false, errors: {}, waiting: undefined, result: { kind: "success", text }, drafts: this.drafts });
    if (clear) {
      const first = this.fields()[0];
      if (first !== undefined) this.formRef.current?.querySelector<HTMLElement>(`#${this.fieldId(first.column.name)}`)?.focus();
    }
  }

  /** What can be done about an entry that did not go all the way. */
  private followUp(): ComponentChild {
    const { env } = this.props;
    const { unknown, waiting, busy } = this.state;
    if (unknown !== undefined) {
      return html`<div class="pb-form-actions">
        <button type="button" class="pb-button pb-button-primary pb-button-large" disabled=${busy || env.isKilled} onClick=${() => void this.send(unknown)}>${env.t("entry.check")}</button>
        <button type="button" class="pb-button pb-button-quiet" disabled=${busy} onClick=${() => {
          this.reset();
          this.setState({ result: undefined });
        }}>${env.t("form.discard")}</button>
      </div>`;
    }
    if (waiting === undefined) return null;
    return html`<div class="pb-form-actions">
      <button type="button" class="pb-button" disabled=${busy || env.isKilled} onClick=${() => void this.handOver(waiting.id)}>${env.t(waiting.check ? "entry.check" : "entry.submit")}</button>
    </div>`;
  }

  /** Name and size of the files picked in this form, by column (the draft keeps only the id). */
  private picked = new Map<string, { readonly id: string; readonly name: string; readonly bytes: number }>();

  private async pick(column: string): Promise<void> {
    const { env } = this.props;
    try {
      const file = await env.hub.client.files.pick();
      this.picked.set(column, { id: file.attachmentId, name: file.name, bytes: file.bytes });
      this.set(column, file.attachmentId);
      env.announce(env.t("form.file_added", { name: file.name, size: fileSize(file.bytes, env.locale) }));
    } catch (error) {
      const code = typeof error === "object" && error !== null && "code" in error ? (error).code : undefined;
      if (code === "media_cancelled" || code === "cancelled") return;
      if (isKilled(error)) env.killed();
      this.setState({ result: { kind: "error", text: env.t(errorKey(error, "error.generic")) } });
    }
  }

  private fileField(bound: BoundField, errorId: string | undefined, helpId: string | undefined): ComponentChild {
    const { env } = this.props;
    const name = bound.column.name;
    const value = this.state.drafts[name];
    const has = typeof value === "string" && value !== "";
    const known = this.picked.get(name);
    const shown = has && known?.id === value ? known : undefined;
    const statusId = `${this.fieldId(name)}-file`;
    const describedBy = [statusId, helpId, errorId].filter((x) => x !== undefined).join(" ");
    return html`<div class="pb-photo">
      <button type="button" class="pb-button" id=${this.fieldId(name)} aria-describedby=${describedBy} aria-invalid=${errorId === undefined ? undefined : "true"} disabled=${this.locked() || env.isKilled} onClick=${() => void this.pick(name)}>
        ${env.t(has ? "form.file_repick" : "form.file_pick")}
      </button>
      <span class="pb-photo-status" id=${statusId}>${has ? (shown === undefined ? "" : `${shown.name}, ${fileSize(shown.bytes, env.locale)}`) : env.t("form.file_none")}</span>
      ${has && shown === undefined && typeof value === "string" ? html`<${FileEntry} key=${value} id=${value} label=${bound.label} env=${env} />` : null}
      ${has
        ? html`<button type="button" class="pb-button pb-button-quiet" disabled=${this.locked()} onClick=${() => {
            this.set(name, "");
          }}>${env.t("form.file_remove")}</button>`
        : null}
    </div>`;
  }

  private photoField(bound: BoundField, errorId: string | undefined, helpId: string | undefined): ComponentChild {
    const { env } = this.props;
    const name = bound.column.name;
    const value = this.state.drafts[name];
    const has = typeof value === "string" && value !== "";
    const statusId = `${this.fieldId(name)}-photo`;
    const describedBy = [statusId, helpId, errorId].filter((x) => x !== undefined).join(" ");
    return html`<div class="pb-photo">
      <button type="button" class="pb-button" id=${this.fieldId(name)} aria-describedby=${describedBy} aria-invalid=${errorId === undefined ? undefined : "true"} disabled=${this.locked() || env.isKilled} onClick=${() => void this.capture(name)}>
        ${env.t(has ? "form.photo_retake" : "form.photo_take")}
      </button>
      <span class="pb-photo-status" id=${statusId}>${env.t(has ? "form.photo_added" : "form.photo_none")}</span>
      ${has
        ? html`<button type="button" class="pb-button pb-button-quiet" disabled=${this.locked()} onClick=${() => {
            this.set(name, "");
          }}>${env.t("form.photo_remove")}</button>`
        : null}
    </div>`;
  }

  private field(bound: BoundField): ComponentChild {
    const { env } = this.props;
    const { column, field, label } = bound;
    const id = this.fieldId(column.name);
    const error = this.state.errors[column.name];
    const errorId = error === undefined ? undefined : `${id}-error`;
    const helpId = field.help === undefined || field.help === "" ? undefined : `${id}-help`;
    const describedBy = [helpId, errorId].filter((x) => x !== undefined).join(" ") || undefined;
    const required = column.required === true ? html` <span class="pb-required">(${env.t("form.required")})</span>` : null;
    const errorText = error === undefined ? null : html`<p class="pb-field-error" id=${errorId}>${error}</p>`;
    const help = helpId === undefined ? null : html`<p class="pb-help" id=${helpId}>${field.help}</p>`;

    if (column.type === "photo") {
      return html`<div class="pb-field">
        <span class="pb-label" id=${`${id}-label`}>${label}${required}</span>
        ${this.photoField(bound, errorId, helpId)} ${help} ${errorText}
      </div>`;
    }
    if (column.type === "file") {
      return html`<div class="pb-field">
        <span class="pb-label" id=${`${id}-label`}>${label}${required}</span>
        ${this.fileField(bound, errorId, helpId)} ${help} ${errorText}
      </div>`;
    }
    if (column.type === "boolean") {
      return html`<div class="pb-field pb-field-check">
        <div class="pb-check-row">
          ${columnInput({ id, column, value: this.state.drafts[column.name] ?? false, invalid: error !== undefined, describedBy, t: env.t, disabled: this.locked(), onChange: (v) => {
            this.set(column.name, v);
          } })}
          <label for=${id}>${label}${required}</label>
        </div>
        ${help} ${errorText}
      </div>`;
    }
    if (column.type === "choice" && (column.options ?? []).length <= 4) {
      const value = this.state.drafts[column.name] ?? "";
      return html`<fieldset class="pb-field pb-choices" aria-describedby=${describedBy}>
        <legend class="pb-label">${label}${required}</legend>
        <div class="pb-choice-list">
          ${(column.options ?? []).map(
            (option, i) => html`<label class="pb-choice">
              <input type="radio" id=${i === 0 ? id : `${id}-${String(i)}`} name=${id} value=${option} checked=${value === option} disabled=${this.locked()}
                aria-invalid=${error === undefined ? undefined : "true"} onChange=${() => {
                  this.set(column.name, option);
                }} />
              <span>${option}</span>
            </label>`,
          )}
        </div>
        ${help} ${errorText}
      </fieldset>`;
    }
    return html`<div class="pb-field">
      <label class="pb-label" for=${id}>${label}${required}</label>
      ${columnInput({ id, column, value: this.state.drafts[column.name] ?? "", invalid: error !== undefined, describedBy, t: env.t, disabled: this.locked(), onChange: (v) => {
        this.set(column.name, v);
      } })}
      ${this.dictateButton(bound)} ${help} ${errorText}
    </div>`;
  }

  override render(): ComponentChild {
    const { block, env } = this.props;
    const table = tableByName(env.screens, block.table);
    const title = block.title ?? table?.label ?? block.table;
    // No column name has a capital letter or two dashes, so no field can get this id.
    const titleId = `${this.prefix}--Heading`;
    const result = this.state.result;
    return html`<section class="pb-card pb-form-block" aria-labelledby=${titleId}>
      <${env.heading(1)} class="pb-card-title" id=${titleId}>${title}<//>
      <form class="pb-form" ref=${this.formRef} novalidate aria-labelledby=${titleId} onSubmit=${this.submit}>
        ${this.fields().map((bound) => this.field(bound))}
        ${this.state.unknown !== undefined
          ? null
          : html`<div class="pb-form-actions">
              <button type="submit" class="pb-button pb-button-primary pb-button-large" disabled=${this.state.busy || env.isKilled}>
                ${block.submitLabel !== undefined && block.submitLabel !== "" ? block.submitLabel : env.t("form.submit")}
              </button>
            </div>`}
        <p class=${`pb-status${result?.kind === "success" ? " pb-status-success" : ""}`} role="status" aria-live="polite">${result?.kind === "success" ? result.text : ""}</p>
        <p class="pb-form-error" role="alert">${result?.kind === "error" ? result.text : ""}</p>
        ${this.followUp()}
      </form>
    </section>`;
  }
}
