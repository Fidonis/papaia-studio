/**
 * "Approvals": who has to agree before other people use an app (ADR-0109).
 *
 * Two rows can be edited, two are fixed and say why. Until something is saved
 * the organisation profile answers; the page shows its rules and offers to
 * start from them. The two start buttons only fill the form. Before saving,
 * a summary says in sentences what changes and from when; with the platform's
 * four-eyes principle on, the change waits for a second person.
 *
 * Nothing here decides: the server checks the document, the roles and every
 * single approval again.
 */
import { type ReactNode, useMemo, useRef, useState } from "react";

import { useRead, useWrite } from "../../../api/queries";
import type { ApprovalRuleOptions, ApprovalRules, RuleEntry } from "../../../api/types";
import { entryText } from "../../../components/Approval";
import { Button } from "../../../components/Button";
import { Card } from "../../../components/Card";
import { ConfirmDialog } from "../../../components/Dialog";
import { Alert, Badge, ErrorState } from "../../../components/Feedback";
import { RadioGroup, SelectField, TextArea, TextField } from "../../../components/Form";
import { PageHeader } from "../../../components/PageHeader";
import { useToast } from "../../../components/Toasts";
import { type Translator, useI18n } from "../../../i18n";
import { useCan } from "../permissions";
import { QueryView, RequireCapability } from "../shared/ui";
import { ApproverPicker } from "./ApproverPicker";
import {
  approverName,
  balanced,
  type Change,
  changes,
  type ConditionKind,
  CONDITIONS,
  documentOf,
  extraProblems,
  type ExtraState,
  fromProfile,
  isComplete,
  MAX_ENTRIES,
  type Mode,
  type OnOverdue,
  profileRow,
  readDocument,
  ROW_IDS,
  type RowId,
  rowOf,
  rowProblems,
  type RowState,
  rowText,
  type RulesState,
  sameDocument,
  simple,
  stateOf,
  withMode,
} from "./model";

const COLLECTION = "approval-rules";

/** The sentences of the profile, for rows nobody has set. */
function profileTexts(tr: Translator, rules: ApprovalRules): Record<RowId, string> {
  const name = tr.label("adminArea.profile.presets", rules.preset_name);
  const text = (id: RowId): string => `${tr.t("adminArea.approvalRules.says.profile", { name })} ${rowText(tr, profileRow(rules, id))}`;
  return { T: text("T"), H: text("H") };
}

function ChangeList({ list }: { readonly list: readonly Change[] }): ReactNode {
  const { t } = useI18n();
  if (list.length === 0) return <p>{t("adminArea.approvalRules.noChange")}</p>;
  return (
    <dl className="approval-changes">
      {list.map((c) => (
        <div key={c.key}>
          <dt>{c.title}</dt>
          {c.before === null ? null : (
            <dd>
              <span className="approval-changes__when">{t("adminArea.approvalRules.before")}</span> {c.before}
            </dd>
          )}
          <dd>
            <span className="approval-changes__when">{t("adminArea.approvalRules.after")}</span> {c.after ?? t("adminArea.approvalRules.dropped")}
          </dd>
        </div>
      ))}
    </dl>
  );
}

// -- warnings, state of the platform ---------------------------------------------------------

function entryWarnings(tr: Translator, place: string, entry: RuleEntry, fourEyes: boolean): string[] {
  const { t } = tr;
  const found = entry.alternatives.flatMap((a) =>
    a.problem == null ? [] : [`${place}: ${approverName(tr, { kind: a.kind, id: a.id, label: a.label ?? null, problem: a.problem })} – ${t(`adminArea.approvalRules.problem.${a.problem}`)}`],
  );
  if (!entry.reachable) found.unshift(`${place}: ${t("adminArea.approvalRules.nobodyLeft")}`);
  else if (entry.only_one && fourEyes) found.push(`${place}: ${t("adminArea.approvalRules.onlyOne")}`);
  return found;
}

