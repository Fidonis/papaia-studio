/**
 * "Meine Aufgaben": everything that waits for the person, from every module
 * (ADR-0066, PLT-81).
 *
 * The gateway merges Studio's, Flow's and Data's tasks with the platform
 * kit's collector and answers one list and one count (`GET /gw/v1/me/tasks`);
 * Flow's console and the personal area show the same list and the same number.
 * The console only renders it: a module that does not answer is named in the
 * collector's hint line, and no older list is shown in its place.
 *
 * The page never decides anything. Studio's items link to the page where the
 * facts are shown and a reason is recorded; a Flow step served by a Studio app
 * opens at `/tasks/:taskId`; a task of another module opens in that module's
 * interface in a new tab (`https:` only), or names the module when the
 * platform catalog gives no address for it. A build request (RE-77) is acted
 * on in the Manager, where roles are assigned.
 */
import { classes } from "@papaia/kit";
import type { ReactNode } from "react";
import { Link } from "react-router";

import type { TaskList, TaskListItem } from "../../api/contract02";
import { useRead } from "../../api/queries";
import { slaStateOf } from "../../api/types";
import { Card } from "../../components/Card";
import { LinkButton } from "../../components/Button";
import { Alert, Badge, EmptyView } from "../../components/Feedback";
import { SlaBadge, TierBadge } from "../../components/Governance";
import { Icon } from "../../components/Icon";
import { PageHeader } from "../../components/PageHeader";
import { useI18n } from "../../i18n";
import { QueryView } from "../admin/shared/ui";
import { cameFrom } from "../runner/wayBack";
import "./inbox.css";

type Kind =
  | "review"
  | "deputy_review"
  | "kill_confirmation"
  | "policy_change"
  | "config_change"
  | "branding_change"
  | "catalog_change"
  | "tool_change"
  | "privacy_request"
  | "app_view"
  | "assigned_entry"
  | "build_request"
  | "integration_request"
  | "approval_unreachable"
  | "run_approval"
  | "run_form"
  | "run_review"
  | "run_reauth"
  | "release_slot"
  | "studio_app"
  | "task";

const KINDS: readonly Kind[] = [
  "review",
  "deputy_review",
  "kill_confirmation",
  "policy_change",
  "config_change",
  "branding_change",
  "catalog_change",
  "tool_change",
  "privacy_request",
  "app_view",
  "assigned_entry",
  "build_request",
  "integration_request",
  "approval_unreachable",
  "run_approval",
  "run_form",
  "run_review",
  "run_reauth",
  "release_slot",
  "studio_app",
];

/** The kind the console has a word for; any other is a plain task. */
export function kindOf(value: string): Kind {
  return (KINDS as readonly string[]).includes(value) ? (value as Kind) : "task";
}

/** The item's title in the console language, falling back to the other one. */
export function titleIn(title: { readonly de?: string; readonly en?: string }, locale: string): string {
  const preferred = locale === "en" ? title.en : title.de;
  return preferred ?? title.en ?? title.de ?? "";
}

/** The address of a task in another module's interface, or `null` unless it is `https:`. */
export function moduleLink(url: string): string | null {
  try {
    return new URL(url).protocol === "https:" ? url : null;
  } catch {
    return null;
  }
}

/** The address of the Manager's role page, or `null` unless it is `https:`. */
export function managerLink(url: string | null | undefined): string | null {
  if (url === null || url === undefined) return null;
  try {
    return new URL(url).protocol === "https:" ? url : null;
  } catch {
    return null;
  }
}

/** Title and the link to the Manager's role page, where a build request is acted on (new tab). */
function ManagerRolesLink({ title }: { readonly title: string }): ReactNode {
  const { t } = useI18n();
  const query = useRead("managerRoles", []);
  const href = managerLink(query.data?.roles_url);
  return (
    <span className="inbox-item__title">
      <span>{title}</span>
      {href === null ? null : (
        <>
          {" · "}
          <a href={href} target="_blank" rel="noopener noreferrer">
            {t("inbox.assignRoles")} <Icon name="external-link" size={14} />
            <span className={classes.srOnly}>{t("inbox.opensNewTab")}</span>
          </a>
        </>
      )}
    </span>
  );
}

/** The due date, else since when the item waits. */
export function Due({ due, created }: { readonly due: string | null; readonly created: string | null }): ReactNode {
  const { t, date } = useI18n();
  if (due !== null) return <SlaBadge state={slaStateOf(due)} due={due} />;
  return <span className="meta">{created === null ? t("inbox.noDue") : t("inbox.since", { date: date(created) })}</span>;
}

