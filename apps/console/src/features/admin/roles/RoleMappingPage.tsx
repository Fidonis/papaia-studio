/**
 * "Rollen-Zuordnung": which role or group of the identity provider leads to
 * which right in Studio, read from the running configuration (usability
 * review 0.4.0). Studio has no user administration; roles are assigned at the
 * identity provider or in the manager. This page only shows:
 *
 * - how the gateway reads the sign-in token (`GET /gw/v1/admin/role-mapping`:
 *   claim names, qualification source, platform role names it translates);
 * - the group mappings and the holders per Studio role (`GET /admin/rbac`).
 */
import type { ReactNode } from "react";

import { useRead } from "../../../api/queries";
import type { RbacOverview } from "../../../api/types";
import type { RoleMappingInfo } from "../../../api/gateway";
import { Card, DescriptionList } from "../../../components/Card";
import { type Column, DataTable } from "../../../components/DataTable";
import { Badge } from "../../../components/Feedback";
import { PageHeader } from "../../../components/PageHeader";
import { useI18n } from "../../../i18n";
import { QueryView, RequireCapability } from "../shared/ui";

type RoleRow = RbacOverview["roles"][number];
type MappingRow = RbacOverview["mappings"][number];
type Translation = RoleMappingInfo["translations"][number];

function TokenReading({ info }: { readonly info: RoleMappingInfo }): ReactNode {
  const { t } = useI18n();
  const level = info.qualification_group === null
    ? t("adminArea.roleMapping.levelClaim", { claim: info.claims.qualification })
    : t("adminArea.roleMapping.levelGroup", { pattern: info.qualification_group });
  return (
    <Card title={t("adminArea.roleMapping.tokenTitle")} level={2}>
      <DescriptionList
        items={[
          { term: t("adminArea.roleMapping.rolesClaim"), value: <code>{info.claims.roles}</code> },
          { term: t("adminArea.roleMapping.groupsClaim"), value: <code>{info.claims.groups}</code> },
          { term: t("adminArea.roleMapping.level"), value: level },
        ]}
      />
    </Card>
  );
}

function Translations({ items }: { readonly items: readonly Translation[] }): ReactNode {
  const { t, label } = useI18n();
  const columns: Column<Translation>[] = [
    { id: "idp", header: t("adminArea.roleMapping.idpRole"), rowHeader: true, cell: (r) => <code>{r.idp_role}</code> },
    { id: "studio", header: t("adminArea.roleMapping.studioRoles"), cell: (r) => r.studio_roles.map((role) => label("adminArea.roles", role)).join(", ") },
  ];
  return <DataTable caption={t("adminArea.roleMapping.translationsTitle")} showCaption columns={columns} rows={items} getRowId={(r) => r.idp_role} density="compact" emptyText={t("adminArea.roleMapping.noTranslations")} />;
}

function Roles({ roles }: { readonly roles: readonly RoleRow[] }): ReactNode {
  const { t, label } = useI18n();
  const columns: Column<RoleRow>[] = [
    { id: "claim", header: t("adminArea.roleMapping.claimValue"), rowHeader: true, sortValue: (r) => r.role, cell: (r) => <code>{r.role}</code> },
    { id: "name", header: t("adminArea.roleMapping.name"), cell: (r) => label("adminArea.roles", r.role) },
    { id: "opens", header: t("adminArea.roleMapping.opens"), cell: (r) => label("adminArea.roleMapping.opensBy", r.role) },
    { id: "via", header: t("adminArea.roleMapping.via"), cell: (r) => (r.via_mappings.length === 0 ? "–" : r.via_mappings.join(", ")) },
    { id: "holders", header: t("adminArea.roleMapping.holders"), numeric: true, align: "end", sortValue: (r) => r.holders, cell: (r) => String(r.holders) },
  ];
  return <DataTable caption={t("adminArea.roleMapping.rolesTitle")} showCaption columns={columns} rows={roles} getRowId={(r) => r.role} defaultSort={{ column: "claim", direction: "asc" }} />;
}

function Mappings({ mappings }: { readonly mappings: readonly MappingRow[] }): ReactNode {
  const { t, label } = useI18n();
  const columns: Column<MappingRow>[] = [
    { id: "name", header: t("adminArea.roleMapping.name"), rowHeader: true, cell: (m) => <code>{m.name}</code> },
    { id: "groups", header: t("adminArea.roleMapping.idpGroups"), cell: (m) => m.idp_groups.join(", ") },
    { id: "roles", header: t("adminArea.roleMapping.studioRoles"), cell: (m) => (m.roles.length === 0 ? "–" : m.roles.map((role) => label("adminArea.roles", role)).join(", ")) },
    { id: "level", header: t("adminArea.roleMapping.level"), cell: (m) => m.qualification ?? "–" },
  ];
  return <DataTable caption={t("adminArea.roleMapping.mappingsTitle")} showCaption columns={columns} rows={mappings} getRowId={(m) => m.name} density="compact" emptyText={t("adminArea.roleMapping.noMappings")} />;
}

function RoleMapping(): ReactNode {
  const { t } = useI18n();
  const info = useRead("roleMapping", []);
  const rbac = useRead("rbacOverview", []);
  return (
    <>
      <PageHeader eyebrow={t("nav.sections.admin")} title={t("adminArea.roleMapping.title")} intro={t("adminArea.roleMapping.intro")} />
      <p className="row">
        <Badge tone="neutral" icon="lock">{t("adminArea.roleMapping.readOnly")}</Badge>
        <span className="meta">{t("adminArea.roleMapping.whereToChange")}</span>
      </p>
      <div className="stack-lg">
        <QueryView query={info}>
          {(data) => (
            <>
              <TokenReading info={data} />
              <Translations items={data.translations} />
            </>
          )}
        </QueryView>
        <QueryView query={rbac}>
          {(data) => (
            <>
              <Roles roles={data.roles} />
              <Mappings mappings={data.mappings} />
            </>
          )}
        </QueryView>
      </div>
    </>
  );
}

export function RoleMappingPage(): ReactNode {
  const { t } = useI18n();
  return (
    <RequireCapability capability="adminRead" title={t("adminArea.roleMapping.title")}>
      <RoleMapping />
    </RequireCapability>
  );
}
