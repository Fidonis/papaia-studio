/**
 * Workflow block (ADR-0071): starts a papaia Flow run through a flow egress
 * target. The administrator's target fixes the workflow; the run starts as the
 * signed-in person, and the gateway checks the app's data label against the
 * target first. Only the run number comes back.
 */
import { Component, type ComponentChild } from "preact";

import type { WorkflowBlock, WorkflowField } from "../types.js";
import { html, uid, type Env } from "./env.js";
import { errorKey, isKilled, parseNumber } from "./format.js";
import type { Locale, MessageKey } from "./i18n.js";

type Value = string | number;

/** The input object for Flow, or the first problem as a message key and field. */
export function workflowInput(
  fields: readonly WorkflowField[],
  values: Readonly<Record<string, string>>,
  locale: Locale,
): { input: Record<string, Value> } | { error: MessageKey; field: WorkflowField } {
  const input: Record<string, Value> = {};
  for (const field of fields) {
    const raw = (values[field.name] ?? "").trim();
    if (raw === "") {
      if (field.required === true) return { error: "form.missing", field };
      continue;
    }
    if (field.type === "number") {
      const number = parseNumber(raw, locale);
      if (number === undefined) return { error: "workflow.number", field };
      input[field.name] = number;
    } else {
      input[field.name] = raw.slice(0, 4000);
    }
  }
  return { input };
}

interface WorkflowState {
  readonly values: Readonly<Record<string, string>>;
  readonly busy: boolean;
  readonly message: string;
  readonly error: string;
}

export class Workflow extends Component<{ readonly block: WorkflowBlock; readonly env: Env }, WorkflowState> {
  override state: WorkflowState = { values: {}, busy: false, message: "", error: "" };
  private readonly ids = { title: uid("wf"), prefix: uid("wf-field") };

  private submit = (event: Event): void => {
    event.preventDefault();
    const { block, env } = this.props;
    if (env.editor || env.isKilled || this.state.busy) return;
    const checked = workflowInput(block.fields ?? [], this.state.values, env.locale);
    if ("error" in checked) {
      this.setState({ error: env.t(checked.error, { field: checked.field.label ?? checked.field.name }), message: "" });
      return;
    }
    this.setState({ busy: true, error: "", message: "" });
    env.hub.client.flow.start(block.target, checked.input).then(
      (result) => {
        const text = block.successMessage ?? (result.runId === undefined ? env.t("workflow.started_plain") : env.t("workflow.started", { run: result.runId }));
        this.setState({ busy: false, message: text, values: {} });
        env.announce(text);
      },
      (error: unknown) => {
        if (isKilled(error)) env.killed();
        this.setState({ busy: false, error: env.t(errorKey(error, "error.generic")) });
      },
    );
  };

  private input(field: WorkflowField, index: number): ComponentChild {
    const id = `${this.ids.prefix}-${String(index)}`;
    const value = this.state.values[field.name] ?? "";
    const onInput = (e: Event): void => {
      const target = e.currentTarget as HTMLInputElement | HTMLTextAreaElement;
      this.setState({ values: { ...this.state.values, [field.name]: target.value } });
    };
    const label = field.label ?? field.name;
    const required = field.required === true;
    const control =
      field.type === "longtext"
        ? html`<textarea id=${id} class="pb-input" rows="3" maxlength="4000" required=${required} value=${value} onInput=${onInput}></textarea>`
        : html`<input id=${id} class="pb-input" type=${field.type === "date" ? "date" : "text"} inputmode=${field.type === "number" ? "decimal" : undefined} autocomplete="off" maxlength="4000" required=${required} value=${value} onInput=${onInput} />`;
    return html`<div class="pb-field">
      <label for=${id}>${label}${required ? html` <span class="pb-required">(${this.props.env.t("form.required")})</span>` : null}</label>
      ${control}
    </div>`;
  }

  override render(): ComponentChild {
    const { block, env } = this.props;
    return html`<section class="pb-card pb-workflow" aria-labelledby=${this.ids.title}>
      <${env.heading(1)} class="pb-card-title" id=${this.ids.title}>${block.title ?? env.t("workflow.title")}<//>
      <form class="pb-ask-form" onSubmit=${this.submit} noValidate>
        ${(block.fields ?? []).map((field, index) => this.input(field, index))}
        <button type="submit" class="pb-button pb-button-primary" disabled=${this.state.busy || env.isKilled}>${block.label ?? env.t("workflow.start")}</button>
      </form>
      <div aria-live="polite">
        ${this.state.error === "" ? null : html`<p class="pb-state pb-state-error" role="alert">${this.state.error}</p>`}
        ${this.state.message === "" ? null : html`<p class="pb-status-success">${this.state.message}</p>`}
      </div>
    </section>`;
  }
}
