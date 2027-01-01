/**
 * "My requests" (ADR-0095): what the signed-in person sent through a flow
 * target, newest first, with date and state. The gateway knows which runs are
 * the person's own; the state always comes from papaia Flow. Without Flow the
 * block says quietly that the state is not available.
 */
import type { FlowRunItem, WaitingStep } from "@papaia-studio/sdk";
import { Component, type ComponentChild } from "preact";

import type { RequestsBlock, StatusTone } from "../types.js";
import { formatAsOf } from "./data-facts.js";
import { html, uid, type Env } from "./env.js";
import { errorKey, isKilled } from "./format.js";
import { REFRESH_ALL, requestKey } from "./hub.js";
import type { MessageKey } from "./i18n.js";
import { ToneMark } from "./marks.js";
import { Empty, Loading } from "./source-block.js";

export type RunStatus = FlowRunItem["status"];

const TONES: Readonly<Record<RunStatus, StatusTone>> = { running: "neutral", waiting: "warn", approved: "good", rejected: "bad", completed: "neutral", ended: "neutral", unknown: "neutral" };

/** A state this version does not know is not guessed. */
export function runStatus(value: string): RunStatus {
  return Object.hasOwn(TONES, value) ? (value as RunStatus) : "unknown";
}

/** Nothing more happens after these. */
export function isFinal(status: RunStatus): boolean {
  return status === "approved" || status === "rejected" || status === "completed" || status === "ended";
}

/**
 * What a waiting run waits for (ADR-0123): the step papaia Flow names, else the
 * general words. The step's name is plain text of the workflow, never markup.
 */
export function waitingText(step: WaitingStep | undefined, env: Env): string {
  if (step === undefined) return env.t("run.waiting");
  return env.t(step.kind === "retry" ? "run.retrying" : "run.waiting_at", { step: step.title });
}

/** A state in words and shape; an outcome that is neither yes nor no is named. */
export function RunState({ status, decision, step, env }: { status: RunStatus; decision?: string | undefined; step?: WaitingStep | undefined; env: Env }): ComponentChild {
  const outcome = decision !== undefined && decision !== "" && (status === "completed" || status === "ended") ? env.t("run.decision", { decision }) : undefined;
  const words = status === "waiting" ? waitingText(step, env) : env.t(`run.${status}`);
  return html`<span class="pb-run-state"><${ToneMark} tone=${TONES[status]} />${words}${outcome === undefined ? null : ` · ${outcome}`}</span>`;
}

/**
 * What a run says to the person who started it (its notes, ADR-0113): plain
 * text, never markup, in the order Flow gives them.
 */
export function RunNotes({ notes }: { notes?: Readonly<Record<string, string>> | undefined }): ComponentChild {
  const texts = notes === undefined ? [] : Object.values(notes);
  if (texts.length === 0) return null;
  return html`<span class="pb-help pb-run-notes">${texts.map((text, index) => html`<span class="pb-run-note" key=${index}>${text}</span>`)}</span>`;
}

interface RequestsState {
  readonly status: "loading" | "ready" | "error";
  readonly items: readonly FlowRunItem[];
  readonly error: MessageKey | undefined;
  readonly busy: boolean;
}

export class Requests extends Component<{ readonly block: RequestsBlock; readonly env: Env }, RequestsState> {
  override state: RequestsState = { status: "loading", items: [], error: undefined, busy: false };
  private readonly titleId = uid("requests");
  private unsubscribe: (() => void) | undefined;
  private generation = 0;

  override componentDidMount(): void {
    this.unsubscribe = this.props.env.hub.subscribe((changed) => {
      if (changed === REFRESH_ALL || changed === requestKey(this.props.block.target)) this.load();
    });
    this.load();
  }

  override componentDidUpdate(previous: { readonly block: RequestsBlock }): void {
    if (previous.block.target !== this.props.block.target) this.load();
  }

  override componentWillUnmount(): void {
    this.unsubscribe?.();
    this.generation += 1;
    this.props.env.hub.forget(this.props.block.id);
  }

  private load(): void {
    void this.props.env.hub.reads(this.props.block.id, this.read());
  }

  /** Whether the list is there now; the line about the last refresh asks. */
  private async read(): Promise<boolean> {
    const { block, env } = this.props;
    const generation = ++this.generation;
    this.setState({ busy: true });
    try {
      const items = await env.hub.client.flow.runs(block.target);
      if (generation !== this.generation) return false;
      this.setState({ status: "ready", items, error: undefined, busy: false });
      return true;
    } catch (error) {
      if (generation !== this.generation) return false;
      if (isKilled(error)) env.killed();
      const key = errorKey(error, "run.unknown");
      // Only what the person can act on is named; everything else is "not right now".
      const known = key === "error.killed" || key === "error.scope" || key === "error.flow_sign_in" ? key : "run.unknown";
      this.setState({ status: "error", items: [], error: known, busy: false });
      return false;
    }
  }

  private body(): ComponentChild {
    const { env } = this.props;
    const { status, items, error } = this.state;
    if (status === "loading") return html`<${Loading} env=${env} />`;
    if (status === "error") return html`<${Empty} text=${env.t(error ?? "run.unknown")} />`;
    if (items.length === 0) return html`<${Empty} text=${env.t("requests.empty")} />`;
    return html`<ul class="pb-states pb-requests-list" aria-labelledby=${this.titleId}>
      ${items.map(
        (item) => html`<li class="pb-states-item" key=${item.runId}>
          <span class="pb-states-label">${env.t("requests.sent_on", { date: formatAsOf(item.startedAt, env) })} <span class="pb-help">${env.t("workflow.other_run", { run: item.runId })}</span></span>
          <${RunState} status=${runStatus(item.status)} decision=${item.decision} step=${item.waitingStep} env=${env} />
          <${RunNotes} notes=${item.notes} />
        </li>`,
      )}
    </ul>`;
  }

  override render(): ComponentChild {
    const { block, env } = this.props;
    const title = block.title ?? env.t("requests.title");
    return html`<section class="pb-card pb-requests" aria-labelledby=${this.titleId}>
      <div class="pb-card-head">
        <${env.heading(1)} class="pb-card-title" id=${this.titleId}>${title}<//>
        ${env.editor ? html`<span class="pb-badge">${env.t("requests.sample")}</span>` : null}
      </div>
      ${this.body()}
    </section>`;
  }
}