function Warnings({ rules }: { readonly rules: ApprovalRules }): ReactNode {
  const tr = useI18n();
  const { t } = tr;
  const on = rules.four_eyes === "on";
  const list = [
    ...rules.rows.flatMap((row) => row.entries.flatMap((e) => entryWarnings(tr, t(`adminArea.approvalRules.rows.${row.tier}.title`), e, on))),
    ...rules.additional.flatMap((rule) => {
      const place = t(`adminArea.approvalRules.extra.when.${rule.when.kind}`, { name: rule.when.id });
      return [...(rule.known ? [] : [`${place}: ${t("adminArea.approvalRules.unknownCondition")}`]), ...entryWarnings(tr, place, rule.entry, on)];
    }),
  ];
  if (list.length === 0) return null;
  return (
    <Alert tone="warning" title={t("adminArea.approvalRules.warnings")}>
      <ul>
        {[...new Set(list)].map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
    </Alert>
  );
}

function FourEyes({ on }: { readonly on: boolean }): ReactNode {
  const { t } = useI18n();
  return (
    <Card title={t("adminArea.approvalRules.fourEyes.title")} icon="users" level={2}>
      <p>
        <Badge tone={on ? "success" : "neutral"}>{t(on ? "adminArea.setup.reviewers.on" : "adminArea.setup.reviewers.off")}</Badge> {t(on ? "adminArea.approvalRules.fourEyes.on" : "adminArea.approvalRules.fourEyes.off")}
      </p>
      <p className="meta">{t("adminArea.approvalRules.fourEyes.where")}</p>
    </Card>
  );
}

function LiveBelow({ rules }: { readonly rules: ApprovalRules }): ReactNode {
  const { t, tp } = useI18n();
  if (rules.live_below.length === 0) return null;
  return (
    <Card title={t("adminArea.approvalRules.below.title")} icon="info" level={2}>
      <p>{tp("adminArea.approvalRules.below.text", rules.live_below.length)}</p>
      <ul>
        {rules.live_below.map((item) => (
          <li key={item.app_id}>
            <strong>{item.app_name}</strong> <span className="meta">({t("desk.version", { n: item.release_number })})</span>: {t(`adminArea.approvalRules.below.needs.${item.needs}`)}
          </li>
        ))}
      </ul>
    </Card>
  );
}

function PendingChange({ rules, canDecide }: { readonly rules: ApprovalRules; readonly canDecide: boolean }): ReactNode {
  const tr = useI18n();
  const { t, dateTime } = tr;
  const toast = useToast();
  const [reason, setReason] = useState("");
  const [decision, setDecision] = useState<"approve" | "reject" | null>(null);
  const done = (text: string): void => {
    setDecision(null);
    toast.show(text, "success");
  };
  const approve = useWrite("approveConfigChange", { onSuccess: () => { done(t("adminArea.approvalRules.pending.approved")); } });
  const reject = useWrite("rejectConfigChange", { onSuccess: () => { done(t("adminArea.approvalRules.pending.rejected")); } });
  const pending = rules.pending_change;
  if (pending === null) return null;
  const list = changes(tr, readDocument(rules.document), readDocument(rules.pending_document), profileTexts(tr, rules));
  const mayDecide = canDecide && (!pending.is_own || rules.four_eyes === "off");
  const write = decision === "reject" ? reject : approve;
  return (
    <Card title={t(rules.four_eyes === "on" ? "adminArea.approvalRules.pending.title" : "adminArea.approvalRules.pending.titleMay")} icon="clock" level={2}>
      <p>{t(`adminArea.approvalRules.pending.${!pending.is_own ? "other" : rules.four_eyes === "off" ? "ownMay" : "own"}`, { date: dateTime(pending.proposed_at) })}</p>
      <ChangeList list={list} />
      {mayDecide ? (
        <div className="btn-row">
          <Button variant="primary" onClick={() => { setDecision("approve"); }}>{t("adminArea.approvalRules.pending.approve")}</Button>
          <Button onClick={() => { setDecision("reject"); }}>{t("adminArea.approvalRules.pending.reject")}</Button>
        </div>
      ) : null}
      <ConfirmDialog
        open={decision !== null}
        title={t(decision === "reject" ? "adminArea.approvalRules.pending.reject" : "adminArea.approvalRules.pending.approve")}
        description={t(decision === "reject" ? "adminArea.approvalRules.pending.rejectText" : "adminArea.approvalRules.nextVersion")}
        confirmLabel={t(decision === "reject" ? "adminArea.approvalRules.pending.reject" : "adminArea.approvalRules.pending.approve")}
        tone={decision === "reject" ? "danger" : "primary"}
        busy={write.isPending}
        failure={write.error}
        onConfirm={() => { write.mutate([pending.id, reason.trim() === "" ? undefined : reason.trim()]); }}
        onCancel={() => { setDecision(null); write.reset(); }}
      >
        <TextArea label={t("adminArea.approvalRules.pending.reason")} value={reason} onChange={setReason} rows={2} maxLength={2000} />
      </ConfirmDialog>
    </Card>
  );
}

// -- the rows ---------------------------------------------------------------------------------

/** What the platform fixes, with the reason. */
function LockedRow({ rules, id }: { readonly rules: ApprovalRules; readonly id: "G" | "K" }): ReactNode {
  const tr = useI18n();
  const { t } = tr;
  const entries = rowOf(rules, id).entries;
  return (
    <Card title={t(`adminArea.approvalRules.rows.${id}.title`)} description={t(`adminArea.approvalRules.rows.${id}.what`)} icon="lock" level={3} tone="muted">
      <p>
        <strong>{t(`adminArea.approvalRules.rows.${id}.rule`)}</strong>
        {entries.length === 0 ? null : ` ${t("adminArea.approvalRules.rows.K.who", { who: tr.list(entries.map((e) => entryText(tr, { ...e, alternatives: e.alternatives.map((a) => ({ kind: a.kind, role: a.kind === "role" ? a.id : null, label: a.label ?? null })) }))) })}`}
      </p>
      <p className="meta">{t(`adminArea.approvalRules.rows.${id}.why`)}</p>
    </Card>
  );
}

interface RowEditorProps {
  readonly id: RowId;
  readonly row: RowState;
  readonly profile: ApprovalRules["preset_name"];
  readonly options: ApprovalRuleOptions;
  readonly showErrors: boolean;
  readonly modes: readonly Mode[];
  readonly onChange: (row: RowState) => void;
}

function RowEditor({ id, row, profile, options, showErrors, modes, onChange }: RowEditorProps): ReactNode {
  const { t, label } = useI18n();
  const problems = rowProblems(row);
  const setEntry = (index: number, approvers: RowState["entries"][number]): void => {
    onChange({ ...row, configured: true, entries: row.entries.map((e, i) => (i === index ? approvers : e)) });
  };
  return (
    <Card
      title={t(`adminArea.approvalRules.rows.${id}.title`)}
      description={t(`adminArea.approvalRules.rows.${id}.what`)}
      icon={id === "T" ? "users" : "shield-check"}
      level={3}
      landmark
    >
      <div className="stack">
        {/* In the body, not in the header: on a phone the title needs the whole width. */}
        <p>{row.configured ? <Badge tone="info">{t("adminArea.approvalRules.ownRule")}</Badge> : <Badge tone="neutral">{t("adminArea.approvalRules.fromProfile")}</Badge>}</p>
        <RadioGroup
          label={t("adminArea.approvalRules.when")}
          variant="cards"
          value={row.mode}
          onChange={(v) => { onChange(withMode(row, v as Mode)); }}
          options={modes.map((m) => ({ value: m, label: t(`adminArea.approvalRules.mode.${m}.label`), description: t(`adminArea.approvalRules.mode.${m}.text`) }))}
        />
        {row.mode === "live_first" ? (
          <div className="form-grid form-grid--2">
            <TextField
              type="number"
              label={t("adminArea.approvalRules.days")}
              hint={t("adminArea.approvalRules.daysHint")}
              value={row.days}
              onChange={(days) => { onChange({ ...row, configured: true, days }); }}
              min={1}
              max={90}
              required
              {...(showErrors && problems.days ? { error: t("adminArea.approvalRules.daysError") } : {})}
            />
            <SelectField
              label={t("adminArea.approvalRules.overdue.label")}
              value={row.onOverdue}
              onChange={(v) => { onChange({ ...row, configured: true, onOverdue: v as OnOverdue }); }}
              options={(["revert_private", "notify"] as const).map((v) => ({ value: v, label: t(`adminArea.approvalRules.overdue.${v}`) }))}
            />
          </div>
        ) : null}
        {row.mode === "none" ? (
          <p className="meta">{t("adminArea.approvalRules.uploads")}</p>
        ) : (
          row.entries.map((entry, index) => (
            // An approval has no name of its own: its place is its identity.
            <div key={String(index)} className="approval-entry stack-sm">
              <ApproverPicker
                label={row.entries.length === 1 ? t("adminArea.approvalRules.who") : t("adminArea.approvalRules.whoOf", { n: index + 1 })}
                value={entry}
                onChange={(approvers) => { setEntry(index, approvers); }}
                options={options}
                {...(showErrors && problems.entries.includes(index) ? { error: t("adminArea.approvalRules.nobodyError") } : {})}
              />
              {index === 0 ? null : (
                <div>
                  <Button small variant="ghost" icon="trash-2" onClick={() => { onChange({ ...row, configured: true, entries: row.entries.filter((_, i) => i !== index) }); }}>
                    {t("adminArea.approvalRules.removeSecond")}
                  </Button>
                </div>
              )}
            </div>
          ))
        )}
        <div className="btn-row">
          {row.mode === "none" || row.entries.length >= MAX_ENTRIES ? null : (
            <Button small icon="plus" onClick={() => { onChange({ ...row, configured: true, entries: [...row.entries, []] }); }}>
              {t("adminArea.approvalRules.addSecond")}
            </Button>
          )}
          {row.configured ? (
            <Button small variant="ghost" onClick={() => { onChange({ ...row, configured: false }); }}>
              {t("adminArea.approvalRules.useProfile", { name: label("adminArea.profile.presets", profile) })}
            </Button>
          ) : null}
        </div>
        {row.mode !== "none" && row.entries.length > 1 ? <p className="meta">{t("adminArea.approvalRules.says.both")}</p> : null}
      </div>
    </Card>
  );
}

// -- additional approvals -----------------------------------------------------------------------

const OPTIONS_OF = { connection: "connections", data_source: "data_sources", target: "targets", team: "teams" } as const satisfies Record<ConditionKind, keyof ApprovalRuleOptions>;

function ExtraEditor({ rule, options, showErrors, onChange, onRemove }: {
  readonly rule: ExtraState;
  readonly options: ApprovalRuleOptions;
  readonly showErrors: boolean;
  readonly onChange: (rule: ExtraState) => void;
  readonly onRemove: () => void;
}): ReactNode {
  const { t, locale } = useI18n();
  const offered = options[OPTIONS_OF[rule.kind]].map((o) => ({ value: o.id, label: o.label[locale] }));
  if (rule.id !== "" && !offered.some((o) => o.value === rule.id)) offered.unshift({ value: rule.id, label: rule.id });
  const problems = extraProblems(rule);
  return (
    <li className="approval-extra stack-sm">
      <div className="form-grid form-grid--2">
        <SelectField
          label={t("adminArea.approvalRules.extra.kindLabel")}
          value={rule.kind}
          onChange={(kind) => { onChange({ ...rule, kind: kind as ConditionKind, id: "" }); }}
          options={CONDITIONS.map((k) => ({ value: k, label: t(`adminArea.approvalRules.extra.kind.${k}`) }))}
        />
        <SelectField
          label={t(`adminArea.approvalRules.extra.which.${rule.kind}`)}
          value={rule.id}
          onChange={(id) => { onChange({ ...rule, id }); }}
          emptyLabel={t("adminArea.approvalRules.extra.choose")}
          options={offered}
          required
          {...(showErrors && problems.id ? { error: t("adminArea.approvalRules.extra.whichError") } : {})}
        />
      </div>
      <ApproverPicker
        label={t("adminArea.approvalRules.extra.who")}
        value={rule.approvers}
        onChange={(approvers) => { onChange({ ...rule, approvers }); }}
        options={options}
        {...(showErrors && problems.approvers ? { error: t("adminArea.approvalRules.nobodyError") } : {})}
      />
      <div>
        <Button small variant="ghost" icon="trash-2" onClick={onRemove}>
          {t("adminArea.approvalRules.extra.remove")}
        </Button>
      </div>
    </li>
  );
}

// -- the form -------------------------------------------------------------------------------------

function Editor({ rules, options }: { readonly rules: ApprovalRules; readonly options: ApprovalRuleOptions }): ReactNode {
  const tr = useI18n();
  const { t, label } = tr;
  const toast = useToast();
  const saved = useMemo(() => stateOf(rules), [rules]);
  const [state, setState] = useState<RulesState>(saved);
  const [showErrors, setShowErrors] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [filled, setFilled] = useState("");
  const form = useRef<HTMLDivElement>(null);
  const nextKey = useRef(saved.extra.length);
  const profile = profileTexts(tr, rules);
  const before = readDocument(rules.document);
  const after = documentOf(state);
  const changed = !sameDocument(before, after);
  const on = rules.four_eyes === "on";
  const save = useWrite("applyConfig", {
    onSuccess: (result) => {
      setConfirming(false);
      toast.show(t(result.status === "pending_confirmation" ? "adminArea.approvalRules.savedWaiting" : "adminArea.approvalRules.saved"), result.status === "pending_confirmation" ? "info" : "success");
    },
  });

  const fill = (how: "simple" | "balanced" | "profile"): void => {
    setState(how === "simple" ? simple : how === "balanced" ? balanced : fromProfile);
    setShowErrors(false);
    setFilled(t(`adminArea.approvalRules.filled.${how}`));
  };
  const review = (): void => {
    if (isComplete(state)) {
      setConfirming(true);
      return;
    }
    setShowErrors(true);
    // After the messages are drawn: the first field that lacks something.
    requestAnimationFrame(() => form.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus());
  };
  const setExtra = (next: readonly ExtraState[]): void => {
    setState((s) => ({ ...s, extra: next }));
  };

  return (
    <div className="stack-lg approval-form" ref={form}>
      {rules.version === 0 ? (
        <Alert tone="info" title={t("adminArea.approvalRules.profileTitle", { name: label("adminArea.profile.presets", rules.preset_name) })}>
          <p>{t("adminArea.approvalRules.profileText")}</p>
          <Button small onClick={() => { fill("profile"); }}>{t("adminArea.approvalRules.startFromProfile")}</Button>
        </Alert>
      ) : null}

      <section aria-labelledby="approval-start" className="stack-sm">
        <h2 id="approval-start">{t("adminArea.approvalRules.start.title")}</h2>
        <p className="meta">{t("adminArea.approvalRules.start.text")}</p>
        <ul className="approval-start">
          {(["simple", "balanced"] as const).map((how) => (
            <li key={how}>
              <Button onClick={() => { fill(how); }} aria-describedby={`approval-start-${how}`}>{t(`adminArea.approvalRules.start.${how}`)}</Button>
              <span id={`approval-start-${how}`} className="meta">{t(`adminArea.approvalRules.start.${how}Text`)}</span>
            </li>
          ))}
        </ul>
        <p role="status" className="meta">{filled}</p>
      </section>

      <section aria-labelledby="approval-rows" className="stack">
        <h2 id="approval-rows">{t("adminArea.approvalRules.rowsTitle")}</h2>
        <p className="meta">{t("adminArea.approvalRules.nextVersion")}</p>
        <LockedRow rules={rules} id="G" />
        {ROW_IDS.map((id) => (
          <RowEditor
            key={id}
            id={id}
            row={state[id]}
            profile={rules.preset_name}
            options={options}
            showErrors={showErrors}
            modes={rowOf(rules, id).choices}
            onChange={(row) => {
              // Back to the profile: show what it says, not what was typed.
              setState((s) => ({ ...s, [id]: row.configured ? row : profileRow(rules, id) }));
            }}
          />
        ))}
        <LockedRow rules={rules} id="K" />
      </section>

      <Card title={t("adminArea.approvalRules.extra.title")} description={t("adminArea.approvalRules.extra.intro")} icon="plus" level={2} landmark>
        <div className="stack">
          {state.extra.length === 0 ? <p className="meta">{t("adminArea.approvalRules.extra.none")}</p> : null}
          <ul className="plain-list">
            {state.extra.map((rule) => (
              <ExtraEditor
                key={rule.key}
                rule={rule}
                options={options}
                showErrors={showErrors}
                onChange={(next) => { setExtra(state.extra.map((r) => (r.key === rule.key ? next : r))); }}
                onRemove={() => { setExtra(state.extra.filter((r) => r.key !== rule.key)); }}
              />
            ))}
          </ul>
          <div>
            <Button
              small
              icon="plus"
              onClick={() => {
                setExtra([...state.extra, { key: nextKey.current, kind: "connection", id: "", approvers: [] }]);
                nextKey.current += 1;
              }}
            >
              {t("adminArea.approvalRules.extra.add")}
            </Button>
          </div>
        </div>
      </Card>

      <div className="form-actions form-actions--sticky">
        {changed ? (
          <Button variant="ghost" onClick={() => { setState(saved); setShowErrors(false); setFilled(""); }}>{t("adminArea.approvalRules.discard")}</Button>
        ) : null}
        <Button variant="primary" disabled={!changed} onClick={review}>{t("adminArea.approvalRules.review")}</Button>
      </div>

      <ConfirmDialog
        open={confirming}
        title={t("adminArea.approvalRules.confirmTitle")}
        description={t("adminArea.approvalRules.nextVersion")}
        confirmLabel={t(on ? "adminArea.approvalRules.propose" : "adminArea.approvalRules.save")}
        tone="primary"
        busy={save.isPending}
        failure={save.error}
        onConfirm={() => { save.mutate([COLLECTION, "default", { spec: after as unknown as Record<string, unknown> }, false]); }}
        onCancel={() => { setConfirming(false); save.reset(); }}
      >
        <ChangeList list={changes(tr, before, after, profile)} />
        {after.tiers.H !== undefined && before.tiers.H === undefined ? <p>{t("adminArea.approvalRules.targetsNote")}</p> : null}
        <p>{t(on ? "adminArea.approvalRules.secondPerson" : "adminArea.approvalRules.atOnce")}</p>
      </ConfirmDialog>
    </div>
  );
}

function ReadOnly({ rules }: { readonly rules: ApprovalRules }): ReactNode {
  const tr = useI18n();
  const { t } = tr;
  const state = stateOf(rules);
  return (
    <div className="stack">
      <LockedRow rules={rules} id="G" />
      {ROW_IDS.map((id) => (
        <Card key={id} title={t(`adminArea.approvalRules.rows.${id}.title`)} description={t(`adminArea.approvalRules.rows.${id}.what`)} level={3}>
          <p>{rowText(tr, state[id])}</p>
        </Card>
      ))}
      <LockedRow rules={rules} id="K" />
      {state.extra.map((x) => (
        <Card key={x.key} title={t(`adminArea.approvalRules.extra.when.${x.kind}`, { name: x.id })} level={3}>
          <p>{t("adminArea.approvalRules.says.beforeUse", { who: tr.list(x.approvers.map((a) => approverName(tr, a)), "disjunction") })}</p>
        </Card>
      ))}
    </div>
  );
}

function Approvals(): ReactNode {
  const { t } = useI18n();
  const canEdit = useCan()("platformWrite");
  const rules = useRead("approvalRules", []);
  const options = useRead("approvalRuleOptions", [], { enabled: canEdit });
  return (
    <>
      <PageHeader eyebrow={t("nav.sections.admin")} title={t("adminArea.approvalRules.title")} intro={t("adminArea.approvalRules.intro")} />
      <QueryView query={rules}>
        {(r) => (
          <div className="stack-lg">
            <PendingChange rules={r} canDecide={canEdit} />
            <Warnings rules={r} />
            {!canEdit ? (
              <ReadOnly rules={r} />
            ) : options.isError ? (
              <ErrorState error={options.error} onRetry={() => void options.refetch()} />
            ) : options.isSuccess ? (
              // A saved or approved change starts the form anew.
              <Editor key={`${String(r.version)}-${r.preset_name}`} rules={r} options={options.data} />
            ) : null}
            <FourEyes on={r.four_eyes === "on"} />
            <LiveBelow rules={r} />
          </div>
        )}
      </QueryView>
    </>
  );
}

export function ApprovalsPage(): ReactNode {
  const { t } = useI18n();
  return (
    <RequireCapability capability="policiesRead" title={t("adminArea.approvalRules.title")}>
      <Approvals />
    </RequireCapability>
  );
}
