/**
 * Workflow block (ADR-0071, ADR-0095): starts a papaia Flow run through a flow
 * egress target and follows its state. The administrator's target fixes the
 * workflow; the run starts as the signed-in person, and the gateway checks the
 * app's data label against the target first. Only the run number, its state
 * and errors per field come back.
 */
import type { FlowRunState, WaitingStep } from "@papaia-studio/sdk";
import { Component, createRef, type ComponentChild } from "preact";

import type { WorkflowBlock, WorkflowField } from "../types.js";
import { html, uid, type Env } from "./env.js";
import { errorKey, formatNumber, isKilled, parseNumber } from "./format.js";
import type { Locale, MessageKey, Translate } from "./i18n.js";
import { isFinal, runStatus, RunState, type RunStatus, waitingText } from "./requests.js";

type Value = string | number | boolean;
/** Text of a control; a checkbox holds "true" or nothing. */
type Values = Readonly<Record<string, string>>;

/** The input object for Flow, or every problem as a message key by field name. */
export function workflowInput(fields: readonly WorkflowField[], values: Values, locale: Locale): { input: Record<string, Value> } | { errors: Record<string, MessageKey> } {
  const input: Record<string, Value> = {};
  const errors: Record<string, MessageKey> = {};
  for (const field of fields) {
    const raw = (values[field.name] ?? "").trim();
    if (field.type === "boolean") {
      // "No" is an answer: a box that is not ticked is sent as such.
      input[field.name] = raw === "true";
    } else if (raw === "") {
      if (field.required === true) errors[field.name] = "form.missing";
    } else if (field.type === "number") {
      const number = parseNumber(raw, locale);
      if (number === undefined) errors[field.name] = "workflow.number";
      else input[field.name] = number;
    } else {
      input[field.name] = raw.slice(0, 4000);
    }
  }
  return Object.keys(errors).length > 0 ? { errors } : { input };
}

/** One rule of the process that an entry breaks, as the gateway passes it on. */
interface FieldProblem {
  readonly field: string;
  readonly rule: string;
  readonly min?: number;
  readonly max?: number;
}

const RULES: Readonly<Record<string, MessageKey>> = { required: "workflow.required", type: "workflow.type", date: "workflow.date", choice: "workflow.choice" };

/** The broken rule in words, with its bounds when the process names them. */
export function problemText(problem: FieldProblem, label: string, t: Translate, locale: Locale): string {
  const { rule, min, max } = problem;
  const bounds = { field: label, min: min === undefined ? "" : formatNumber(min, locale), max: max === undefined ? "" : formatNumber(max, locale) };
  if ((rule === "range" || rule === "length") && (min !== undefined || max !== undefined)) {
    return t(min === undefined ? `workflow.${rule}_max` : max === undefined ? `workflow.${rule}_min` : `workflow.${rule}`, bounds);
  }
  return t(RULES[rule] ?? "workflow.check", { field: label });
}

function problemsOf(error: unknown): readonly FieldProblem[] {
  const fields = typeof error === "object" && error !== null && "fields" in error ? error.fields : undefined;
  return Array.isArray(fields) ? (fields as unknown[]).filter((f): f is FieldProblem => typeof f === "object" && f !== null && typeof (f as { field?: unknown }).field === "string" && typeof (f as { rule?: unknown }).rule === "string") : [];
}

/** The state is asked every 5 seconds in the first minute, then every 15, for 10 minutes at most. */
export const POLL_FAST_MS = 5_000;
export const POLL_SLOW_MS = 15_000;
const FAST_FOR_MS = 60_000;
export const POLL_FOR_MS = 600_000;

interface Run {
  readonly id: string;
  readonly status: RunStatus;
  readonly decision?: string | undefined;
  /** The step a waiting run waits at, when papaia Flow names it (ADR-0123). */
  readonly step?: WaitingStep | undefined;
  /** Nobody asks any more, and the run had not ended. */
  readonly paused: boolean;
}

interface WorkflowState {
  readonly values: Values;
  readonly errors: Readonly<Record<string, string>>;
  readonly busy: boolean;
  readonly message: string;
  readonly error: string;
  readonly run: Run | undefined;
}

export class Workflow extends Component<{ readonly block: WorkflowBlock; readonly env: Env }, WorkflowState> {
  override state: WorkflowState = { values: {}, errors: {}, busy: false, message: "", error: "", run: undefined };
  private readonly ids = { title: uid("wf"), prefix: uid("wf-field") };
  private readonly formRef = createRef<HTMLFormElement>();
  private timer: ReturnType<typeof setTimeout> | undefined;
  private since = 0;
  /** A question fell due while the page was hidden. */
  private due = false;
  private asking = false;
  private mounted = false;

