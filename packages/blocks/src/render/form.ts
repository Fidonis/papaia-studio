/**
 * Form block: one field per column, validation in plain language, insert into
 * the app table, result announced in a live region, optional reset for shared
 * terminals.
 */
import { Component, createRef, type ComponentChild } from "preact";

import type { Column, FormBlock, FormField } from "../types.js";
import { draftFromWords, withoutFullStop } from "./commands.js";
import { html, tableByName, uid, type Env } from "./env.js";
import { errorKey, isKilled } from "./format.js";
import type { MessageKey } from "./i18n.js";
import { MicMark } from "./marks.js";
import { columnInput, defaultDraft, rowFromDrafts, type Draft } from "./inputs.js";

interface Props {
  readonly block: FormBlock;
  readonly env: Env;
}

interface State {
  readonly drafts: Readonly<Record<string, Draft>>;
  readonly errors: Readonly<Record<string, MessageKey>>;
  readonly busy: boolean;
  /** Column that is being dictated. */
  readonly dictating: string | undefined;
  readonly result: { readonly kind: "success" | "error"; readonly text: string } | undefined;
}

interface BoundField {
  readonly field: FormField;
  readonly column: Column;
  readonly label: string;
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

  constructor(props: Props) {
    super(props);
    this.drafts = this.initialDrafts();
    this.state = { drafts: this.drafts, errors: {}, busy: false, dictating: undefined, result: undefined };
  }

  override componentDidMount(): void {
    this.unregister = this.props.env.voice.register(this.props.block.id, { fill: (column, text) => this.fill(column, text) });
  }

  override componentWillUnmount(): void {
    this.unregister?.();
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
    if (column === undefined || this.state.busy || env.isKilled) return false;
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
    if (this.state.dictating !== undefined || this.state.busy || env.isKilled) return;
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
    return html`<button type="button" class="pb-button pb-dictate" aria-label=${env.t("form.dictate_field", { field: bound.label })} disabled=${env.isKilled} aria-disabled=${this.state.busy || dictating !== undefined ? "true" : undefined}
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
    const { env, block } = this.props;
    if (this.state.busy || env.isKilled) return;
    const fields = this.fields();
    const columns = fields.map((f) => f.column);
    const { row, errors } = rowFromDrafts(columns, this.drafts, env.locale);
    const messages: Record<string, MessageKey> = Object.fromEntries(Object.entries(errors).map(([name, kind]) => [name, PARSE_ERRORS[kind] ?? "form.missing"]));
    if (Object.keys(messages).length > 0) {
      this.setState({ errors: messages, result: { kind: "error", text: env.t("form.errors") } });
      const first = fields.find((f) => f.column.name in messages);
      if (first !== undefined) {
        this.formRef.current?.querySelector<HTMLElement>(`#${this.fieldId(first.column.name)}`)?.focus();
      }
      return;
    }
    // Empty optional fields are left out instead of written as null.
    const values = Object.fromEntries(Object.entries(row).filter(([, v]) => v !== null)) as Record<string, string | number | boolean>;
    this.setState({ busy: true, result: undefined });
    try {
      const result = await env.hub.client.store.insert(block.table, values);
      const text = result.queued === true ? env.t("form.queued") : block.successMessage !== undefined && block.successMessage !== "" ? block.successMessage : env.t("form.success");
      const clear = block.clearAfterSubmit ?? true;
      if (clear) this.drafts = this.initialDrafts();
      this.setState({ busy: false, errors: {}, result: { kind: "success", text }, drafts: this.drafts });
      if (clear) {
        const first = fields[0];
        if (first !== undefined) this.formRef.current?.querySelector<HTMLElement>(`#${this.fieldId(first.column.name)}`)?.focus();
      }
      env.hub.changed(block.table);
    } catch (error) {
      if (isKilled(error)) env.killed();
      this.setState({ busy: false, result: { kind: "error", text: env.t(errorKey(error, "error.save")) } });
    }
  };

  private photoField(bound: BoundField, errorId: string | undefined, helpId: string | undefined): ComponentChild {
    const { env } = this.props;
    const name = bound.column.name;
    const value = this.state.drafts[name];
    const has = typeof value === "string" && value !== "";
    const statusId = `${this.fieldId(name)}-photo`;
    const describedBy = [statusId, helpId, errorId].filter((x) => x !== undefined).join(" ");
    return html`<div class="pb-photo">
      <button type="button" class="pb-button" id=${this.fieldId(name)} aria-describedby=${describedBy} aria-invalid=${errorId === undefined ? undefined : "true"} disabled=${this.state.busy || env.isKilled} onClick=${() => void this.capture(name)}>
        ${env.t(has ? "form.photo_retake" : "form.photo_take")}
      </button>
      <span class="pb-photo-status" id=${statusId}>${env.t(has ? "form.photo_added" : "form.photo_none")}</span>
      ${has
        ? html`<button type="button" class="pb-button pb-button-quiet" onClick=${() => {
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
    const errorText = error === undefined ? null : html`<p class="pb-field-error" id=${errorId}>${env.t(error, { field: label })}</p>`;
    const help = helpId === undefined ? null : html`<p class="pb-help" id=${helpId}>${field.help}</p>`;

    if (column.type === "photo") {
      return html`<div class="pb-field">
        <span class="pb-label" id=${`${id}-label`}>${label}${required}</span>
        ${this.photoField(bound, errorId, helpId)} ${help} ${errorText}
      </div>`;
    }
    if (column.type === "boolean") {
      return html`<div class="pb-field pb-field-check">
        <div class="pb-check-row">
          ${columnInput({ id, column, value: this.state.drafts[column.name] ?? false, invalid: error !== undefined, describedBy, t: env.t, disabled: this.state.busy, onChange: (v) => {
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
              <input type="radio" id=${i === 0 ? id : `${id}-${String(i)}`} name=${id} value=${option} checked=${value === option} disabled=${this.state.busy}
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
      ${columnInput({ id, column, value: this.state.drafts[column.name] ?? "", invalid: error !== undefined, describedBy, t: env.t, disabled: this.state.busy, onChange: (v) => {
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
        <div class="pb-form-actions">
          <button type="submit" class="pb-button pb-button-primary pb-button-large" disabled=${this.state.busy || env.isKilled}>
            ${block.submitLabel !== undefined && block.submitLabel !== "" ? block.submitLabel : env.t("form.submit")}
          </button>
        </div>
        <p class=${`pb-status${result?.kind === "success" ? " pb-status-success" : ""}`} role="status" aria-live="polite">${result?.kind === "success" ? result.text : ""}</p>
        <p class="pb-form-error" role="alert">${result?.kind === "error" ? result.text : ""}</p>
      </form>
    </section>`;
  }
}
