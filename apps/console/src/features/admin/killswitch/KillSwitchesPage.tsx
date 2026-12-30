/**
 * Kill switches (spec §6.5): stop an app, a release, everything one person
 * owns, a connector, a view, a scope or the whole tenant.
 *
 * The flow is built for an incident under stress, so every step is explicit:
 * 1. choose the level (shown as a hierarchy from narrow to broad) and target,
 * 2. look at the impact preview (affected apps with criticality),
 * 3. state a reason and type the target's name (or the tenant id) to confirm.
 * Triggering needs nobody else on purpose (speed matters); it is confirmed
 * within 48 hours. Lifting takes two calls (KE-15): a request with a reason and
 * its completion; until then the switch stays active. While four eyes are on
 * the server enforces a different person for both (Fidonis/papaia#808).
 * After triggering, the page checks propagation: for app
 * and release switches it asks the gateway whether a call would now be
 * refused (`killed`), the same evaluation every real call goes through.
 *
 * In the list, targets carry the name the server resolved (app, version,
 * person) so nobody confirms a bare id; the id stays one click away. Confirm
 * and lift are offered only to holders of the kill-switch role, and confirming
 * repeats what is confirmed (level, target, reason, since) in a dialog first.
 * A confirmation past its 48-hour window is marked "Frist abgelaufen".
 */
