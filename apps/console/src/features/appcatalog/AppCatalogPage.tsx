/**
 * Ready-made apps from catalogs (ADR-0116).
 *
 * A card shows what an app is, who made it, its version and what it needs in
 * plain words. "Take over" imports the bundle, pinned by its hash, as a new
 * private draft of the person through the upload checks (ADR-0038); the page
 * then shows the check result and leads to the app, where the person adapts,
 * shares and submits it as usual. Apps the person already took over are named
 * on their card, with a note when the catalog has a newer version; the update
 * itself is applied on the app's page, never on its own.
 *
 * Every catalog says where it comes from and why it is trusted (ADR-0119):
 * shipped with Studio, or signed by its publisher and verified. A catalog
 * whose last fetch failed keeps showing its last verified copy with a note.
 * Cards name the licence and how to reach the vendor.
 */
import { type ReactNode, useState } from "react";
import { Link } from "react-router";

import { useSession } from "../../api/context";
import { useRead, useWrite } from "../../api/queries";
import type { AppCatalog, AppCatalogEntry, CatalogImportResult } from "../../api/types";
import { Button } from "../../components/Button";
import { Alert, Badge, EmptyState, ErrorState, LoadingState } from "../../components/Feedback";
import { SelectField, TextField } from "../../components/Form";
import { Icon, type IconName } from "../../components/Icon";
import { ICON_NODES } from "../../components/icons/lucide";
import { PageHeader } from "../../components/PageHeader";
import { useI18n } from "../../i18n";
import { defaultTeam } from "../builder/simple/create";
import { matches, needsOf } from "./requirements";
import { contactHref, problemKey } from "./trust";

import "./appcatalog.css";

const ALL = "";

function iconOf(name: string | null | undefined): IconName {
  return name != null && name in ICON_NODES ? (name as IconName) : "package";
}

function Result({ result }: { readonly result: CatalogImportResult }): ReactNode {
  const { t } = useI18n();
  const blocked = result.report.blocked;
  const appId = result.app?.id;
  return (
    <Alert tone={blocked ? "warning" : "success"} title={t(blocked ? "appCatalog.result.blocked" : "appCatalog.result.ok", { name: result.app?.name ?? "" })} live="polite">
      <p>{t("appCatalog.result.next")}</p>
      {appId === undefined ? null : (
        <p>
          <Link to={`/apps/${appId}`}>{t("appCatalog.result.open")}</Link>
        </p>
      )}
    </Alert>
  );
}

function AppCard({ catalog, app, team, onDone }: { readonly catalog: AppCatalog; readonly app: AppCatalogEntry; readonly team: string; readonly onDone: (r: CatalogImportResult) => void }): ReactNode {
  const { t } = useI18n();
  const install = useWrite("installCatalogApp", { onSuccess: onDone });
  const needs = needsOf(app.requires);
  const headingId = `catalog-app-${catalog.key}-${app.id}`;
  return (
    <li className="app-catalog-card card" aria-labelledby={headingId}>
      <div className="app-catalog-head">
        <span className="app-catalog-icon" aria-hidden="true">
          <Icon name={iconOf(app.icon)} />
        </span>
        <div>
          <h3 id={headingId}>{app.name}</h3>
          <p className="meta">{t("appCatalog.byVendor", { vendor: app.vendor, version: app.version })}</p>
        </div>
      </div>
      <p>{app.summary}</p>
      {needs.length === 0 ? null : (
        <ul className="app-catalog-needs" aria-label={t("appCatalog.needsLabel", { name: app.name })}>
          {needs.map((need) => (
            <li key={`${need.key}-${JSON.stringify(need.values ?? {})}`}>{t(need.key as never, need.values)}</li>
          ))}
        </ul>
      )}
      <p className="btn-row">
        <Badge tone={app.license === "commercial" ? "warning" : "neutral"}>{t(app.license === "commercial" ? "appCatalog.license.commercial" : "appCatalog.license.included")}</Badge>
        {app.categories.map((c) => (
          <Badge key={c} tone="neutral">
            {c}
          </Badge>
        ))}
      </p>
      {contactHref(app.vendor_contact) === null ? null : (
        <p className="meta">
          {t("appCatalog.license.contact")} <a href={contactHref(app.vendor_contact) ?? undefined} rel="noopener noreferrer" target="_blank">{app.vendor_contact}</a>
        </p>
      )}
      {app.taken_over.map((own) => (
        <p key={own.app_id} className="meta">
          <Link to={`/apps/${own.app_id}`}>{t("appCatalog.takenOver", { name: own.app_name, version: own.version })}</Link>{" "}
          {own.update_available ? <Badge tone="info">{t("appCatalog.updateAvailable")}</Badge> : null}
        </p>
      ))}
      {install.isError ? <ErrorState error={install.error} /> : null}
      <div className="btn-row">
        <Button
          variant="primary"
          busy={install.isPending}
          disabled={team === ""}
          aria-label={t("appCatalog.takeOverFor", { name: app.name })}
          onClick={() => {
            install.mutate([catalog.key, app.id, { team }]);
          }}
        >
          {t("appCatalog.takeOver")}
        </Button>
      </div>
    </li>
  );
}

