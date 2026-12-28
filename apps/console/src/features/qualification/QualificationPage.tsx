/**
 * "My qualification": the Q0–Q4 ladder with what each level allows, the
 * person's level, validity with the days left, progress through the modules
 * per level and the built-in quiz (which can grant at most Q2, spec §6.1).
 *
 * Reminders and progress are shown to the person only; nothing on this page
 * is visible to managers (QUA-05), and the server stores no scores, attempts
 * or times, only "passed" with a date. The console therefore shows
 * completion per module, never a score.
 */
import type { ReactNode } from "react";

import { useRead } from "../../api/queries";
import type { QualificationModule, QualificationSelf } from "../../api/types";
import { LinkButton } from "../../components/Button";
import { Card } from "../../components/Card";
import { Alert, Badge, EmptyState, ErrorState, LoadingBlock } from "../../components/Feedback";
import { Icon } from "../../components/Icon";
import { PageHeader } from "../../components/PageHeader";
import { useI18n } from "../../i18n";
import { useSession } from "../../api/context";
import { DeputiesSection } from "../deputies/Deputies";
import "./qualification.css";

/** Highest level the built-in quiz can grant (`papaia_studio_core.qualification.QUIZ_MAX_LEVEL`). */
export const QUIZ_MAX_LEVEL = 2;

export const LEVELS = [0, 1, 2, 3, 4] as const;
type Level = (typeof LEVELS)[number];

/** Whole days from `now` until `until` (negative when past); undefined without a date. */
export function daysLeft(until: string | null, now: Date = new Date()): number | undefined {
  if (until === null) return undefined;
  const end = new Date(until).getTime();
  if (Number.isNaN(end)) return undefined;
  return Math.ceil((end - now.getTime()) / 86_400_000);
}

/** Completed and total modules per level. */
export function progressByLevel(modules: readonly QualificationModule[]): ReadonlyMap<number, { done: number; total: number }> {
  const out = new Map<number, { done: number; total: number }>();
  for (const m of modules) {
    const entry = out.get(m.level) ?? { done: 0, total: 0 };
    out.set(m.level, { done: entry.done + (m.completed_at === null ? 0 : 1), total: entry.total + 1 });
  }
  return out;
}

function asLevel(value: number): Level {
  return (LEVELS as readonly number[]).includes(value) ? (value as Level) : 0;
}

function Reminder({ q }: { readonly q: QualificationSelf }): ReactNode {
  const { t, tp, date } = useI18n();
  const left = daysLeft(q.valid_until);
  switch (q.state) {
    case "expiring":
      return (
        <Alert tone="warning" title={t("qualification.expiringTitle")}>
          <p>{t("qualification.expiring", { date: q.valid_until === null ? "" : date(q.valid_until) })}</p>
          {left === undefined || left < 0 ? null : <p>{tp("learn.daysLeft", left)}</p>}
        </Alert>
      );
    case "grace":
      return (
        <Alert tone="warning" title={t("qualification.graceTitle")}>
          <p>{t("qualification.grace", { date: q.grace_until === null ? "" : date(q.grace_until) })}</p>
        </Alert>
      );
    case "expired":
      return (
        <Alert tone="danger" title={t("qualification.expiredTitle")}>
          <p>{t("qualification.expired")}</p>
        </Alert>
      );
    default:
      return null;
  }
}