  override componentDidMount(): void {
    this.mounted = true;
    document.addEventListener("visibilitychange", this.onVisible);
  }

  override componentWillUnmount(): void {
    this.mounted = false;
    document.removeEventListener("visibilitychange", this.onVisible);
    this.stop();
  }

  private stop(): void {
    if (this.timer !== undefined) clearTimeout(this.timer);
    this.timer = undefined;
    this.due = false;
  }

  private onVisible = (): void => {
    if (!document.hidden && this.due) void this.ask();
  };

  /** Follows the run just started. */
  private follow(id: string, target: string): void {
    this.stop();
    this.since = Date.now();
    this.setState({ run: { id, status: "running", paused: false } });
    this.wait(id, target);
  }

  private wait(id: string, target: string): void {
    if (Date.now() - this.since >= POLL_FOR_MS) {
      this.setState((state) => (state.run?.id === id ? { run: { ...state.run, paused: true } } : {}));
      return;
    }
    this.timer = setTimeout(
      () => {
        this.timer = undefined;
        // Nobody looks at a hidden page: the state is asked when it is shown again.
        if (document.hidden) this.due = true;
        else void this.ask(target);
      },
      Date.now() - this.since < FAST_FOR_MS ? POLL_FAST_MS : POLL_SLOW_MS,
    );
  }

  private async ask(target = this.props.block.target): Promise<void> {
    const { env } = this.props;
    const run = this.state.run;
    if (run === undefined) return;
    this.due = false;
    if (this.asking) {
      this.wait(run.id, target);
      return;
    }
    this.asking = true;
    let answer: Pick<FlowRunState, "status" | "decision" | "waitingStep"> | undefined;
    try {
      answer = await env.hub.client.flow.run(target, run.id);
    } catch (error) {
      if (isKilled(error)) env.killed();
    }
    this.asking = false;
    if (!this.mounted || this.state.run?.id !== run.id || this.props.env.isKilled) return;
    const status = answer === undefined ? "unknown" : runStatus(answer.status);
    this.setState({ run: { id: run.id, status, decision: answer?.decision, step: answer?.waitingStep, paused: false } });
    if (status !== run.status) env.hub.requested(target);
    if (!isFinal(status)) this.wait(run.id, target);
  }

  private label(name: string): string | undefined {
    const field = (this.props.block.fields ?? []).find((f) => f.name === name);
    return field === undefined ? undefined : (field.label ?? field.name);
  }

  private fieldId(name: string): string {
    return `${this.ids.prefix}-${String((this.props.block.fields ?? []).findIndex((f) => f.name === name))}`;
  }

  /** Marks the fields, says what is wrong and goes to the first one. */
  private refuse(errors: Readonly<Record<string, string>>, error: string): void {
    this.setState({ busy: false, errors, error, message: "" }, () => {
      const first = (this.props.block.fields ?? []).find((f) => Object.hasOwn(errors, f.name));
      if (first !== undefined) this.formRef.current?.querySelector<HTMLElement>(`#${this.fieldId(first.name)}`)?.focus();
    });
  }

  /** "My requests" of the same target anywhere in the app. */
  private requestsTitle(): string | undefined {
    const { block, env } = this.props;
    const found = env.screens.screens.flatMap((s) => s.blocks).find((b) => b.type === "requests" && b.target === block.target);
    return found?.type === "requests" ? (found.title ?? env.t("requests.title")) : undefined;
  }

  private submit = (event: Event): void => {
    event.preventDefault();
    const { block, env } = this.props;
    if (env.editor || env.isKilled || this.state.busy) return;
    const checked = workflowInput(block.fields ?? [], this.state.values, env.locale);
    if ("errors" in checked) {
      const errors = Object.fromEntries(Object.entries(checked.errors).map(([name, key]) => [name, env.t(key, { field: this.label(name) ?? name })]));
      this.refuse(errors, env.t("form.errors"));
      return;
    }
    this.setState({ busy: true, errors: {}, error: "", message: "" });
    env.hub.client.flow.start(block.target, checked.input).then(
      (result) => {
        const requests = this.requestsTitle();
        const started = result.runId === undefined ? env.t("workflow.started_plain") : env.t("workflow.started", { run: result.runId });
        const text = block.successMessage ?? (requests === undefined ? started : env.t("workflow.sent", { title: requests }));
        this.setState({ busy: false, message: text, values: {}, run: undefined });
        if (result.runId !== undefined) this.follow(result.runId, block.target);
        env.hub.requested(block.target);
      },
      (error: unknown) => {
        if (isKilled(error)) env.killed();
        const errors: Record<string, string> = {};
        const problems = problemsOf(error);
        for (const problem of problems) {
          const label = this.label(problem.field);
          if (label !== undefined) errors[problem.field] ??= problemText(problem, label, env.t, env.locale);
        }
        // A rule about a field this form does not have: the process has moved on.
        const unlisted = problems.some((p) => this.label(p.field) === undefined);
        this.refuse(errors, env.t(unlisted ? "workflow.unlisted" : errorKey(error, "error.generic")));
      },
    );
  };