/** Where a catalog comes from and why it is trusted; a failed last fetch is named, not hidden. */
function Trust({ catalog }: { readonly catalog: AppCatalog }): ReactNode {
  const { t, dateTime } = useI18n();
  const signed = catalog.trust === "signature" && catalog.signed_by != null && catalog.signed_by !== "";
  return (
    <div className="stack-sm">
      <p className="btn-row">
        {catalog.trust === "image" ? <Badge tone="success" icon="shield-check">{t("appCatalog.trust.builtin")}</Badge> : null}
        {signed ? <Badge tone="success" icon="shield-check">{t("appCatalog.trust.signed", { publisher: catalog.signed_by ?? "" })}</Badge> : null}
        {catalog.received_via === "import" ? <Badge tone="neutral">{t("appCatalog.trust.imported")}</Badge> : null}
      </p>
      {catalog.kind === "remote" ? (
        <p className="meta">
          {catalog.url == null ? null : <>{t("appCatalog.trust.from")} <code>{catalog.url}</code> </>}
          {catalog.verified_at == null ? null : t("appCatalog.trust.verifiedAt", { when: dateTime(catalog.verified_at), serial: String(catalog.serial ?? 0) })}
        </p>
      ) : null}
      {catalog.fetch_problem == null ? null : (
        <Alert tone="warning" title={t("appCatalog.trust.lastGood")}>
          <p>{t(problemKey(catalog.fetch_problem))}</p>
        </Alert>
      )}
    </div>
  );
}

function Catalog({ catalog, query, category, team, onDone }: { readonly catalog: AppCatalog; readonly query: string; readonly category: string; readonly team: string; readonly onDone: (r: CatalogImportResult) => void }): ReactNode {
  const { t } = useI18n();
  const headingId = `catalog-${catalog.key}`;
  if (!catalog.available) {
    return (
      <section className="stack" aria-labelledby={headingId}>
        <h2 id={headingId}>{catalog.name}</h2>
        <p className="meta">{t("appCatalog.unavailable")}</p>
        <p className="meta">{t(problemKey(catalog.problem))}</p>
      </section>
    );
  }
  const apps = catalog.apps.filter((a) => matches(a, query) && (category === ALL || a.categories.includes(category)));
  return (
    <section className="stack" aria-labelledby={headingId}>
      <h2 id={headingId}>{catalog.name}</h2>
      <Trust catalog={catalog} />
      {apps.length === 0 ? (
        <p className="meta">{t("appCatalog.noMatch")}</p>
      ) : (
        <ul className="app-catalog-grid">
          {apps.map((app) => (
            <AppCard key={app.id} catalog={catalog} app={app} team={team} onDone={onDone} />
          ))}
        </ul>
      )}
    </section>
  );
}

export function AppCatalogPage(): ReactNode {
  const { t } = useI18n();
  const session = useSession();
  const listing = useRead("appCatalog", []);
  const me = useRead("me", []);
  const options = useRead("manifestOptions", []);
  const team = defaultTeam(options.data, me.data?.groups, session.user.department);
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState(ALL);
  const [result, setResult] = useState<CatalogImportResult | null>(null);
  const catalogs = listing.data?.catalogs ?? [];
  const categories = [...new Set(catalogs.flatMap((c) => c.apps.flatMap((a) => a.categories)))].sort((a, b) => a.localeCompare(b, "de"));
  return (
    <>
      <PageHeader eyebrow={t("nav.sections.build")} title={t("appCatalog.title")} intro={t("appCatalog.intro")} />
      <div className="stack">
        <details className="app-catalog-help">
          <summary>{t("appCatalog.helpToggle")}</summary>
          <p>{t("appCatalog.help")}</p>
        </details>
        <div className="app-catalog-filters">
          <TextField label={t("appCatalog.search")} type="search" value={query} onChange={setQuery} maxLength={120} />
          <SelectField
            label={t("appCatalog.category")}
            value={category}
            options={[{ value: ALL, label: t("appCatalog.allCategories") }, ...categories.map((c) => ({ value: c, label: c }))]}
            onChange={setCategory}
          />
        </div>
        {result === null ? null : <Result result={result} />}
        {listing.isPending ? <LoadingState /> : null}
        {listing.isError ? <ErrorState error={listing.error} onRetry={() => void listing.refetch()} /> : null}
        {listing.data !== undefined && catalogs.length === 0 ? <EmptyState title={t("appCatalog.emptyTitle")}>{t("appCatalog.empty")}</EmptyState> : null}
        {catalogs.map((catalog) => (
          <Catalog key={catalog.key} catalog={catalog} query={query} category={category} team={team} onDone={setResult} />
        ))}
      </div>
    </>
  );
}