function Ladder({ current, progress }: { readonly current: Level; readonly progress: ReadonlyMap<number, { done: number; total: number }> }): ReactNode {
  const { t } = useI18n();
  return (
    <ol className="q-ladder" aria-label={t("learn.ladder")}>
      {LEVELS.map((level) => {
        const p = progress.get(level);
        const reached = level <= current;
        return (
          <li key={level} className={level === current ? "q-ladder__step q-ladder__step--current" : reached ? "q-ladder__step q-ladder__step--reached" : "q-ladder__step"} aria-current={level === current ? "step" : undefined}>
            <span className="q-ladder__badge" aria-hidden="true">
              {reached ? <Icon name="check" size={14} /> : `Q${String(level)}`}
            </span>
            <div className="q-ladder__body">
              <p className="q-ladder__title">
                {t(`qualification.levels.q${String(level) as `${Level}`}`)}
                {level === current ? <Badge tone="info">{t("learn.you")}</Badge> : null}
              </p>
              <p className="meta">{t(`learn.allows.q${String(level) as `${Level}`}`)}</p>
              {p === undefined ? null : (
                <div className="q-ladder__progress">
                  <progress max={p.total} value={p.done} aria-hidden="true" />
                  <span className="meta">{t("learn.modulesDone", { done: p.done, total: p.total })}</span>
                </div>
              )}
              {level > QUIZ_MAX_LEVEL ? <p className="meta">{t("learn.externalOnly")}</p> : null}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

function ModuleCard({ module: m }: { readonly module: QualificationModule }): ReactNode {
  const { t, date } = useI18n();
  const done = m.completed_at !== null;
  return (
    <article className="q-module" aria-labelledby={`mod-${m.id}`}>
      <div className="q-module__head">
        <h3 id={`mod-${m.id}`}>{m.title}</h3>
        {done ? (
          <Badge tone="success" icon="circle-check">
            {t("learn.done")}
          </Badge>
        ) : (
          <Badge tone="neutral">{t("learn.open")}</Badge>
        )}
      </div>
      <p className="meta">
        {t("qualification.moduleMeta", { level: `Q${String(m.level)}`, minutes: m.duration_minutes })} · {t("learn.version", { version: m.version })}
      </p>
      {m.completed_at === null ? null : <p>{t("qualification.completed", { date: date(m.completed_at) })}</p>}
      {m.has_quiz && m.level <= QUIZ_MAX_LEVEL && !done ? (
        <LinkButton small variant="primary" icon="play" to={`/qualification/quiz/${encodeURIComponent(m.id)}`} aria-label={t("learn.takeQuizFor", { module: m.title })}>
          {t("qualification.takeQuiz")}
        </LinkButton>
      ) : null}
      {m.level > QUIZ_MAX_LEVEL ? <p className="meta">{t("qualification.externalEvidence")}</p> : null}
    </article>
  );
}

export function QualificationPage(): ReactNode {
  const { t, tp, date, label } = useI18n();
  const session = useSession();
  const query = useRead("qualification", []);

  return (
    <>
      <PageHeader title={t("qualification.title")} intro={t("qualification.intro")} />
      {query.isPending ? <LoadingBlock lines={6} label={t("common.loading")} /> : null}
      {query.isError ? <ErrorState error={query.error} onRetry={() => void query.refetch()} /> : null}
      {query.isSuccess ? (
        <div className="stack">
          <Reminder q={query.data} />
          <DeputiesSection roles={session.user.roles} reviewer={session.user.reviewer === true} />
          <div className="q-grid">
            <Card title={t("qualification.myLevel")} icon="graduation-cap" landmark>
              <p className="q-level">
                <strong>{t(`qualification.levels.q${String(asLevel(query.data.level)) as `${Level}`}`)}</strong>
              </p>
              <dl className="dl">
                <dt>{t("qualification.state")}</dt>
                <dd>{label("qualification.states", query.data.state)}</dd>
                <dt>{t("qualification.achieved")}</dt>
                <dd>{query.data.achieved_at === null ? "–" : date(query.data.achieved_at)}</dd>
                <dt>{t("qualification.validUntil")}</dt>
                <dd>
                  {query.data.valid_until === null ? t("qualification.unlimited") : date(query.data.valid_until)}
                  {(() => {
                    const left = daysLeft(query.data.valid_until);
                    return left === undefined || left < 0 ? null : <span className="meta"> ({tp("learn.daysLeft", left)})</span>;
                  })()}
                </dd>
                <dt>{t("qualification.source")}</dt>
                <dd>{query.data.source === null ? "–" : label("qualification.sources", query.data.source)}</dd>
              </dl>
              <p className="meta">{t("qualification.privacy")}</p>
            </Card>
            <Card title={t("learn.ladder")} icon="list-checks" landmark>
              <Ladder current={asLevel(query.data.level)} progress={progressByLevel(query.data.modules)} />
            </Card>
          </div>
          <section aria-labelledby="qual-modules" className="stack-sm">
            <h2 id="qual-modules">{t("qualification.modules")}</h2>
            {query.data.modules.length === 0 ? (
              <EmptyState title={t("learn.noModulesTitle")} illustration="done">
                {t("qualification.noModules")}
              </EmptyState>
            ) : (
              <ul className="q-modules">
                {query.data.modules.map((m) => (
                  <li key={m.id}>
                    <ModuleCard module={m} />
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      ) : null}
    </>
  );
}
