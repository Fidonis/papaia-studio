/**
 * Builder assistant chat (ADR-0021).
 *
 * The gateway builds the prompt server-side: it reads the draft as the
 * author on the builder channel (class ceiling `internal`), drops every
 * `system` message the browser sends and only takes the *path* of the open
 * file from an `Open file: <path>` hint. The console therefore sends nothing
 * but the conversation and that hint; file contents never travel from the
 * browser to the model.
 *
 * Answers may carry a proposal: file changes the platform has already run
 * through the check pipeline and the author-ceiling check. A proposal that
 * asks for access the author does not have is rejected as a whole. An
 * applicable proposal is sealed by the gateway (bound to person, app, draft
 * and parent commit) and becomes a commit only when the author clicks
 * "apply"; the browser cannot alter it in between.
 *
 * The conversation lives in memory only: it may quote draft code and must
 * not outlive the page or the session.
 */
import { classes } from "@papaia/kit";
import { type SubmitEvent, type ReactNode, useEffect, useId, useRef, useState } from "react";

import { useWrite } from "../../api/queries";
import type { BuilderProposal, ChatMessage } from "../../api/types";
import { Button } from "../../components/Button";
import { Alert, Badge, EmptyState, ErrorState } from "../../components/Feedback";
import { TextArea } from "../../components/Form";
import { Icon } from "../../components/Icon";
import { useToast } from "../../components/Toasts";
import { useI18n } from "../../i18n";

/** Older turns are dropped to keep requests bounded. */
export const MAX_TURNS = 20;

/** The only context the gateway takes from the browser: the path of the open file. */
export function openFileHint(path: string): ChatMessage {
  return { role: "system", content: `Open file: ${path.replace(/[\r\n]/gu, " ").slice(0, 512)}\n` };
}

export interface Turn {
  readonly message: ChatMessage;
  readonly proposal?: BuilderProposal;
}

export interface ChatPanelProps {
  readonly appId: string;
  readonly draftId: string;
  /** Path of the open file, sent as a hint. */
  readonly openPath: string | undefined;
  /** Unsaved edits: applying a proposal would conflict, so it waits for save or discard. */
  readonly dirty: boolean;
  /**
   * The conversation, owned by the builder page so that it survives switching
   * between the side-panel tabs (it still lives in memory only).
   */
  readonly log: readonly Turn[];
  readonly onLog: (update: (current: readonly Turn[]) => readonly Turn[]) => void;
}

function ProposalCard({ proposal, dirty }: { readonly proposal: BuilderProposal; readonly dirty: boolean }): ReactNode {
  const tr = useI18n();
  const { t, tp } = tr;
  const toast = useToast();
  const [note, setNote] = useState("");
  const apply = useWrite("applyProposal", {
    onSuccess: () => {
      toast.show(t("studio.proposalApplied"), "success");
    },
  });
  const blocking = proposal.findings.filter((f) => f.severity === "block").length;
  const rejected = proposal.denied_scopes.length > 0;
  return (
    <div className="proposal" role="group" aria-label={t("studio.proposal")}>
      <p className="proposal__title">
        <Icon name="git-compare" />
        <span>{tp("studio.proposalFiles", proposal.changes.length)}</span>
        {rejected ? <Badge tone="danger">{t("studio.proposalRejected")}</Badge> : blocking > 0 ? <Badge tone="warning">{tp("studio.blockingFindings", blocking)}</Badge> : <Badge tone="success">{t("studio.checksPassed")}</Badge>}
      </p>
      {rejected ? (
        <Alert tone="danger" title={t("studio.deniedTitle")}>
          <p>{t("studio.deniedText")}</p>
          <ul>
            {proposal.denied_scopes.map((d) => (
              <li key={d.scope}>
                <code>{d.scope}</code> – {tr.core(`policy.${d.reason}`)}
              </li>
            ))}
          </ul>
        </Alert>
      ) : null}
      <ul className="proposal__changes">
        {proposal.changes.map((c) => (
          <li key={c.path}>
            <details>
              <summary>
                <Badge tone={c.op === "delete" ? "danger" : "info"}>{t(`studio.op.${c.op}`)}</Badge> <code>{c.path}</code>
              </summary>
              {c.content === null ? null : <pre className="proposal__code"><code>{c.content}</code></pre>}
            </details>
          </li>
        ))}
      </ul>
      {proposal.findings.length > 0 ? (
        <ul className="proposal__findings" aria-label={t("studio.findings")}>
          {proposal.findings.map((f, i) => (
            <li key={`${f.code}-${String(i)}`}>
              <Badge tone={f.severity === "block" ? "danger" : f.severity === "warn" ? "warning" : "neutral"}>{t(`checks.sev.${f.severity}`)}</Badge> {tr.core(f.message_key)}
              {f.file === null ? null : <span className="meta"> ({f.line === null ? f.file : `${f.file}:${String(f.line)}`})</span>}
            </li>
          ))}
        </ul>
      ) : null}
      {proposal.dropped.length > 0 ? <p className="meta">{tp("studio.dropped", proposal.dropped.length)}</p> : null}
      {proposal.applicable && proposal.token !== undefined ? (
        apply.isSuccess ? (
          <p className="meta">
            <Icon name="circle-check" /> {t("studio.proposalApplied")}
          </p>
        ) : (
          <form
            className="proposal__apply"
            onSubmit={(e) => {
              e.preventDefault();
              if (dirty || proposal.token === undefined) return;
              apply.mutate([{ proposal: proposal.token, ...(note.trim() === "" ? {} : { message: note.trim().slice(0, 500) }) }]);
            }}
          >
            <TextArea label={t("builder.commitNote")} value={note} onChange={setNote} rows={1} maxLength={500} />
            {dirty ? <p className="meta">{t("studio.saveFirst")}</p> : null}
            <Button type="submit" variant="primary" size="sm" icon="check" busy={apply.isPending} disabled={dirty}>
              {t("studio.apply")}
            </Button>
            {apply.isError ? <ErrorState error={apply.error} triggered /> : null}
          </form>
        )
      ) : null}
    </div>
  );
}