  private control(field: WorkflowField, id: string, describedBy: string | undefined): ComponentChild {
    const { env } = this.props;
    const value = this.state.values[field.name] ?? "";
    const set = (next: string): void => {
      this.setState((state) => ({ values: { ...state.values, [field.name]: next }, errors: Object.fromEntries(Object.entries(state.errors).filter(([name]) => name !== field.name)) }));
    };
    const onInput = (e: Event): void => {
      set((e.currentTarget as HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement).value);
    };
    const common = { id, "aria-invalid": describedBy === undefined ? undefined : "true", "aria-describedby": describedBy };
    const required = field.required === true;
    switch (field.type) {
      case "longtext":
        return html`<textarea ...${common} class="pb-input" rows="3" maxlength="4000" required=${required} value=${value} onInput=${onInput}></textarea>`;
      case "boolean":
        return html`<input ...${common} class="pb-check" type="checkbox" checked=${value === "true"} onChange=${(e: Event) => {
          set((e.currentTarget as HTMLInputElement).checked ? "true" : "");
        }} />`;
      case "choice":
        return html`<select ...${common} class="pb-input" required=${required} value=${value} onChange=${onInput}>
          <option value="">${env.t("form.choose")}</option>
          ${(field.options ?? []).map((option) => html`<option key=${option} value=${option}>${option}</option>`)}
        </select>`;
      default:
        return html`<input ...${common} class="pb-input" type=${field.type === "date" ? "date" : "text"} inputmode=${field.type === "number" ? "decimal" : undefined} autocomplete="off" maxlength="4000" required=${required} value=${value} onInput=${onInput} />`;
    }
  }

  private field(field: WorkflowField): ComponentChild {
    const id = this.fieldId(field.name);
    const error = this.state.errors[field.name];
    const errorId = error === undefined ? undefined : `${id}-error`;
    const control = this.control(field, id, errorId);
    // A box can stay unticked: nothing about it is required.
    const required = field.required === true && field.type !== "boolean" ? html` <span class="pb-required">(${this.props.env.t("form.required")})</span>` : null;
    const label = html`<label for=${id}>${field.label ?? field.name}${required}</label>`;
    const message = error === undefined ? null : html`<p class="pb-field-error" id=${errorId}>${error}</p>`;
    return field.type === "boolean"
      ? html`<div class="pb-field pb-field-check" key=${field.name}><div class="pb-check-row">${control}${label}</div>${message}</div>`
      : html`<div class="pb-field" key=${field.name}>${label}${control}${message}</div>`;
  }

  private runView(): ComponentChild {
    const { env } = this.props;
    const { run, message } = this.state;
    if (run === undefined) return null;
    const number = env.t("workflow.other_run", { run: run.id });
    return html`<div class="pb-run">
      ${run.paused ? html`<p class="pb-help">${env.t("workflow.paused", { state: run.status === "waiting" ? waitingText(run.step, env) : env.t(`run.${run.status}`) })}</p>` : html`<p><${RunState} status=${run.status} decision=${run.decision} step=${run.step} env=${env} /></p>`}
      ${message === env.t("workflow.started", { run: run.id }) ? null : html`<p class="pb-help">${number}</p>`}
    </div>`;
  }

  override render(): ComponentChild {
    const { block, env } = this.props;
    return html`<section class="pb-card pb-workflow" aria-labelledby=${this.ids.title}>
      <${env.heading(1)} class="pb-card-title" id=${this.ids.title}>${block.title ?? env.t("workflow.title")}<//>
      <form class="pb-ask-form" ref=${this.formRef} aria-labelledby=${this.ids.title} onSubmit=${this.submit} noValidate>
        ${(block.fields ?? []).map((field) => this.field(field))}
        <button type="submit" class="pb-button pb-button-primary" disabled=${this.state.busy || env.isKilled}>${block.label ?? env.t("workflow.start")}</button>
      </form>
      ${this.state.error === "" ? null : html`<p class="pb-state pb-state-error" role="alert">${this.state.error}</p>`}
      <div aria-live="polite">
        ${this.state.message === "" ? null : html`<p class="pb-status-success">${this.state.message}</p>`}
        ${this.runView()}
      </div>
    </section>`;
  }
}
