/**
 * Administration > Connections ("Verwaltung › Anbindungen", S-03, Ä-28).
 *
 * Every entry of the platform catalog as a connection that can be proposed;
 * the catalog is read every 30 s, so an installed add-on appears here within
 * 60 s and a removed one is marked as no longer present.
 */
import type { ReactNode } from "react";

import { PageHeader } from "../../../components/PageHeader";
import { useI18n } from "../../../i18n";
import { RequireCapability } from "../shared/ui";
import { AvailableSourcesPanel } from "./AvailableSourcesPanel";

export function ConnectionsPage(): ReactNode {
  const { t } = useI18n();
  return (
    <RequireCapability capability="catalogRead" title={t("adminArea.sources.title")}>
      <PageHeader eyebrow={t("nav.sections.admin")} title={t("adminArea.sources.title")} intro={t("adminArea.sources.intro")} />
      <AvailableSourcesPanel />
    </RequireCapability>
  );
}
