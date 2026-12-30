/**
 * "Security & data protection" of one app: the security sheet the control
 * plane generates from the manifest of the current release and the platform's
 * settings (`GET /apps/{id}/security-sheet`). Nothing on this page is written
 * by hand.
 *
 * The server decides the view: people who may open the app get the short user
 * view (only the tables a grant gives them, channels without targets,
 * approvals without names); owners, reviewers and administrators get the full
 * view. The page prints as a plain document (records of processing, a DPIA
 * attachment or an auditor) and the full view saves as a JSON file.
 */
import type { ReactNode } from "react";
import { useParams } from "react-router";

import { useRead } from "../../api/queries";
import type { SecuritySheet } from "../../api/types";
import { Button } from "../../components/Button";
import { DataSheetTables } from "../../components/DataSheetTables";
import {
  EmptyState,
  ErrorState,
  LoadingBlock,
} from "../../components/Feedback";
import { DataClassBadge } from "../../components/Governance";
import { PageHeader } from "../../components/PageHeader";
import { useI18n } from "../../i18n";
import "./security.css";

/** Groups of permitted file types the gateway reports (ADR-0117). */
const FILE_KINDS = ["pdf", "image", "text", "office"] as const;
type FileKind = (typeof FILE_KINDS)[number];

type Model = SecuritySheet["models"][number];

function download(sheet: SecuritySheet): void {
  const blob = new Blob([`${JSON.stringify(sheet, null, 2)}\n`], {
    type: "application/json",
  });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `security-sheet-${sheet.app_id}-v${String(sheet.release_number)}.json`;
  a.click();
  URL.revokeObjectURL(url);
}

function ModelRow({ model }: { readonly model: Model }): ReactNode {
  const { t, label } = useI18n();
  const locations = model.locations ?? [];
  const where =
    locations.length === 0 || model.max_class == null
      ? t("review.modelUnknown", { alias: model.alias })
      : t("review.modelLine", {
          alias: model.alias,
          where: locations
            .map((location, i) => {
              const host = model.hosts?.[i];
              return host === undefined || host === ""
                ? label("llmLocation", location)
                : t("review.modelWhere", {
                    location: label("llmLocation", location),
                    host,
                  });
            })
            .join(" / "),
          class: label("dataClass", model.max_class),
        });
  return (
    <li>
      {where} ·{" "}
      {model.with_data
        ? t("securitySheet.modelWithData")
        : t("securitySheet.modelWithoutData")}
    </li>
  );
}

function Section({
  id,
  title,
  children,
}: {
  readonly id: string;
  readonly title: string;
  readonly children: ReactNode;
}): ReactNode {
  return (
    <section
      aria-labelledby={`sheet-${id}`}
      className="card stack-sm security-sheet__section"
    >
      <h2 id={`sheet-${id}`}>{title}</h2>
      {children}
    </section>
  );
}

