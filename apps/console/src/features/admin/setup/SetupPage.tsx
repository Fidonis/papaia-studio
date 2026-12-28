/**
 * Setup path for the first administrator (STU-31-A3 after Ä-56).
 *
 * Three steps: connect sources, who may build, who reviews. The last step
 * shows the platform setting "Freigaben: Vier-Augen-Prinzip an|aus" (E-18).
 * It is read from the platform, never set here: the operator switches it in
 * the core, and security profile `kritis` keeps it on. While it is on and
 * only one person holds the reviewer role, the step names the missing second
 * person instead of answering "not allowed". The server decides every
 * approval again; this page only explains.
 */
import type { ReactNode } from "react";
import { Link } from "react-router";

import { useRead } from "../../../api/queries";
import type { AdminSetup } from "../../../api/types";
import { Card } from "../../../components/Card";
import { Alert, Badge } from "../../../components/Feedback";
import { PageHeader } from "../../../components/PageHeader";
import { Stepper } from "../../../components/Stepper";
import { useI18n } from "../../../i18n";
import { peoplePath } from "../../../lib/documentLinks";
import { QueryView, RequireCapability } from "../shared/ui";

/** The manager's user page; stand-alone, roles are assigned at the identity provider. */
function PeopleLink({ className }: { readonly className?: string }): ReactNode {
  const { t } = useI18n();
  const people = peoplePath();
  if (people === undefined) return t("adminArea.setup.rolesAtProvider");
  return <Link className={className} to={people} reloadDocument>{t("adminArea.setup.userManagement")}</Link>;
}

/** Index of the first step that still needs work (3 = all done). */
export function currentStep(setup: Pick<AdminSetup, "active_connections" | "second_reviewer_missing">): number {
  if (setup.active_connections === 0) return 0;
  return setup.second_reviewer_missing ? 2 : 3;
}

function Steps({ setup }: { readonly setup: AdminSetup }): ReactNode {
  const { t, number } = useI18n();
  const on = setup.four_eyes.value === "on";
  return (
    <div className="stack-lg">
      <Stepper
        label={t("adminArea.setup.title")}
        current={currentStep(setup)}
        steps={[
          { id: "sources", label: t("adminArea.setup.sources.title") },
          { id: "builders", label: t("adminArea.setup.builders.title") },
          { id: "reviewers", label: t("adminArea.setup.reviewers.title") },
        ]}
      />
      <Card title={t("adminArea.setup.sources.title")} description={t("adminArea.setup.sources.intro")} icon="database" level={2}>
        <p>{t("adminArea.setup.sources.count", { count: number(setup.active_connections) })}</p>
        <p>
          <Link className="btn btn--secondary btn--sm" to="/admin/integrations/catalog">{t("adminArea.setup.sources.action")}</Link>
        </p>
      </Card>
      <Card title={t("adminArea.setup.builders.title")} description={t("adminArea.setup.builders.intro")} icon="users" level={2}>
        <p>
          <PeopleLink className="btn btn--secondary btn--sm" />
        </p>
      </Card>
      <Card title={t("adminArea.setup.reviewers.title")} description={t("adminArea.setup.reviewers.intro")} icon="shield-check" level={2}>
        <p className="setup-four-eyes">
          <span>{t("adminArea.setup.reviewers.setting")}</span>{" "}
          <Badge tone={on ? "success" : "neutral"}>{on ? t("adminArea.setup.reviewers.on") : t("adminArea.setup.reviewers.off")}</Badge>
        </p>
        <p className="meta">{t(`adminArea.setup.reviewers.source.${setup.four_eyes.source}`)}</p>
        <p className="meta">{on ? t("adminArea.setup.reviewers.onHint") : t("adminArea.setup.reviewers.offHint")}</p>
        <p>{t("adminArea.setup.reviewers.count", { count: number(setup.reviewers) })}</p>
        <p>{t("adminArea.setup.reviewers.rules")}</p>
        <p>
          <Link className="btn btn--secondary btn--sm" to="/admin/approvals">{t("adminArea.setup.reviewers.rulesAction")}</Link>
        </p>
        {setup.second_reviewer_missing ? (
          <Alert tone="warning" title={t("adminArea.setup.reviewers.missing")} live="polite">
            <p>
              <PeopleLink />
            </p>
          </Alert>
        ) : null}
      </Card>
    </div>
  );
}

function Setup(): ReactNode {
  const { t } = useI18n();
  const setup = useRead("adminSetup", []);
  return (
    <>
      <PageHeader eyebrow={t("nav.sections.admin")} title={t("adminArea.setup.title")} intro={t("adminArea.setup.intro")} />
      <QueryView query={setup}>{(s) => <Steps setup={s} />}</QueryView>
    </>
  );
}

export function SetupPage(): ReactNode {
  const { t } = useI18n();
  return (
    <RequireCapability capability="platformWrite" title={t("adminArea.setup.title")}>
      <Setup />
    </RequireCapability>
  );
}