export function ChatPanel({ appId, draftId, openPath, dirty, log, onLog }: ChatPanelProps): ReactNode {
  const { t } = useI18n();
  const id = useId();
  const [input, setInput] = useState("");
  const end = useRef<HTMLLIElement>(null);
  const send = useWrite("builderChat", {
    onSuccess: (result) => {
      onLog((current) => [...current, { message: { role: "assistant", content: result.message.content }, ...(result.proposal === undefined ? {} : { proposal: result.proposal }) }]);
    },
  });

  useEffect(() => {
    if (typeof end.current?.scrollIntoView === "function") end.current.scrollIntoView({ block: "nearest" });
  }, [log.length, send.isPending]);

  const submit = (event: SubmitEvent): void => {
    event.preventDefault();
    const text = input.trim();
    if (text === "" || send.isPending) return;
    const next: readonly Turn[] = [...log, { message: { role: "user", content: text } }];
    onLog(() => next);
    setInput("");
    const history = next.slice(-MAX_TURNS).map((turn) => turn.message);
    send.mutate([{ app_id: appId, draft_id: draftId, messages: [...(openPath === undefined ? [] : [openFileHint(openPath)]), ...history] }]);
  };

  return (
    <section className="chat" aria-labelledby={`${id}-title`}>
      <h3 id={`${id}-title`} className={classes.srOnly}>
        {t("builder.assistant.title")}
      </h3>
      <p className="meta chat__scope">
        <Icon name="shield-check" /> {t("builder.assistant.scope")}
      </p>
      {log.length === 0 && !send.isPending ? (
        <EmptyState title={t("studio.chatEmptyTitle")} illustration="inbox">
          {t("studio.chatEmpty")}
        </EmptyState>
      ) : null}
      <ol className="chat-log" aria-live="polite" aria-label={t("builder.assistant.log")}>
        {log.map((turn, index) => (
          <li key={String(index)} className={turn.message.role === "user" ? "chat-log__item chat-log__item--user" : "chat-log__item"}>
            <span className="chat-log__role">{turn.message.role === "user" ? t("builder.assistant.you") : t("builder.assistant.title")}</span>
            <p className="chat-log__text">{turn.message.content}</p>
            {turn.proposal === undefined ? null : <ProposalCard proposal={turn.proposal} dirty={dirty} />}
          </li>
        ))}
        {send.isPending ? (
          <li className="chat-log__item">
            <span className="chat-log__role">{t("builder.assistant.title")}</span>
            <p className="chat-log__text meta">{t("builder.assistant.thinking")}</p>
          </li>
        ) : null}
        <li ref={end} aria-hidden="true" className="chat-log__end" />
      </ol>
      {send.isError ? <ErrorState error={send.error} triggered /> : null}
      <form onSubmit={submit} className="chat__form">
        <TextArea label={t("builder.assistant.question")} value={input} onChange={setInput} rows={3} maxLength={4000} />
        <Button type="submit" variant="primary" icon="send" busy={send.isPending} disabled={input.trim() === ""}>
          {t("builder.assistant.send")}
        </Button>
      </form>
    </section>
  );
}