import { classes } from "@papaia/kit";
import { type ReactNode, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { useApi } from "../../../api/context";
import { useFourEyesOn } from "../../../api/fourEyes";
import { useRead, useWrite } from "../../../api/queries";
import type { KillLevel, KillSwitch, KillTarget } from "../../../api/types";
import { Button } from "../../../components/Button";
import { Card } from "../../../components/Card";
import { type Column, DataTable } from "../../../components/DataTable";
import { ConfirmDialog } from "../../../components/Dialog";
import { Alert, Badge, ErrorState } from "../../../components/Feedback";
import { TextArea, TextField } from "../../../components/Form";
import { PageHeader } from "../../../components/PageHeader";
import { ShortId } from "../../../components/ShortId";
import { useToast } from "../../../components/Toasts";
import { useI18n } from "../../../i18n";
import { cx } from "../../../lib/cx";
import { usePageTokens } from "../../../lib/pageTokens";
import { ImpactPreview, KILL_LEVELS } from "../KillSwitchPanel";
import { PLATFORM_ROLES, useCan } from "../permissions";
import { RequireCapability } from "../shared/ui";
import { isListed, TargetPicker, useTargetName } from "./TargetPicker";

/** Example of a permission pattern in the target hint, shown verbatim. */
export const SCOPE_PATTERN_EXAMPLE = "tool:crm";

/** Hours within which a switch has to be confirmed (spec §7). */
export const CONFIRM_WINDOW_HOURS = 48;

/** Deadline for the second-person confirmation. */
export function confirmDue(createdAt: string): Date {
  return new Date(new Date(createdAt).getTime() + CONFIRM_WINDOW_HOURS * 3600 * 1000);
}

/**
 * The target the server expects for a level. The tenant level targets the
 * signed-in tenant's id (an empty target is rejected by the server).
 */
export function killTarget(level: KillLevel, target: string, tenant: string): KillTarget {
  return { level, target: level === "tenant" ? tenant : target.trim() };
}

/** Propagation can be checked through the gateway only where it names an app release. */
export function checkablePropagation(level: string): boolean {
  return level === "app" || level === "release";
}

/**
 * Which lift step the viewer may take: request, agree to another's request, or wait.
 * While four eyes are on, whoever asked and whoever set the switch never complete the
 * lift ("own", "set"); while they are off, they may (Fidonis/papaia#808).
 */
export function liftStep(ks: Pick<KillSwitch, "active" | "lift_requested_at" | "lift_requested_by_me"> & { is_own?: boolean }, fourEyes = true): "request" | "complete" | "own" | "set" | null {
  if (!ks.active) return null;
  if (ks.lift_requested_at == null) return "request";
  if (!fourEyes) return "complete";
  if (ks.lift_requested_by_me === true) return "own";
  return ks.is_own === true ? "set" : "complete";
}

/** Whether the 48-hour confirmation window of an unconfirmed switch has passed (or it escalated). */
export function confirmationOverdue(ks: Pick<KillSwitch, "confirmed_at" | "escalated_at" | "created_at">, now: Date = new Date()): boolean {
  if (ks.confirmed_at !== null) return false;
  return ks.escalated_at !== null || confirmDue(ks.created_at).getTime() < now.getTime();
}

function asLevel(value: string | null): KillLevel {
  return KILL_LEVELS.find((l) => l === value) ?? "app";
}

type Propagation = "checking" | "effective" | "pending" | "unknown";

function PropagationCheck({ ks }: { readonly ks: KillSwitch }): ReactNode {
  const { t } = useI18n();
  const api = useApi();
  const can = useCan();
  const [state, setState] = useState<Propagation | null>(null);
  if (!checkablePropagation(ks.level) || !can("gatewayRead")) return <span className="meta">{t("adminArea.kill.propagationAuto")}</span>;
  const check = async (): Promise<void> => {
    setState("checking");
    try {
      const app = ks.level === "app" ? await api.app(ks.target) : null;
      const slug = app?.slug;
      const release = ks.level === "release" ? ks.target : (app?.current_release_id ?? null);
      if (slug === undefined || release === null) {
        setState("unknown");
        return;
      }
      const result = await api.simulateGateway({ app_slug: slug, version: release, scope: "*", subject: { groups: [], roles: [] } });
      setState(result.reason_codes.includes("killed") ? "effective" : "pending");
    } catch {
      setState("unknown");
    }
  };
  return (
    <span className="row">
      {state === null || state === "checking" ? null : (
        <Badge tone={state === "effective" ? "success" : state === "pending" ? "warning" : "neutral"}>{t(`adminArea.kill.propagation.${state}`)}</Badge>
      )}
      <Button small variant="ghost" busy={state === "checking"} onClick={() => void check()}>
        {t("adminArea.kill.checkPropagation")}
      </Button>
    </span>
  );
}

/** The switch's target by name, linked to the app record where the viewer can open it, the id copyable. */
function KillTargetCell({ ks }: { readonly ks: KillSwitch }): ReactNode {
  const { t } = useI18n();
  const can = useCan();
  const name = ks.target_name ?? null;
  if (name === null) return <code>{ks.target === "" ? "–" : ks.target}</code>;
  const text = ks.target_release_number == null ? name : t("adminArea.kill.targetVersion", { name, version: ks.target_release_number });
  const appId = ks.target_app_id ?? null;
  return (
    <span className="stack-xs">
      {appId !== null && can("appRecordRead") ? <Link to={`/inventory/${encodeURIComponent(appId)}`}>{text}</Link> : <span>{text}</span>}
      <ShortId value={ks.target} copyLabel={t("adminArea.kill.targetId")} />
    </span>
  );
}

function Trigger({ tenant }: { readonly tenant: string }): ReactNode {
  const tr = useI18n();
  const { t } = tr;
  const toast = useToast();
  const [params] = useSearchParams();
  const [level, setLevel] = useState<KillLevel>(asLevel(params.get("level")));
  const [target, setTarget] = useState(params.get("target") ?? "");
  const [reason, setReason] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const impact = useWrite("killImpact");
  const create = useWrite("createKillSwitch", {
    onSuccess: () => {
      toast.show(t("kill.triggered"), "success");
      setConfirming(false);
      setReason("");
      setTarget("");
      impact.reset();
    },
  });
  const current = killTarget(level, target, tenant);
  const listed = isListed(level);
  const name = useTargetName(level, current.target);
  const previewed = impact.variables?.[0];
  const fresh = impact.isSuccess && previewed?.level === current.level && previewed.target === current.target;
  const preview = (): void => {
    if (current.target === "") {
      setError(t("kill.targetRequired"));
      return;
    }
    setError(undefined);
    impact.mutate([current]);
  };
  return (
    <Card title={t("kill.triggerTitle")} description={t("adminArea.kill.triggerIntro")} icon="power">
      <div className="stack">
        <fieldset className="kill-levels">
          <legend>{t("kill.level")}</legend>
          <ol className="kill-levels__list">
            {KILL_LEVELS.map((l, i) => (
              <li key={l} className={cx("kill-levels__item", l === level && "is-selected")}>
                <label>
                  <input
                    type="radio"
                    name="kill-level"
                    value={l}
                    checked={l === level}
                    onChange={() => {
                      setLevel(l);
                      setTarget("");
                      impact.reset();
                    }}
                  />
                  <span className="kill-levels__name">{t(`kill.levels.${l}`)}</span>
                  <span className="meta">{t(`adminArea.kill.levelHint.${l}`)}</span>
                  <span className={classes.srOnly}>{t("adminArea.kill.breadth", { n: i + 1, total: KILL_LEVELS.length })}</span>
                </label>
              </li>
            ))}
          </ol>
        </fieldset>
        {level === "tenant" ? (
          <Alert tone="danger" title={t("adminArea.kill.tenantTitle")}>
            <p>{t("kill.tenantWarning")}</p>
            <p className="meta">{t("adminArea.kill.tenantId", { tenant })}</p>
          </Alert>
        ) : listed ? (
          <TargetPicker
            key={level}
            level={level}
            value={target}
            onChange={(v) => {
              setTarget(v);
              setError(undefined);
              impact.reset();
            }}
            {...(error === undefined ? {} : { error })}
          />
        ) : (
          <TextField
            label={t("kill.target")}
            hint={t(`adminArea.kill.targetHint.${level}`, { example: SCOPE_PATTERN_EXAMPLE })}
            value={target}
            onChange={(v) => {
              setTarget(v);
              impact.reset();
            }}
            required
            {...(error === undefined ? {} : { error })}
          />
        )}
        <div className="btn-row">
          <Button icon="eye" busy={impact.isPending} onClick={preview}>
            {t("kill.preview")}
          </Button>
        </div>
        {impact.isError ? <ErrorState error={impact.error} triggered /> : null}
        {fresh ? (
          <div className="stack">
            <ImpactPreview impact={impact.data} />
            <TextArea label={t("kill.reason")} hint={t("kill.reasonHint")} value={reason} onChange={setReason} required rows={3} maxLength={500} />
            <div className="btn-row">
              <Button variant="danger" icon="power" disabled={reason.trim().length < 3} onClick={() => { setConfirming(true); }}>
                {t("kill.fire")}
              </Button>
              {reason.trim().length < 3 ? <span className="meta">{t("adminArea.common.reasonRequired")}</span> : null}
            </div>
          </div>
        ) : null}
      </div>
      <ConfirmDialog
        open={confirming}
        title={t("adminArea.kill.confirmTitle", { level: t(`kill.levels.${level}`) })}
        description={t(listed ? "adminArea.kill.confirmName" : "adminArea.kill.confirmText")}
        confirmLabel={t("kill.fire")}
        confirmPhrase={name}
        confirmByName={listed}
        busy={create.isPending}
        {...(create.isError ? { failure: create.error } : {})}
        onCancel={() => {
          setConfirming(false);
          create.reset();
        }}
        onConfirm={() => { create.mutate([{ ...current, reason: reason.trim() }]); }}
      >
        {name === current.target ? null : (
          <p>
            <strong>{t("kill.target")}:</strong> {name} <ShortId value={current.target} copyLabel={t("adminArea.kill.targetId")} />
          </p>
        )}
        <p>
          <strong>{t("kill.reason")}:</strong> {reason.trim()}
        </p>
      </ConfirmDialog>
    </Card>
  );
}

function ActiveSwitches(): ReactNode {
  const tr = useI18n();
  const { t, dateTime, label, relativeTime } = tr;
  const toast = useToast();
  const [showLifted, setShowLifted] = useState(false);
  const tokens = usePageTokens();
  // Newest first and paged: with lifted switches the list is a history that
  // outgrows one page, and its first page used to be the oldest switches.
  const list = useRead("killSwitches", [showLifted ? undefined : true, tokens.token, "desc"], { refetchInterval: 15_000, placeholderData: (prev) => prev });
  const can = useCan();
  const mayWrite = can("killWrite");
  const fourEyes = useFourEyesOn();
  const [lifting, setLifting] = useState<KillSwitch | null>(null);
  const [confirming, setConfirming] = useState<KillSwitch | null>(null);
  const [liftReason, setLiftReason] = useState("");
  const confirm = useWrite("confirmKillSwitch", {
    onSuccess: () => {
      toast.show(t("adminArea.kill.confirmed"), "success");
      setConfirming(null);
    },
  });
  const lift = useWrite("liftKillSwitch", {
    onSuccess: (result) => {
      toast.show(t(result.active ? "adminArea.kill.liftRequested" : "adminArea.kill.lifted"), "success");
      setLifting(null);
      setLiftReason("");
    },
  });
  const liftingStep = lifting === null ? null : liftStep(lifting, fourEyes);
  const columns: Column<KillSwitch>[] = [
    { id: "level", header: t("kill.level"), rowHeader: true, sortValue: (k) => KILL_LEVELS.indexOf(asLevel(k.level)), cell: (k) => label("kill.levels", k.level) },
    {
      id: "target",
      header: t("kill.target"),
      cell: (k) => <KillTargetCell ks={k} />,
    },
    { id: "reason", header: t("kill.reason"), cell: (k) => k.reason },
    { id: "created", header: t("adminArea.kill.since"), sortValue: (k) => k.created_at, cell: (k) => <time dateTime={k.created_at} title={dateTime(k.created_at)}>{relativeTime(k.created_at)}</time> },
    {
      id: "confirmation",
      header: t("kill.confirmation"),
      cell: (k) => {
        if (k.confirmed_at !== null) return <Badge tone="success">{dateTime(k.confirmed_at)}</Badge>;
        const due = confirmDue(k.created_at);
        if (confirmationOverdue(k)) {
          return (
            <span className="stack-xs">
              <Badge tone="danger" dot>{t("adminArea.kill.overdue")}</Badge>
              <span className="meta">{t("adminArea.kill.dueWas", { date: dateTime(due) })}</span>
            </span>
          );
        }
        return <Badge tone="warning">{t("kill.awaiting", { date: dateTime(due) })}</Badge>;
      },
    },
    {
      id: "state",
      header: t("adminArea.kill.state"),
      cell: (k) =>
        k.active ? (
          <span className="stack-xs">
            <Badge tone="danger" dot>{t("adminArea.kill.active")}</Badge>
            {k.lift_requested_at == null ? null : <Badge tone="warning">{t("adminArea.kill.liftPending")}</Badge>}
          </span>
        ) : (
          <Badge tone="neutral">{t("adminArea.kill.liftedOn", { date: k.lifted_at === null ? "–" : dateTime(k.lifted_at) })}</Badge>
        ),
    },
    { id: "propagation", header: t("adminArea.kill.propagationHeader"), cell: (k) => (k.active ? <PropagationCheck ks={k} /> : "–") },
    {
      id: "actions",
      header: t("adminArea.common.actions"),
      hideable: false,
      cell: (k) =>
        k.active && mayWrite ? (
          <span className="btn-row">
            {k.confirmed_at === null ? (
              <Button small disabled={k.is_own && fourEyes} {...(k.is_own && fourEyes ? { title: t("fourEyes.ownHint") } : {})} onClick={() => { setConfirming(k); }}>
                {t("kill.confirm")}
              </Button>
            ) : null}
            {liftStep(k, fourEyes) === "request" ? (
              <Button small variant="ghost" onClick={() => { setLifting(k); }}>
                {t("kill.liftRequest")}
              </Button>
            ) : (
              <Button small variant="ghost" disabled={liftStep(k, fourEyes) === "own" || liftStep(k, fourEyes) === "set"} {...(liftStep(k, fourEyes) === "own" ? { title: t("kill.liftOwnHint") } : liftStep(k, fourEyes) === "set" ? { title: t("kill.liftSetHint") } : {})} onClick={() => { setLifting(k); }}>
                {t("kill.liftComplete")}
              </Button>
            )}
          </span>
        ) : null,
    },
  ];
  return (
    <div className="stack">
      <div className="row row--between">
        <h2 id="kill-active">{t("kill.active")}</h2>
        <label className="row">
          <input type="checkbox" checked={showLifted} onChange={(e) => { setShowLifted(e.target.checked); tokens.reset(); }} />
          {t("adminArea.kill.showLifted")}
        </label>
      </div>
      <DataTable
        caption={t("kill.active")}
        columns={columns}
        rows={list.data?.items}
        getRowId={(k) => k.id}
        loading={list.isPending}
        error={list.error ?? undefined}
        onRetry={() => void list.refetch()}
        defaultSort={{ column: "created", direction: "desc" }}
        rowClassName={(k) => (k.active ? "is-denied" : undefined)}
        pagination={{
          page: tokens.page,
          hasPrevious: tokens.hasPrevious,
          hasNext: list.data?.next_page_token != null,
          onPrevious: tokens.previous,
          onNext: () => {
            const next = list.data?.next_page_token;
            if (next != null) tokens.next(next);
          },
          busy: list.isFetching,
        }}
        emptyTitle={t("adminArea.kill.noneTitle")}
        emptyText={t("kill.none")}
        emptyIllustration="done"
      />
      <ConfirmDialog
        open={confirming !== null}
        title={t("adminArea.kill.confirmSecondTitle")}
        description={t("adminArea.kill.confirmSecondText")}
        confirmLabel={t("kill.confirm")}
        tone="primary"
        busy={confirm.isPending}
        {...(confirm.isError ? { failure: confirm.error } : {})}
        onCancel={() => {
          setConfirming(null);
          confirm.reset();
        }}
        onConfirm={() => {
          if (confirming !== null) confirm.mutate([confirming.id]);
        }}
      >
        {confirming === null ? null : (
          <dl className="dl">
            <div className="dl__row">
              <dt>{t("kill.level")}</dt>
              <dd>{label("kill.levels", confirming.level)}</dd>
            </div>
            <div className="dl__row">
              <dt>{t("kill.target")}</dt>
              <dd>
                <KillTargetCell ks={confirming} />
              </dd>
            </div>
            <div className="dl__row">
              <dt>{t("kill.reason")}</dt>
              <dd>{confirming.reason}</dd>
            </div>
            <div className="dl__row">
              <dt>{t("adminArea.kill.since")}</dt>
              <dd>{dateTime(confirming.created_at)}</dd>
            </div>
          </dl>
        )}
      </ConfirmDialog>
      <ConfirmDialog
        open={lifting !== null}
        title={t("adminArea.kill.liftTitle")}
        description={t(liftingStep === "complete" ? "kill.liftConfirm" : "kill.liftRequestConfirm")}
        confirmLabel={t(liftingStep === "complete" ? "kill.liftComplete" : "kill.liftRequest")}
        tone="primary"
        busy={lift.isPending}
        {...(lift.isError ? { failure: lift.error } : {})}
        onCancel={() => {
          setLifting(null);
          lift.reset();
        }}
        onConfirm={() => {
          if (lifting !== null && liftReason.trim().length >= 3) lift.mutate([lifting.id, liftReason.trim()]);
        }}
      >
        <TextArea label={t("kill.reason")} hint={t("adminArea.common.reasonRequired")} value={liftReason} onChange={setLiftReason} required rows={2} maxLength={500} />
      </ConfirmDialog>
    </div>
  );
}

function KillSwitches(): ReactNode {
  const { t } = useI18n();
  const can = useCan();
  const me = useRead("me", []);
  return (
    <>
      <PageHeader eyebrow={t("nav.sections.admin")} title={t("adminArea.kill.title")} intro={t("kill.intro")} />
      <div className="stack-lg">
        {can("killWrite") && me.data !== undefined ? <Trigger tenant={me.data.tenant} /> : null}
        {can("killWrite") ? null : (
          <Alert tone="info">
            <p>
              {t("adminArea.kill.readOnly", { claim: PLATFORM_ROLES.killswitch })}
              {can("adminRead") ? <> <Link to="/admin/role-mapping">{t("adminArea.roleMapping.title")}</Link></> : null}
            </p>
          </Alert>
        )}
        <ActiveSwitches />
      </div>
    </>
  );
}

export function KillSwitchesPage(): ReactNode {
  const { t } = useI18n();
  return (
    <RequireCapability capability="killRead" title={t("adminArea.kill.title")}>
      <KillSwitches />
    </RequireCapability>
  );
}
