/**
 * "My requests" (ADR-0095): what the signed-in person sent through a flow
 * target, newest first, with date and state. The gateway knows which runs are
 * the person's own; the state always comes from papaia Flow. Without Flow the
 * block says quietly that the state is not available.
 */
import type { FlowRunItem } from "@papaia-studio/sdk";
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

/** A state in words and shape; an outcome that is neither yes nor no is named. */
export function RunState({ status, decision, env }: { status: RunStatus; decision?: string | undefined; env: Env }): ComponentChild {
  const outcome = decision !== undefined && decision !== "" && (status === "completed" || status === "ended") ? env.t("run.decision", { decision }) : undefined;
  return html`<span class="pb-run-state"><${ToneMark} tone=${TONES[status]} />${env.t(`run.${status}`)}${outcome === undefined ? null : ` · ${outcome}`}</span>`;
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
      if (changed === REFRESH_ALL || changed === requestKey(this.props.block.target)) void this.load(false);
    });
    void this.load(false);
  }

  override componentDidUpdate(previous: { readonly block: RequestsBlock }): void {
    if (previous.block.target !== this.props.block.target) void this.load(false);
  }

  override componentWillUnmount(): void {
    this.unsubscribe?.();
    this.generation += 1;
  }

  private async load(announce: boolean): Promise<void> {
    const { block, env } = this.props;
    const generation = ++this.generation;
    this.setState({ busy: true });
    try {
      const items = await env.hub.client.flow.runs(block.target);
      if (generation !== this.generation) return;
      this.setState({ status: "ready", items, error: undefined, busy: false });
      if (announce) env.announce(env.t("requests.refreshed"));
    } catch (error) {
      if (generation !== this.generation) return;
      if (isKilled(error)) env.killed();
      const key = errorKey(error, "run.unknown");
      // Only what the person can act on is named; everything else is "not right now".
      const known = key === "error.killed" || key === "error.scope" || key === "error.flow_sign_in" ? key : "run.unknown";
      this.setState({ status: "error", items: [], error: known, busy: false });
      if (announce) env.announce(env.t(known));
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
          <${RunState} status=${runStatus(item.status)} decision=${item.decision} env=${env} />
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
        <button type="button" class="pb-button" aria-label=${env.t("requests.refresh_named", { title })} aria-disabled=${this.state.busy ? "true" : undefined} onClick=${() => {
          if (!this.state.busy) void this.load(true);
        }}>${env.t("requests.refresh")}</button>
      </div>
      ${this.body()}
    </section>`;
  }
}
