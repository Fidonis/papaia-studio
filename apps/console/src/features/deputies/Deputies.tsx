/**
 * Review deputies and review capacity (contract §5 S2).
 *
 * A single reviewer on holiday must not stop every release in their tier.
 * People who hold a review role name a deputy for a period; the server only
 * accepts a deputy who holds every chosen role themselves
 * (`deputy_not_qualified`) and routes reviews to them while the period runs.
 * The deputy is chosen from a list of people who hold one of the caller's
 * review roles (`GET /me/deputies/candidates`), never by typing an identity
 * provider's account id (UI-14).
 * The capacity card shows administrators where reviews pile up: open and
 * overdue reviews per tier, how many people hold the role and how many of
 * them have a deputy.
 */
import { classes } from "@papaia/kit";
import { type SubmitEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { useLocation } from "react-router";

import { type CapacityWarning, DEPUTY_ROLES, type ReviewerCapacity } from "../../api/contract02";
import { useRead, useWrite } from "../../api/queries";
import { Button } from "../../components/Button";
import { Card } from "../../components/Card";
import { Alert, EmptyState, ErrorState } from "../../components/Feedback";
import { Combobox } from "../../components/Combobox";
import { ChoiceGroup, TextField } from "../../components/Form";
import { TierBadge } from "../../components/Governance";
import { useToast } from "../../components/Toasts";
import { useI18n } from "../../i18n";
import { QueryView } from "../admin/shared/ui";
import { TableWrap } from "../../components/TableWrap";

const SUB_PATTERN = /^[\x21-\x7e]{1,255}$/u;

export interface DeputyFormState {
  readonly sub: string;
  readonly roles: readonly string[];
  readonly from: string;
  readonly until: string;
}

export type DeputyFormError = "sub" | "roles" | "period" | "periodTooLong";

/**
 * Longest deputy period when the server has not said otherwise. The real limit
 * is a customer setting (`PAPAIA_DEPUTY_MAX_DAYS`, ADR-0074) that the server
 * reports as `deputy_max_days` in `GET /api/v1/me`.
 */
export const DEFAULT_DEPUTY_DAYS = 90;
const DAY_MS = 86_400_000;

/** Last day (`YYYY-MM-DD`) a period starting on `from` may end on, or `undefined` without a start. */
export function lastDeputyDay(from: string, maxDays: number): string | undefined {
  const start = new Date(`${from}T00:00:00Z`);
  if (from === "" || Number.isNaN(start.getTime())) return undefined;
  // The period runs from the start of the first to the end of the last day.
  return new Date(start.getTime() + (maxDays - 1) * DAY_MS).toISOString().slice(0, 10);
}

/** Checks the deputy form; dates are whole days, the period ends at the end of `until`. */
export function deputyInput(state: DeputyFormState, maxDays: number = DEFAULT_DEPUTY_DAYS): { readonly error: DeputyFormError } | { readonly input: { deputy_sub: string; roles: string[]; valid_from: string; valid_until: string } } {
  if (!SUB_PATTERN.test(state.sub.trim())) return { error: "sub" };
  if (state.roles.length === 0) return { error: "roles" };
  const from = new Date(`${state.from}T00:00:00`);
  const until = new Date(`${state.until}T23:59:59`);
  if (Number.isNaN(from.getTime()) || Number.isNaN(until.getTime()) || until <= from) return { error: "period" };
  if (until.getTime() - from.getTime() > maxDays * DAY_MS) return { error: "periodTooLong" };
  return { input: { deputy_sub: state.sub.trim(), roles: [...state.roles], valid_from: from.toISOString(), valid_until: until.toISOString() } };
}

/** Anchor of the deputies section on the qualification page (linked from reviews and the user menu). */
export const DEPUTIES_ANCHOR = "deputies";
export const DEPUTIES_PATH = `/qualification#${DEPUTIES_ANCHOR}`;

/** The roles of `held` a person can hand to a deputy. */
export function delegableRoles(held: readonly string[]): string[] {
  return DEPUTY_ROLES.filter((r) => held.includes(r));
}

/**
 * Role name of a deputy for approvals a person gives by name or as a member of a
 * group, without holding a review role (ADR-0109).
 */
export const NAMED = "named";

/** What the caller can hand to a deputy: review roles, and approvals by name when somebody could stand in. */
export function delegable(held: readonly string[], candidates: readonly { readonly roles: readonly string[] }[]): string[] {
  return [...delegableRoles(held), ...(candidates.some((c) => c.roles.includes(NAMED)) ? [NAMED] : [])];
}

function useRoleLabel(): (role: string) => string {
  const { t, label } = useI18n();
  return (role) => (role === NAMED ? t("approver.named") : label("adminArea.roles", role));
}

function AddDeputy({ roles }: { readonly roles: readonly string[] }): ReactNode {
  const { t } = useI18n();
  const roleLabel = useRoleLabel();
  const toast = useToast();
  const [state, setState] = useState<DeputyFormState>({ sub: "", roles: roles.length === 1 ? roles : [], from: "", until: "" });
  const [error, setError] = useState<DeputyFormError | null>(null);
  const candidates = useRead("deputyCandidates", []);
  const me = useRead("me", []);
  const maxDays = me.data?.deputy_max_days ?? DEFAULT_DEPUTY_DAYS;
  const lastDay = lastDeputyDay(state.from, maxDays);
  // People who hold every chosen role first; with no role chosen, everyone listed.
  const people = (candidates.data ?? []).filter((c) => state.roles.every((r) => c.roles.includes(r)));
  const add = useWrite("addDeputy", {
    onSuccess: () => {
      toast.show(t("deputies.added"), "success");
      setState({ sub: "", roles: roles.length === 1 ? roles : [], from: "", until: "" });
    },
  });
  const submit = (e: SubmitEvent): void => {
    e.preventDefault();
    const result = deputyInput(state, maxDays);
    if ("error" in result) {
      setError(result.error);
      return;
    }
    setError(null);
    add.mutate([result.input]);
  };
  return (
    <form className="stack" onSubmit={submit} noValidate>
      <ChoiceGroup
        multiple
        label={t("deputies.roles")}
        selected={state.roles}
        onChange={(v) => { setState((s) => ({ ...s, roles: v })); }}
        options={roles.map((r) => ({ value: r, label: roleLabel(r) }))}
        {...(error === "roles" ? { error: t("deputies.errors.roles") } : {})}
      />
      {candidates.isSuccess && candidates.data.length === 0 ? (
        <Alert tone="info">
          <p>{t("deputies.noCandidates")}</p>
        </Alert>
      ) : (
        <Combobox
          label={t("deputies.sub")}
          hint={t("deputies.subHint")}
          placeholder={t("deputies.subPlaceholder")}
          required
          value={people.some((c) => c.sub === state.sub) ? state.sub : null}
          onChange={(v) => { setState((s) => ({ ...s, sub: v ?? "" })); }}
          options={people.map((c) => ({
            value: c.sub,
            label: c.display_name ?? c.sub,
            description: t("deputies.candidateRoles", { roles: c.roles.map(roleLabel).join(", ") }),
          }))}
          {...(error === "sub" ? { error: t("deputies.errors.sub") } : {})}
        />
      )}
      {candidates.isError ? <ErrorState error={candidates.error} /> : null}
      <div className="form-grid form-grid--2">
        <TextField type="date" label={t("deputies.from")} value={state.from} onChange={(v) => { setState((s) => ({ ...s, from: v })); }} required {...(error === "period" ? { error: t("deputies.errors.period") } : error === "periodTooLong" ? { error: t("deputies.errors.periodTooLong", { days: maxDays }) } : {})} />
        <TextField
          type="date"
          label={t("deputies.until")}
          hint={t("deputies.untilHint", { days: maxDays })}
          value={state.until}
          onChange={(v) => { setState((s) => ({ ...s, until: v })); }}
          required
          {...(state.from === "" ? {} : { min: state.from })}
          {...(lastDay === undefined ? {} : { max: lastDay })}
        />
      </div>
      {add.isError ? <ErrorState error={add.error} triggered /> : null}
      <div className="btn-row">
        <Button type="submit" variant="primary" icon="plus" busy={add.isPending}>
          {t("deputies.add")}
        </Button>
      </div>
    </form>
  );
}

/**
 * "Deputies" on the qualification page; shown to people who hold a review role,
 * and to those who approve by name or through a group when somebody named with
 * them could stand in.
 */
export function DeputiesSection({ roles, reviewer = false }: { readonly roles: readonly string[]; /** Reviews may wait for the person without a review role. */ readonly reviewer?: boolean }): ReactNode {
  const { t, date } = useI18n();
  const roleLabel = useRoleLabel();
  const candidates = useRead("deputyCandidates", [], { enabled: reviewer || delegableRoles(roles).length > 0 });
  const mine = delegable(roles, candidates.data ?? []);
  const deputies = useRead("myDeputies", [], { enabled: mine.length > 0 });
  const remove = useWrite("removeDeputy");
  const location = useLocation();
  const anchor = useRef<HTMLDivElement>(null);
  // Links from the review queue and the user menu land here.
  useEffect(() => {
    if (location.hash === `#${DEPUTIES_ANCHOR}`) anchor.current?.scrollIntoView({ block: "start" });
  }, [location.hash]);
  if (mine.length === 0) return null;
  return (
    <div id={DEPUTIES_ANCHOR} ref={anchor}>
    <Card title={t("deputies.title")} description={t("deputies.intro")} icon="users" landmark>
      <div className="stack">
        <QueryView query={deputies}>
          {(list) =>
            list.length === 0 ? (
              <EmptyState>{t("deputies.none")}</EmptyState>
            ) : (
              <ul className="stack-sm">
                {list.map((d) => (
                  <li key={d.id} className="row row--between">
                    <span>
                      <strong>{d.deputy.display_name ?? d.deputy.sub}</strong>
                      <span className="meta"> · {d.roles.map(roleLabel).join(", ")} · {t("deputies.period", { from: date(d.valid_from), until: date(d.valid_until) })}</span>
                    </span>
                    <Button small variant="ghost" icon="trash-2" busy={remove.isPending && remove.variables[0] === d.id} onClick={() => { remove.mutate([d.id]); }}>
                      {t("deputies.remove")}
                    </Button>
                  </li>
                ))}
              </ul>
            )
          }
        </QueryView>
        <AddDeputy roles={mine} />
      </div>
    </Card>
    </div>
  );
}

const WARNING_TONE: Readonly<Record<CapacityWarning, "danger" | "warning">> = { no_holder: "danger", single_holder: "warning", overdue_share_high: "warning" };

function CapacityTable({ capacity }: { readonly capacity: ReviewerCapacity }): ReactNode {
  const { t, label, number } = useI18n();
  return (
    <div className="stack">
      {capacity.warnings.map((w) => (
        <Alert key={w} tone={WARNING_TONE[w]}>
          <p>{label("deputies.capacity.warnings", w)}</p>
        </Alert>
      ))}
      <TableWrap label={t("deputies.capacity.title")}>
        <table className="table">
          <caption className={classes.srOnly}>{t("deputies.capacity.title")}</caption>
          <thead>
            <tr>
              <th scope="col">{t("deputies.capacity.tier")}</th>
              <th scope="col">{t("deputies.capacity.open")}</th>
              <th scope="col">{t("deputies.capacity.overdue")}</th>
              <th scope="col">{t("deputies.capacity.median")}</th>
              <th scope="col">{t("deputies.capacity.holders")}</th>
            </tr>
          </thead>
          <tbody>
            {capacity.per_tier.map((row) => (
              <tr key={row.tier}>
                <th scope="row"><TierBadge tier={row.tier} /></th>
                <td>{number(row.open)}</td>
                <td>{number(row.overdue)}</td>
                <td>{row.median_hours_to_decision_90d === null ? "–" : t("deputies.capacity.hours", { hours: number(row.median_hours_to_decision_90d) })}</td>
                <td>{t("deputies.capacity.holdersValue", { holders: row.role_holders, deputies: row.holders_with_deputy })}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </TableWrap>
    </div>
  );
}

/** "Review capacity" card for the administration overview. */
export function ReviewCapacityCard(): ReactNode {
  const { t } = useI18n();
  const capacity = useRead("reviewerCapacity", []);
  return (
    <Card title={t("deputies.capacity.title")} description={t("deputies.capacity.intro")} level={2}>
      <QueryView query={capacity}>{(c) => <CapacityTable capacity={c} />}</QueryView>
    </Card>
  );
}
