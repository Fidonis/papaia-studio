/**
 * Kill switch (spec §6.5): trigger with an impact preview that lists affected
 * apps with criticality, confirm by a second person within 48 hours, lift.
 *
 * Triggering needs no four-eyes on purpose (speed matters in an incident); the
 * second-person confirmation follows. The server enforces both the role and
 * that the confirming person differs from the one who triggered.
 */
import { classes } from "@papaia/kit";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type SubmitEvent, type ReactNode, useState } from "react";

import { useApi } from "../../api/context";
import { useFourEyesOn } from "../../api/fourEyes";
import { type KillImpact, type KillLevel, type KillTarget } from "../../api/types";
import { Button } from "../../components/Button";
import { Alert, Badge, EmptyState, ErrorState, Loading } from "../../components/Feedback";
import { ChoiceGroup, SelectField, TextArea, TextField } from "../../components/Form";
import { TierBadge } from "../../components/Governance";
import { useToast } from "../../components/Toasts";
import { useI18n } from "../../i18n";
import { TableWrap } from "../../components/TableWrap";

export const KILL_LEVELS: readonly KillLevel[] = ["app", "release", "owner", "connector", "source", "view", "scope", "tenant"];

export function ImpactPreview({ impact }: { readonly impact: KillImpact }): ReactNode {
  const { t, tp, label } = useI18n();
  return (
    <section aria-labelledby="kill-impact">
      <h3 id="kill-impact">{t("kill.impactTitle")}</h3>
      <p>{tp("kill.impactCount", impact.total_apps)}</p>
      {impact.high_criticality > 0 ? (
        <Alert tone="danger" title={t("kill.highCriticalityTitle")}>
          <p>{tp("kill.highCriticality", impact.high_criticality)}</p>
        </Alert>
      ) : null}
      {impact.apps.length === 0 ? null : (
        <TableWrap label={t("kill.impactTitle")}>
          <table className="table">
            <caption className={classes.srOnly}>{t("kill.impactTitle")}</caption>
            <thead>
              <tr>
                <th scope="col">{t("kill.app")}</th>
                <th scope="col">{t("kill.criticality")}</th>
                <th scope="col">{t("reviews.tier")}</th>
                <th scope="col">{t("kill.users")}</th>
                <th scope="col">{t("kill.contact")}</th>
              </tr>
            </thead>
            <tbody>
              {impact.apps.map((app) => (
                <tr key={app.id}>
                  <th scope="row">{app.name}</th>
                  <td>
                    {app.criticality === null ? (
                      "–"
                    ) : (
                      <Badge tone={app.criticality === "high" ? "danger" : app.criticality === "medium" ? "warning" : "neutral"}>
                        {label("criticality", app.criticality)}
                      </Badge>
                    )}
                  </td>
                  <td>
                    <TierBadge tier={app.tier} />
                  </td>
                  <td>{app.active_users === null ? t("metrics.belowK") : String(app.active_users)}</td>
                  <td>{app.emergency_contact ?? "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableWrap>
      )}
    </section>
  );
}

function TriggerForm(): ReactNode {
  const { t } = useI18n();
  const api = useApi();
  const client = useQueryClient();
  const toast = useToast();
  const [level, setLevel] = useState<KillLevel>("app");
  const [target, setTarget] = useState("");
  const [reason, setReason] = useState("");
  const [acknowledged, setAcknowledged] = useState<string[]>([]);
  const [previewed, setPreviewed] = useState<KillTarget | undefined>();
  const [errors, setErrors] = useState<{ target?: string; reason?: string; ack?: string }>({});

  const impact = useMutation({ mutationFn: (kt: KillTarget) => api.killImpact(kt) });
  const trigger = useMutation({
    mutationFn: () => api.createKillSwitch({ level, target: level === "tenant" ? "" : target.trim(), reason: reason.trim() }),
    onSuccess: async () => {
      toast.show(t("kill.triggered"), "success");
      setTarget("");
      setReason("");
      setAcknowledged([]);
      setPreviewed(undefined);
      impact.reset();
      await client.invalidateQueries({ queryKey: ["killswitches"] });
    },
  });

  const current: KillTarget = { level, target: level === "tenant" ? "" : target.trim() };
  const previewMatches = previewed?.level === current.level && previewed.target === current.target;

  const preview = (event: SubmitEvent): void => {
    event.preventDefault();
    if (level !== "tenant" && target.trim() === "") {
      setErrors({ target: t("kill.targetRequired") });
      return;
    }
    setErrors({});
    setPreviewed(current);
    impact.mutate(current);
  };

  const fire = (): void => {
    const next: { reason?: string; ack?: string } = {};
    if (reason.trim() === "") next.reason = t("kill.reasonRequired");
    if (acknowledged.length === 0) next.ack = t("kill.ackRequired");
    setErrors(next);
    if (Object.keys(next).length === 0) trigger.mutate();
  };

  return (
    <section className="card" aria-labelledby="kill-trigger">
      <h3 id="kill-trigger">{t("kill.triggerTitle")}</h3>
      <form onSubmit={preview} noValidate>
        <SelectField
          label={t("kill.level")}
          options={KILL_LEVELS.map((l) => ({ value: l, label: t(`kill.levels.${l}`) }))}
          value={level}
          onChange={(v) => {
            const next = KILL_LEVELS.find((l) => l === v);
            if (next !== undefined) setLevel(next);
          }}
        />
        {level === "tenant" ? (
          <Alert tone="warning">
            <p>{t("kill.tenantWarning")}</p>
          </Alert>
        ) : (
          <TextField label={t("kill.target")} hint={t("kill.targetHint")} value={target} onChange={setTarget} required error={errors.target} />
        )}
        <Button type="submit" busy={impact.isPending}>
          {t("kill.preview")}
        </Button>
      </form>
      {impact.isError ? <ErrorState error={impact.error} triggered /> : null}
      {impact.isSuccess && previewMatches ? (
        <div className="stack">
          <ImpactPreview impact={impact.data} />
          <TextArea label={t("kill.reason")} hint={t("kill.reasonHint")} value={reason} onChange={setReason} required error={errors.reason} />
          <ChoiceGroup
            label={t("kill.confirmLabel")}
            multiple
            options={[{ value: "ack", label: t("kill.ack") }]}
            selected={acknowledged}
            onChange={setAcknowledged}
            error={errors.ack}
          />
          {trigger.isError ? <ErrorState error={trigger.error} triggered /> : null}
          <Button variant="danger" busy={trigger.isPending} onClick={fire}>
            {t("kill.fire")}
          </Button>
        </div>
      ) : null}
    </section>
  );
}

/** A second person must confirm within 48 hours (spec §7). */
function confirmDue(createdAt: string): string {
  return new Date(new Date(createdAt).getTime() + 48 * 3600 * 1000).toISOString();
}

export function KillSwitchPanel(): ReactNode {
  const { t, dateTime, label } = useI18n();
  const api = useApi();
  const client = useQueryClient();
  const fourEyes = useFourEyesOn();
  const list = useQuery({ queryKey: ["killswitches"], queryFn: () => api.killSwitches(true), refetchInterval: 15_000 });
  const refresh = async (): Promise<void> => {
    await client.invalidateQueries({ queryKey: ["killswitches"] });
  };
  const confirm = useMutation({ mutationFn: (id: string) => api.confirmKillSwitch(id), onSuccess: refresh });
  const lift = useMutation({
    mutationFn: ({ id, reason }: { readonly id: string; readonly reason: string }) => api.liftKillSwitch(id, reason),
    onSuccess: refresh,
  });

  return (
    <div className="stack">
      <p>{t("kill.intro")}</p>
      <TriggerForm />
      <section aria-labelledby="kill-active">
        <h3 id="kill-active">{t("kill.active")}</h3>
        {list.isPending ? <Loading /> : null}
        {list.isError ? <ErrorState error={list.error} onRetry={() => void list.refetch()} /> : null}
        {list.isSuccess && list.data.items.length === 0 ? <EmptyState>{t("kill.none")}</EmptyState> : null}
        {list.isSuccess && list.data.items.length > 0 ? (
          <TableWrap label={t("kill.active")}>
            <table className="table">
              <caption className={classes.srOnly}>{t("kill.active")}</caption>
              <thead>
                <tr>
                  <th scope="col">{t("kill.level")}</th>
                  <th scope="col">{t("kill.target")}</th>
                  <th scope="col">{t("kill.reason")}</th>
                  <th scope="col">{t("kill.by")}</th>
                  <th scope="col">{t("kill.confirmation")}</th>
                  <th scope="col">{t("myApps.actions")}</th>
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((k) => (
                  <tr key={k.id}>
                    <th scope="row">{label("kill.levels", k.level)}</th>
                    <td>
                      <code>{k.target === "" ? "–" : k.target}</code>
                    </td>
                    <td>{k.reason}</td>
                    <td>
                      <div className="meta">{dateTime(k.created_at)}</div>
                    </td>
                    <td>
                      {k.confirmed_at === null ? (
                        <Badge tone="warning">{t("kill.awaiting", { date: dateTime(confirmDue(k.created_at)) })}</Badge>
                      ) : (
                        dateTime(k.confirmed_at)
                      )}
                    </td>
                    <td>
                      <span className="btn-row">
                        {k.confirmed_at === null ? (
                          <Button
                            small
                            disabled={k.is_own && fourEyes}
                            {...(k.is_own && fourEyes ? { title: t("fourEyes.ownHint") } : {})}
                            busy={confirm.isPending && confirm.variables === k.id}
                            onClick={() => {
                              confirm.mutate(k.id);
                            }}
                          >
                            {t("kill.confirm")}
                          </Button>
                        ) : null}
                        <Button
                          small
                          busy={lift.isPending && lift.variables.id === k.id}
                          onClick={() => {
                            if (!window.confirm(t("kill.liftConfirm"))) return;
                            const reason = window.prompt(t("kill.reason"))?.trim() ?? "";
                            if (reason.length >= 3) lift.mutate({ id: k.id, reason });
                          }}
                        >
                          {t("kill.lift")}
                        </Button>
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableWrap>
        ) : null}
        {confirm.isError ? <ErrorState error={confirm.error} triggered /> : null}
        {lift.isError ? <ErrorState error={lift.error} triggered /> : null}
      </section>
    </div>
  );
}
