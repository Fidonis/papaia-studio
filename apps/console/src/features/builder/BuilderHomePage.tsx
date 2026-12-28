/**
 * "For developers" (`/build/developers`): continue an app, start from a
 * code template, or work locally with the command line (and manage its
 * sign-ins). Everyone else starts at `/build/new`.
 *
 * The template gallery explains, per template, which permissions it
 * declares, the risk tier it ships with and which qualification is needed
 * to share it beyond oneself, so authors pick a starting point that fits
 * their level instead of discovering the limit at review time.
 */
import type { ReactNode } from "react";
import { Link } from "react-router";

import { useSession } from "../../api/context";
import { useRead } from "../../api/queries";
import { LinkButton } from "../../components/Button";
import { Card } from "../../components/Card";
import { CodeBlock } from "../../components/CodeBlock";
import { Badge, EmptyState, ErrorState, LoadingBlock } from "../../components/Feedback";
import { Icon } from "../../components/Icon";
import { LifecycleBadge, TierBadge } from "../../components/Governance";
import { PageHeader } from "../../components/PageHeader";
import { useI18n } from "../../i18n";
import { builderPath, DRAFTS_PATH } from "../myapps/MyAppsPage";
import { TEMPLATES, type TemplateInfo } from "./templates";
import "./builder.css";

const RECENT = 6;

export function TemplateCard({ template, level }: { readonly template: TemplateInfo; readonly level: number }): ReactNode {
  const { t } = useI18n();
  const name = t(`templates.${template.id}`);
  return (
    <article className="template-card" aria-labelledby={`tpl-${template.id}`}>
      <span className="template-card__icon" aria-hidden="true">
        <Icon name={template.icon} size={20} />
      </span>
      <h3 id={`tpl-${template.id}`} className="template-card__title">
        {name}
      </h3>
      <p className="template-card__text">{t(`gallery.description.${template.id}`)}</p>
      <ul className="template-card__facts" aria-label={t("gallery.factsLabel", { template: name })}>
        <li>
          <TierBadge tier={template.tier} />
        </li>
        {template.permissions.length === 0 ? (
          <li>
            <Badge tone="neutral">{t("gallery.noPermissions")}</Badge>
          </li>
        ) : (
          template.permissions.map((p) => (
            <li key={p}>
              <Badge tone="neutral">{t(`gallery.permission.${p}`)}</Badge>
            </li>
          ))
        )}
      </ul>
      {template.demo === true ? <p className="meta">{t("gallery.demoNote")}</p> : null}
      {template.level > level ? <p className="meta">{t("gallery.levelNote", { level: `Q${String(template.level)}` })}</p> : null}
      <LinkButton to={`/apps/new?template=${encodeURIComponent(template.id)}`} variant="secondary" size="sm" icon="plus" aria-label={t("gallery.useTemplateNamed", { template: name })}>
        {t("gallery.useTemplate")}
      </LinkButton>
    </article>
  );
}

export function RecentApps(): ReactNode {
  const { t, relativeTime } = useI18n();
  // Newest first: the first page used to hold the oldest apps.
  const apps = useRead("myApps", [undefined, undefined, "desc"]);
  if (apps.isPending) return <LoadingBlock lines={3} label={t("common.loading")} />;
  if (apps.isError) return <ErrorState error={apps.error} onRetry={() => void apps.refetch()} />;
  const lastTouched = (app: (typeof apps.data.items)[number]): string => app.last_used_at ?? app.created_at;
  const items = [...apps.data.items].sort((a, b) => Date.parse(lastTouched(b)) - Date.parse(lastTouched(a))).slice(0, RECENT);
  if (items.length === 0) return <EmptyState>{t("gallery.noApps")}</EmptyState>;
  return (
    <ul className="recent-list">
      {items.map((app) => (
        <li key={app.id}>
          <Link to={builderPath(app.id)} className="recent-list__link">
            <span className="recent-list__name">{app.name}</span>
            <span className="meta">{app.last_used_at === null ? t("gallery.createdWhen", { when: relativeTime(app.created_at) }) : t("gallery.usedWhen", { when: relativeTime(app.last_used_at) })}</span>
          </Link>
          <LifecycleBadge state={app.state} />
        </li>
      ))}
    </ul>
  );
}

export function BuilderHomePage(): ReactNode {
  const { t } = useI18n();
  const session = useSession();
  return (
    <>
      <PageHeader
        title={t("gallery.title")}
        intro={t("gallery.intro")}
        breadcrumbs={[{ label: t("simple.start.title"), to: "/build/new" }, { label: t("simple.start.forDevelopers") }]}
        actions={
          <>
            <LinkButton to="/build/new" icon="hammer">
              {t("simple.start.simpleStart")}
            </LinkButton>
            <LinkButton to="/apps/new" variant="primary" icon="file-code">
              {t("gallery.withCode")}
            </LinkButton>
          </>
        }
      />
      <div className="builder-home">
        <Card title={t("gallery.recentTitle")} icon="history" landmark>
          <RecentApps />
          <p>
            <Link to={DRAFTS_PATH}>{t("gallery.allDrafts")}</Link>
          </p>
        </Card>
        <Card title={t("gallery.cliTitle")} description={t("gallery.cliIntro")} icon="square-terminal" landmark>
          <CodeBlock code={["papaia-studio login", "papaia-studio init --template checklist my-list", "papaia-studio dev", "papaia-studio check", "papaia-studio push"].join("\n")} title={t("gallery.cliCommands")} />
          <p>
            <Link to="/device">{t("gallery.cliDevices")}</Link>
          </p>
        </Card>
      </div>
      <section id="templates" aria-labelledby="gallery-templates" className="stack-sm" data-tour="template-gallery">
        <h2 id="gallery-templates">{t("gallery.templatesTitle")}</h2>
        <p className="meta">{t("gallery.templateIntro")}</p>
        <ul className="template-grid">
          {TEMPLATES.map((template) => (
            <li key={template.id}>
              <TemplateCard template={template} level={session.user.qualification} />
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}
