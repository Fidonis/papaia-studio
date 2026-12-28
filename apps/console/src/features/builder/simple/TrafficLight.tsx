/**
 * One traffic light instead of the checks and changes tabs: ready to submit,
 * something missing, or "needs approval by X because Y". Read from the
 * server's publish preview of the saved draft (checks, tier, approvers,
 * triggers); no commit ids, no check codes.
 *
 * While a submission waits for approval the light says so ("submitted on …,
 * waits for approval") and offers to withdraw it (ADR-0062) instead of a
 * second submit button.
 */
import { classes } from "@papaia/kit";
import { type ReactNode, useState } from "react";

import type { PublishPreview } from "../../../api/types";
import { approverText } from "../../../components/Approval";
import { Button } from "../../../components/Button";
import { Alert } from "../../../components/Feedback";
import { Icon, type IconName } from "../../../components/Icon";
import { type Translator, useI18n } from "../../../i18n";
import { refusalOf } from "../shareText";

export type Light = "green" | "yellow" | "red" | "unknown";

export interface Verdict {
  readonly light: Light;
  /** Blocking problems, as plain messages. */
  readonly missing: readonly string[];
}

/** The state of the light for a publish preview. */
export function verdict(preview: PublishPreview | undefined, tr: Translator): Verdict {
  if (preview === undefined) return { light: "unknown", missing: [] };
  const refusal = refusalOf(tr, preview);
  const missing = [
    ...preview.check_report.findings.filter((f) => f.severity === "block").map((f) => tr.core(f.message_key)),
    // A missing deputy is chosen inside the share dialog: say so instead of "not allowed".
    ...(refusal === undefined ? [] : [refusal.action === "deputy" ? tr.t("share.deputyLight") : refusal.text]),
    ...(preview.forbidden_purpose ? [tr.core("check.manifest.purpose_forbidden")] : []),
  ];
  if (missing.length > 0 || preview.check_report.blocked || preview.outcome === "blocked") return { light: "red", missing: [...new Set(missing)] };
  if (preview.review_required || preview.outcome === "review") return { light: "yellow", missing: [] };
  return { light: "green", missing: [] };
}

const ICON: Readonly<Record<Light, IconName>> = { green: "circle-check", yellow: "clock", red: "circle-alert", unknown: "circle-dot" };

/** A submission that waits for approval. */
export interface PendingSubmission {
  readonly createdAt: string;
  /** Whom it will reach once approved, already as text ("your team"). */
  readonly audience: string;
  /** Which approvals are missing, which are there and until when. */
  readonly progress?: string | undefined;
  readonly withdraw: () => Promise<unknown>;
}

function Waiting({ pending }: { readonly pending: PendingSubmission }): ReactNode {
  const { t, date } = useI18n();
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  return (
    <div className="traffic-light traffic-light--yellow" data-tour="simple-traffic-light">
      <p className="traffic-light__status" role="status">
        <span className="traffic-light__lamp" aria-hidden="true">
          <Icon name="clock" size={18} />
        </span>
        <span className="traffic-light__text">
          <span className={classes.srOnly}>{t("simple.light.label")}: </span>
          <strong>{t("simple.light.waiting", { date: date(pending.createdAt) })}</strong>
          <span className="traffic-light__detail">{t("simple.light.waitingFor", { audience: pending.audience })}</span>
          {pending.progress === undefined ? null : <span className="traffic-light__detail">{pending.progress}</span>}
        </span>
      </p>
      <Button
        icon="x"
        busy={busy}
        onClick={() => {
          setBusy(true);
          setFailed(false);
          pending
            .withdraw()
            .catch(() => {
              setFailed(true);
            })
            .finally(() => {
              setBusy(false);
            });
        }}
      >
        {t("simple.light.withdraw")}
      </Button>
      {failed ? (
        <Alert tone="danger" live="assertive">
          <p>{t("simple.light.withdrawFailed")}</p>
        </Alert>
      ) : null}
    </div>
  );
}

