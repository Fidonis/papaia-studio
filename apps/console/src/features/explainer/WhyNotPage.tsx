/**
 * "Why can't I ...?": every refusal a person can meet, in plain language,
 * with what it means, what they can do about it and which part of the
 * platform checks it.
 *
 * Links carry `?code=<reason>` (see `reasons.ts`); the matching entry is
 * highlighted and receives focus, so a screen reader announces it directly.
 * The page is static: it needs no API call and therefore also works when the
 * person has no access to anything yet.
 */
import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { Input } from "../../components/Form";
import { EmptyState } from "../../components/Feedback";
import { Icon } from "../../components/Icon";
import { PageHeader } from "../../components/PageHeader";
import { useI18n } from "../../i18n";
import { cx } from "../../lib/cx";
import { REASON_GROUPS, type ReasonId, reasonOf, reasonsIn } from "./reasons";
import "./explainer.css";

function ReasonEntry({ id, highlighted }: { readonly id: ReasonId; readonly highlighted: boolean }): ReactNode {
  const { t } = useI18n();
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!highlighted) return;
    const el = ref.current;
    el?.focus();
    if (typeof el?.scrollIntoView === "function") el.scrollIntoView({ block: "start" });
  }, [highlighted]);
  return (
    <article ref={ref} id={`why-${id}`} className={cx("why", highlighted && "why--current")} tabIndex={-1} aria-labelledby={`why-${id}-title`}>
      <h3 id={`why-${id}-title`} className="why__title">
        {t(`whyNot.reasons.${id}.title`)}
      </h3>
      <p>{t(`whyNot.reasons.${id}.meaning`)}</p>
      <p className="why__action">
        <Icon name="lightbulb" />
        <span>
          <strong>{t("whyNot.whatToDo")}</strong> {t(`whyNot.reasons.${id}.action`)}
        </span>
      </p>
      <p className="meta">{t(`whyNot.checkedBy.${checkedBy(id)}`)}</p>
    </article>
  );
}

/** Which component enforces a reason (shown so people know it is not a browser setting). */
function checkedBy(id: ReasonId): "gateway" | "controlPlane" | "browser" {
  switch (id) {
    case "network_blocked":
    case "link_blocked":
      return "browser";
    case "qualification_required":
    case "qualification_expired":
    case "separation_of_duties":
    case "account_not_personal":
    case "app_unavailable":
    case "tenant_mismatch":
      return "controlPlane";
    default:
      return "gateway";
  }
}

export function WhyNotPage(): ReactNode {
  const { t } = useI18n();
  const [params] = useSearchParams();
  const code = params.get("code");
  const current = code === null ? undefined : reasonOf(code);
  const [filter, setFilter] = useState("");
  const searchId = useId();
  const needle = filter.trim().toLocaleLowerCase();
  const matches = (id: ReasonId): boolean =>
    needle === "" || `${t(`whyNot.reasons.${id}.title`)} ${t(`whyNot.reasons.${id}.meaning`)}`.toLocaleLowerCase().includes(needle);
  const groups = REASON_GROUPS.map((group) => ({ group, ids: reasonsIn(group).filter(matches) })).filter((g) => g.ids.length > 0);

  return (
    <article className="stack">
      <PageHeader title={t("whyNot.title")} intro={t("whyNot.intro")} />
      <section aria-labelledby="why-principles" className="why-principles">
        <h2 id="why-principles">{t("whyNot.principlesTitle")}</h2>
        <ol>
          <li>{t("whyNot.principles.intersection")}</li>
          <li>{t("whyNot.principles.noNetwork")}</li>
          <li>{t("whyNot.principles.labels")}</li>
          <li>{t("whyNot.principles.enforced")}</li>
        </ol>
      </section>
      <div role="search" className="why-search">
        <label htmlFor={searchId}>{t("whyNot.search")}</label>
        <Input
          id={searchId}
          type="search"
          icon="search"
          value={filter}
          onChange={(e) => {
            setFilter(e.target.value);
          }}
        />
      </div>
      {groups.length === 0 ? <EmptyState title={t("whyNot.noMatchTitle")} illustration="search">{t("whyNot.noMatch")}</EmptyState> : null}
      {groups.map(({ group, ids }) => (
        <section key={group} aria-labelledby={`why-group-${group}`} className="stack-sm">
          <h2 id={`why-group-${group}`}>{t(`whyNot.groups.${group}`)}</h2>
          <div className="why-grid">
            {ids.map((id) => (
              <ReasonEntry key={id} id={id} highlighted={id === current} />
            ))}
          </div>
        </section>
      ))}
      <p>
        <Link to="/about/manager-visibility">{t("whyNot.privacyLink")}</Link>
      </p>
    </article>
  );
}