export function SecuritySheetView({
  sheet,
}: {
  readonly sheet: SecuritySheet;
}): ReactNode {
  const { t, tp, label, dateTime } = useI18n();
  const full = sheet.view === "full";
  return (
    <div className="stack security-sheet">
      <p>
        {t("securitySheet.intro", {
          app: sheet.app_name,
          version: sheet.release_number,
        })}
      </p>
      <p className="meta">
        {full ? t("securitySheet.fullNote") : t("securitySheet.userNote")}{" "}
        {t("securitySheet.generated", { when: dateTime(sheet.generated_at) })}
      </p>

      <Section id="purpose" title={t("securitySheet.purposeTitle")}>
        <p>{sheet.purpose ?? t("securitySheet.purposeMissing")}</p>
      </Section>

      <Section id="data" title={t("securitySheet.dataTitle")}>
        <dl className="dl">
          <div className="dl__row">
            <dt>{t("securitySheet.dataClass")}</dt>
            <dd>
              <DataClassBadge value={sheet.data_class} />
            </dd>
          </div>
        </dl>
        <p>
          {sheet.personal_data
            ? t("securitySheet.personalYes")
            : t("securitySheet.personalNo")}
        </p>
        <h3>{t("securitySheet.tablesTitle")}</h3>
        {!full && sheet.data_sheet.tables.length === 0 ? (
          <p className="meta">{t("securitySheet.tablesNoneForYou")}</p>
        ) : (
          <DataSheetTables sheet={sheet.data_sheet} tableHeading="h4" />
        )}
      </Section>

      <Section id="users" title={t("securitySheet.usersTitle")}>
        <dl className="dl">
          <div className="dl__row">
            <dt>{t("securitySheet.reach")}</dt>
            <dd>{label("reach", sheet.reach)}</dd>
          </div>
          {sheet.groups === undefined || sheet.groups.length === 0 ? null : (
            <div className="dl__row">
              <dt>{t("securitySheet.groups")}</dt>
              <dd>{sheet.groups.join(", ")}</dd>
            </div>
          )}
        </dl>
      </Section>

      <Section id="models" title={t("securitySheet.modelsTitle")}>
        {sheet.models.length === 0 ? (
          <p>{t("securitySheet.modelsNone")}</p>
        ) : (
          <ul className="desk-models">
            {sheet.models.map((m) => (
              <ModelRow key={m.alias} model={m} />
            ))}
          </ul>
        )}
        {/* About the models only: channels to the outside follow under "Weitergabe". */}
        {sheet.models.length === 0 ? null : (
          <p>
            {sheet.data_leaves_infrastructure
              ? t("securitySheet.leaves")
              : t("securitySheet.staysInside")}
          </p>
        )}
      </Section>

      <Section id="outside" title={t("securitySheet.outsideTitle")}>
        {sheet.egress.length === 0 ? (
          <p>{t("securitySheet.outsideNone")}</p>
        ) : (
          <ul className="desk-models">
            {sheet.egress.map((e) => (
              <li key={e.channel}>
                {t("securitySheet.egressCount", {
                  what: t(`securitySheet.egress.${e.channel}`),
                  count: e.count,
                })}
                {e.targets === undefined || e.targets.length === 0 ? null : (
                  <span className="meta">
                    {" "}
                    ·{" "}
                    {t("securitySheet.targets", {
                      targets: e.targets.join(", "),
                    })}
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}
        <h3>{t("securitySheet.sourcesTitle")}</h3>
        {sheet.connector_count === 0 ? (
          <p>{t("securitySheet.sourcesNone")}</p>
        ) : (sheet.connectors ?? []).length === 0 ? (
          <p>{tp("securitySheet.sourcesCount", sheet.connector_count)}</p>
        ) : (
          <ul className="desk-models">
            {(sheet.connectors ?? []).map((c) => (
              <li key={c}>
                <code>{c}</code>
              </li>
            ))}
          </ul>
        )}
        <h3>{t("securitySheet.exportsTitle")}</h3>
        <p>
          {sheet.exports.length === 0
            ? t("securitySheet.exportsNone")
            : sheet.exports.map((f) => f.toUpperCase()).join(", ")}
        </p>
      </Section>

      <Section id="runs" title={t("securitySheet.runsTitle")}>
        <p>{t("securitySheet.runsText")}</p>
        <h3>{t("securitySheet.deviceTitle")}</h3>
        <p>
          {sheet.offline_tables.length === 0
            ? t("securitySheet.deviceNone")
            : t("securitySheet.deviceOffline", {
                tables: sheet.offline_tables.join(", "),
              })}
        </p>
        {sheet.media.length === 0 ? null : (
          <p>{t("securitySheet.deviceMedia")}</p>
        )}
      </Section>

      {sheet.files == null ? null : (
        <Section id="files" title={t("securitySheet.filesTitle")}>
          <p>{t("securitySheet.filesIntro")}</p>
          <dl className="dl">
            <div className="dl__row">
              <dt>{t("securitySheet.filesClass")}</dt>
              <dd>
                <DataClassBadge value={sheet.files.data_class} />
              </dd>
            </div>
            <div className="dl__row">
              <dt>{t("securitySheet.filesKinds")}</dt>
              <dd>
                {(sheet.files.kinds ?? []).length === 0
                  ? t("securitySheet.filesUnknown")
                  : (sheet.files.kinds ?? [])
                      .filter((kind): kind is FileKind =>
                        FILE_KINDS.includes(kind as FileKind),
                      )
                      .map((kind) => t(`securitySheet.fileKind.${kind}`))
                      .join(", ")}
              </dd>
            </div>
            <div className="dl__row">
              <dt>{t("securitySheet.filesMax")}</dt>
              <dd>
                {sheet.files.max_bytes == null
                  ? t("securitySheet.filesUnknown")
                  : t("securitySheet.filesMegabytes", {
                      size: Math.round(sheet.files.max_bytes / (1024 * 1024)),
                    })}
              </dd>
            </div>
            <div className="dl__row">
              <dt>{t("securitySheet.filesScanner")}</dt>
              <dd>
                {t(`securitySheet.scanner.${sheet.files.scanner ?? "unknown"}`)}
                {sheet.files.scanner_required === true
                  ? ` ${t("securitySheet.scannerRequired")}`
                  : ""}
              </dd>
            </div>
            <div className="dl__row">
              <dt>{t("securitySheet.filesRetention")}</dt>
              <dd>
                {sheet.files.retention_days == null
                  ? t("securitySheet.filesKeptWithEntry")
                  : tp("securitySheet.filesDays", sheet.files.retention_days)}
              </dd>
            </div>
          </dl>
        </Section>
      )}

      <Section id="approvals" title={t("securitySheet.approvalsTitle")}>
        {sheet.approvals.length === 0 ? (
          <p>{t("securitySheet.approvalsNone")}</p>
        ) : (
          <ul className="desk-models">
            {sheet.approvals.map((a, i) => (
              <li key={`${String(a.release_number)}-${a.role}-${String(i)}`}>
                {t("securitySheet.approvalLine", {
                  version: a.release_number,
                  when: dateTime(a.decided_at),
                  role: label("approver", a.role),
                })}
                {a.approver == null ? null : (
                  <> {t("securitySheet.approvalBy", { name: a.approver })}</>
                )}
                {a.self_approval === true ? (
                  <span className="meta">
                    {" "}
                    · {t("securitySheet.selfApproval")}
                  </span>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </Section>
    </div>
  );
}

export function SecuritySheetPage(): ReactNode {
  const { appId = "" } = useParams();
  const { t } = useI18n();
  const sheet = useRead("appSecuritySheet", [appId], { retry: false });
  if (sheet.isPending) return <LoadingBlock />;
  if (sheet.isError) {
    return sheet.error.status === 404 ? (
      <>
        <PageHeader title={t("securitySheet.title")} />
        <EmptyState title={t("securitySheet.noVersion")} />
      </>
    ) : (
      <ErrorState error={sheet.error} onRetry={() => void sheet.refetch()} />
    );
  }
  const data = sheet.data;
  return (
    <>
      <PageHeader
        title={t("securitySheet.titleNamed", { app: data.app_name })}
        actions={
          <span className="btn-row security-sheet__actions">
            <Button
              icon="file-text"
              onClick={() => {
                window.print();
              }}
            >
              {t("securitySheet.print")}
            </Button>
            {data.view === "full" ? (
              <Button
                icon="download"
                onClick={() => {
                  download(data);
                }}
              >
                {t("securitySheet.download")}
              </Button>
            ) : null}
          </span>
        }
      />
      <SecuritySheetView sheet={data} />
    </>
  );
}