export interface TrafficLightProps {
  readonly preview: PublishPreview | undefined;
  readonly loading: boolean;
  /** Unsaved changes: the light describes the last saved state. */
  readonly stale: boolean;
  readonly onShare: () => void;
  readonly shareDisabled: boolean;
  /** A submission waiting for approval: shown instead of the submit button. */
  readonly pending?: PendingSubmission | undefined;
  /**
   * What keeps the current, unsaved state from being saved (plain texts).
   * While there is any, the light is red for the state on screen, not the saved one.
   */
  readonly problems?: readonly string[] | undefined;
  /** What the author should look at before submitting, although nothing forbids it (plain texts). */
  readonly warnings?: readonly string[] | undefined;
}

export function TrafficLight({ preview, loading, stale, onShare, shareDisabled, pending, problems = [], warnings = [] }: TrafficLightProps): ReactNode {
  if (pending !== undefined) return <Waiting pending={pending} />;
  return <Light preview={preview} loading={loading} stale={stale} onShare={onShare} shareDisabled={shareDisabled} problems={problems} warnings={warnings} />;
}

type LightProps = Omit<TrafficLightProps, "pending">;

function Light({ preview, loading, stale, onShare, shareDisabled, problems = [], warnings = [] }: LightProps): ReactNode {
  const tr = useI18n();
  const { t } = tr;
  const local = problems.length > 0;
  const { light: checked, missing } = local ? { light: "red" as const, missing: problems } : verdict(preview, tr);
  // An app that would stay empty is not "ready", also when nothing forbids it.
  const light = checked === "green" && warnings.length > 0 ? "yellow" : checked;
  let headline: string;
  let detail: string | undefined;
  if (local) {
    headline = tr.tp("simple.light.missing", missing.length);
    detail = missing[0];
  } else if (preview === undefined) {
    headline = loading ? t("simple.light.checking") : t("simple.light.unknown");
  } else if (light === "red") {
    headline = tr.tp("simple.light.missing", Math.max(1, missing.length));
    detail = missing[0];
  } else if (checked === "green" && warnings.length > 0) {
    headline = tr.tp("simple.light.warnings", warnings.length);
    detail = warnings[0];
  } else if (light === "yellow") {
    const who = tr.list(preview.approvers.map((a) => approverText(tr, preview.approval?.entries, a)));
    const why = preview.triggers.length === 0 ? undefined : tr.list(preview.triggers.slice(0, 2).map((x) => tr.label("submit.trigger", x)));
    headline = who === "" ? t("simple.light.review") : t("simple.light.reviewBy", { who });
    detail = [
      warnings[0],
      why === undefined ? undefined : t("simple.light.because", { why }),
      preview.sla_working_days > 0 ? tr.tp("simple.light.days", preview.sla_working_days) : undefined,
    ]
      .filter((x) => x !== undefined)
      .join(" · ");
  } else {
    headline = preview.outcome === "post_review" ? t("simple.light.readyPostReview") : t("simple.light.ready");
  }
  return (
    <div className={`traffic-light traffic-light--${light}`} data-tour="simple-traffic-light">
      <p className="traffic-light__status" role="status">
        <span className="traffic-light__lamp" aria-hidden="true">
          <Icon name={ICON[light]} size={18} />
        </span>
        <span className="traffic-light__text">
          <span className={classes.srOnly}>{t("simple.light.label")}: </span>
          <strong>{headline}</strong>
          {detail === undefined || detail === "" ? null : <span className="traffic-light__detail">{detail}</span>}
          {stale && !local && preview !== undefined ? <span className="traffic-light__detail">{t("simple.light.stale")}</span> : null}
        </span>
      </p>
      <Button variant="primary" icon="send" onClick={onShare} disabled={shareDisabled} data-tour="simple-share">
        {t("simple.share")}
      </Button>
    </div>
  );
}
