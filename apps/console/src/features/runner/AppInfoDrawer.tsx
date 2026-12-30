/**
 * "App information" next to a running app: who is accountable, what the app
 * may do with which data, which of its functions are unavailable to this
 * person and why, and how the platform keeps the app's data inside the
 * platform.
 *
 * Everything shown comes from the signed launch descriptor the control plane
 * computed for this person with the same policy evaluation the gateway
 * enforces (ADR-0023). Denied items carry no resource name (spec §5.3). The
 * panel offers "request access" for denied items: it files a problem report
 * of category `access` with the app's owners, which carries no app data.
 */
import type { ReactNode } from "react";
import { Link } from "react-router";

import { asReleaseStatus, auditRelevanceOf, identityOf } from "../../api/contract02";
import type { AppLaunch, DataAccessItem } from "../../api/types";
import { Button } from "../../components/Button";
import { DescriptionList } from "../../components/Card";
import { Drawer } from "../../components/Dialog";
import { Alert, Badge } from "../../components/Feedback";
import { Icon } from "../../components/Icon";
import { AppStatusBadge, DataClassBadge, PlatformIdentityBadge } from "../../components/Governance";
import { useI18n } from "../../i18n";
import { whyPath } from "../explainer/reasons";
import { readableResource } from "./dataAccess";
import { needsLlmNotice } from "./FrameBar";

export interface AppInfoDrawerProps {
  readonly open: boolean;
  readonly launch: AppLaunch;
  readonly onClose: () => void;
  readonly onRequestAccess: () => void;
  readonly onReportProblem: () => void;
}

function AccessRow({ item }: { readonly item: DataAccessItem }): ReactNode {
  const tr = useI18n();
  const { t, label } = tr;
  const named = item.granted && item.label !== null ? item.label : null;
  const what = named === null ? t("runner.access.unnamed") : item.kind === "media" ? label("frameUi.recordings", named) : readableResource(item.kind, named);
  return (
    <li className="access-row">
      <span className="access-row__head">
        <Badge tone={item.granted ? (item.outcome === "granted_with_constraints" ? "info" : "success") : "warning"} dot>
          {t(`frameUi.outcome.${item.outcome}`)}
        </Badge>
        <span className="access-row__what">
          {label("frameUi.kind", item.kind, { label: what })}
          {item.access === null ? null : <span className="meta"> · {t(`access.${item.access}`)}</span>}
        </span>
        <DataClassBadge value={item.data_class} />
        {item.granted && identityOf(item) === "platform" ? <PlatformIdentityBadge /> : null}
      </span>
      {item.granted && identityOf(item) === "platform" ? <span className="access-row__why">{t("runner.dataAccess.platformIdentity")}</span> : null}
      {item.granted ? null : (
        <span className="access-row__why">
          {tr.core(item.message_key)}{" "}
          <Link to={whyPath(item.reason_code)}>{t("frameUi.whyLink")}</Link>
        </span>
      )}
    </li>
  );
}

export function AppInfoDrawer({ open, launch, onClose, onRequestAccess, onReportProblem }: AppInfoDrawerProps): ReactNode {
  const { t, label, dateTime } = useI18n();
  const denied = launch.data_access.filter((i) => !i.granted);
  const granted = launch.data_access.filter((i) => i.granted);
  return (
    <Drawer
      open={open}
      onClose={onClose}
      title={t("frameUi.infoTitle", { app: launch.name })}
      description={t("frameUi.infoIntro")}
      size="lg"
      footer={
        <Button icon="flag" onClick={onReportProblem}>
          {t("runner.reportProblem")}
        </Button>
      }
    >
      <div className="stack">
        <DescriptionList
          items={[
            { term: t("browse.owner"), value: launch.owner?.display_name ?? t("browse.noOwner") },
            { term: t("browse.team"), value: launch.team ?? "–" },
            { term: t("frameUi.reviewStatus"), value: <AppStatusBadge status={launch.status} /> },
            { term: t("browse.version"), value: t("frameUi.version", { version: launch.release_number }) },
            { term: t("browse.criticality"), value: launch.criticality === null ? "–" : label("criticality", launch.criticality) },
            { term: t("frameUi.ceiling"), value: <DataClassBadge value={launch.session_label_ceiling} /> },
          ]}
        />
        <p className="meta">{label("browse.statusMeaning", asReleaseStatus(launch.status))}</p>
        {auditRelevanceOf(launch).relevant ? (
          <p className="meta">
            <Icon name="clipboard-check" /> {t(auditRelevanceOf(launch).forced ? "myApps.auditRelevant.forcedLine" : "myApps.auditRelevant.line")}
          </p>
        ) : null}

        {needsLlmNotice(launch) ? (
          <Alert tone="info" title={t("frameUi.llmTitle")}>
            <p>{t("frameUi.llmText")}</p>
          </Alert>
        ) : null}

        <section aria-labelledby="info-access" className="stack-sm">
          <h3 id="info-access">{t("frameUi.accessTitle")}</h3>
          {launch.data_access.length === 0 ? (
            <p>{t("runner.access.none")}</p>
          ) : (
            <ul className="access-list">
              {[...granted, ...denied].map((item, index) => (
                <AccessRow key={`${item.kind}-${item.scope ?? "hidden"}-${String(index)}`} item={item} />
              ))}
            </ul>
          )}
          {denied.length > 0 ? (
            <Alert
              tone="warning"
              title={t("frameUi.limitedTitle", { count: denied.length })}
              actions={
                <Button size="sm" variant="primary" icon="key-round" onClick={onRequestAccess}>
                  {t("frameUi.requestAccess")}
                </Button>
              }
            >
              <p>{t("frameUi.limitedText")}</p>
            </Alert>
          ) : null}
        </section>

        <section aria-labelledby="info-protection" className="stack-sm">
          <h3 id="info-protection">{t("frameUi.protectionTitle")}</h3>
          <ul className="protection-list">
            <li>
              <Icon name="shield-check" />
              <span>{t("frameUi.protection.network")}</span>
            </li>
            <li>
              <Icon name="lock" />
              <span>{t("frameUi.protection.storage")}</span>
            </li>
            <li>
              <Icon name="scale" />
              <span>{t("frameUi.protection.rights")}</span>
            </li>
            <li>
              <Icon name="external-link" />
              <span>
                {launch.link_policy.allow_unlisted
                  ? t("frameUi.protection.linksOpen")
                  : launch.link_policy.allow_hosts.length === 0
                    ? t("frameUi.protection.linksNone")
                    : t("frameUi.protection.linksListed", { count: launch.link_policy.allow_hosts.length })}
              </span>
            </li>
            <li>
              <Icon name="download" />
              <span>{t("frameUi.protection.exports")}</span>
            </li>
          </ul>
          <p className="meta">{t("frameUi.descriptorValid", { until: dateTime(launch.expires_at) })}</p>
        </section>
        <p>
          <Link to={`/apps/${encodeURIComponent(launch.app_id)}/security`}>
            <Icon name="shield-check" /> {t("securitySheet.menu")}
          </Link>
        </p>
        <p>
          <Link to="/about/manager-visibility">{t("frameUi.privacyLink")}</Link>
        </p>
      </div>
    </Drawer>
  );
}