function TaskRow({ source, kind, title, subject, folder, tier, due, created, link }: {
  readonly source: string;
  readonly kind: Kind;
  readonly title: string;
  readonly subject: string | null;
  readonly folder: string | null;
  readonly tier: string | null;
  readonly due: string | null;
  readonly created: string | null;
  readonly link: ReactNode;
}): ReactNode {
  const { t } = useI18n();
  const facts = [subject, folder].filter((v): v is string => v !== null && v !== "" && !title.includes(v));
  return (
    <li className="inbox-item">
      <div className="inbox-item__main">
        <span className="inbox-item__kind">
          <Badge tone="neutral">
            <span className={classes.srOnly}>{t("inbox.from")} </span>
            {source}
          </Badge>
          <Badge tone="info">{t(`inbox.kinds.${kind}`)}</Badge>
          {tier === null ? null : <TierBadge tier={tier} compact />}
        </span>
        {link}
        {facts.length === 0 ? null : <span className="meta">{facts.join(" · ")}</span>}
      </div>
      <div className="inbox-item__due">
        <Due due={due} created={created} />
      </div>
    </li>
  );
}

/** Name of the module the item comes from, in the console language. */
export function sourceIn(item: Pick<TaskListItem, "source_label" | "source_labels">, locale: string): string {
  return (locale === "en" ? item.source_labels?.en : item.source_labels?.de) ?? item.source_label;
}

/** Where the item opens: a console page, the Manager, another module, or only its name. */
export function TaskLink({ item, title, from = "tasks" }: { readonly item: TaskListItem; readonly title: string; readonly from?: "overview" | "tasks" }): ReactNode {
  const { t, locale } = useI18n();
  const link = item.link;
  if (link?.kind === "studio") {
    return <Link to={link.path} state={cameFrom(from)} className="inbox-item__title">{title}</Link>;
  }
  if (link?.kind === "manager") return <ManagerRolesLink title={title} />;
  const href = link?.kind === "module" ? moduleLink(link.url) : null;
  if (href === null) {
    // No address of the module is known: say where the task is done (STU-22-A3).
    return (
      <span className="inbox-item__title">
        <span>{title}</span>
        <span className="meta"> · {t("inbox.doneIn", { module: sourceIn(item, locale) })}</span>
      </span>
    );
  }
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" className="inbox-item__title">
      {title} <Icon name="external-link" size={14} />{" "}
      <span className={classes.srOnly}>{t("inbox.opensIn", { module: sourceIn(item, locale) })}</span>
    </a>
  );
}

/** The collector's hint lines in the console language, one per module that did not answer. */
export function hintsIn(list: Pick<TaskList, "hints">, locale: string): readonly string[] {
  return locale === "en" ? list.hints.en : list.hints.de;
}

function TaskListView({ data }: { readonly data: TaskList }): ReactNode {
  const { t, locale } = useI18n();
  const hints = hintsIn(data, locale);
  return (
    <>
      {hints.map((hint) => (
        <Alert key={hint} tone="warning" live="polite">{hint}</Alert>
      ))}
      {data.tasks.length === 0 ? (
        <EmptyView
          sentence={t("inbox.emptyHint")}
          action={
            <LinkButton to="/catalog" variant="secondary">
              {t("empty.tasksAction")}
            </LinkButton>
          }
        />
      ) : (
        <ul className="inbox-list">
          {data.tasks.map((item) => {
            const title = titleIn(item.title, locale);
            return (
              <TaskRow
                key={`${item.source}/${item.id}`}
                source={sourceIn(item, locale)}
                kind={kindOf(item.kind)}
                title={title}
                subject={item.subject}
                folder={item.folder}
                tier={item.risk_level}
                due={item.due_at}
                created={item.created_at}
                link={<TaskLink item={item} title={title} />}
              />
            );
          })}
        </ul>
      )}
    </>
  );
}

export function InboxPage(): ReactNode {
  const { t } = useI18n();
  const query = useRead("myTasks", []);
  return (
    <>
      <PageHeader title={t("inbox.title")} intro={t("inbox.intro")} />
      <div className="inbox">
        <Card
          title={t("inbox.listTitle")}
          {...(query.data === undefined ? {} : { description: t("inbox.count", { count: query.data.count }) })}
          landmark
        >
          <QueryView query={query}>
            {(data) => <TaskListView data={data} />}
          </QueryView>
        </Card>
      </div>
    </>
  );
}
