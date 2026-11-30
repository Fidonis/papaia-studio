/**
 * "What can my manager see?" (WC-08). A static, plain-language explanation of
 * what is and is not recorded and who can see what. Content mirrors
 * docs/compliance/works-council.md and docs/guides/end-user.md.
 */
import type { ReactNode } from "react";
import { Link } from "react-router";

import { Card } from "../../components/Card";
import { Icon, type IconName } from "../../components/Icon";
import { PageHeader } from "../../components/PageHeader";
import { type MessageKey, useI18n } from "../../i18n";
import "./explainer.css";

const CAN_SEE: readonly MessageKey[] = ["explainer.can.usageAggregated", "explainer.can.ownAppData", "explainer.can.reviews"];
const CANNOT_SEE: readonly MessageKey[] = [
  "explainer.cannot.content",
  "explainer.cannot.individualUse",
  "explainer.cannot.qualificationReminders",
  "explainer.cannot.quizScores",
  "explainer.cannot.accessLog",
];
const EXCEPTIONS: readonly MessageKey[] = ["explainer.exceptions.breakGlass", "explainer.exceptions.appPurpose"];

function List({ items, icon }: { readonly items: readonly MessageKey[]; readonly icon: IconName }): ReactNode {
  const { t } = useI18n();
  return (
    <ul className="explainer-list">
      {items.map((key) => (
        <li key={key}>
          <Icon name={icon} />
          <span>{t(key)}</span>
        </li>
      ))}
    </ul>
  );
}

export function ManagerExplainerPage(): ReactNode {
  const { t } = useI18n();
  return (
    <article className="stack">
      <PageHeader title={t("explainer.title")} intro={t("explainer.intro")} />
      <div className="explainer-grid">
        <Card title={t("explainer.canTitle")} icon="eye" landmark>
          <List items={CAN_SEE} icon="check" />
        </Card>
        <Card title={t("explainer.cannotTitle")} icon="eye-off" landmark>
          <List items={CANNOT_SEE} icon="x" />
        </Card>
        <Card title={t("explainer.exceptionsTitle")} icon="shield-alert" landmark>
          <List items={EXCEPTIONS} icon="triangle-alert" />
        </Card>
      </div>
      <section aria-labelledby="ex-rights">
        <h2 id="ex-rights">{t("explainer.rightsTitle")}</h2>
        <p>{t("explainer.rights")}</p>
        <p>
          <Link to="/help/why">{t("whyNot.title")}</Link>
        </p>
      </section>
    </article>
  );
}
