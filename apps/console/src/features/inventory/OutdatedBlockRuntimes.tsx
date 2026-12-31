/**
 * Apps whose draft or running release has older blocks (ADR-0119), for the
 * inventory. Shown only when there are such apps; the owners bring the
 * current blocks in on the app's page.
 */
import type { ReactNode } from "react";
import { Link } from "react-router";

import { useRead } from "../../api/queries";
import type { BlockRuntimeState } from "../../api/types";
import { Badge } from "../../components/Feedback";
import { useI18n } from "../../i18n";

function StatusBadge({ state }: { readonly state: BlockRuntimeState | null | undefined }): ReactNode {
  const { t } = useI18n();
  if (state == null) return t("blockRuntime.inventory.none");
  const tone = state.status === "outdated" ? "warning" : state.status === "unknown" ? "danger" : "success";
  return <Badge tone={tone}>{t(`blockRuntime.inventory.status.${state.status}`)}</Badge>;
}

export function OutdatedBlockRuntimes(): ReactNode {
  const { t } = useI18n();
  const query = useRead("outdatedBlockRuntimes", [], { retry: false });
  const data = query.data;
  if (data === undefined || data.apps.length === 0) return null;
  return (
    <section className="card stack-sm" aria-labelledby="outdated-block-runtimes">
      <h2 id="outdated-block-runtimes">{t("blockRuntime.inventory.title")}</h2>
      <p className="meta">{t("blockRuntime.inventory.intro", { version: data.current_version, build: data.current_build })}</p>
      <table className="table">
        <caption className="pk-sr-only">{t("blockRuntime.inventory.title")}</caption>
        <thead>
          <tr>
            <th scope="col">{t("blockRuntime.inventory.app")}</th>
            <th scope="col">{t("blockRuntime.inventory.team")}</th>
            <th scope="col">{t("blockRuntime.inventory.draft")}</th>
            <th scope="col">{t("blockRuntime.inventory.release")}</th>
          </tr>
        </thead>
        <tbody>
          {data.apps.map((row) => (
            <tr key={row.app_id}>
              <td>
                <Link to={`/inventory/${row.app_id}`}>{row.name}</Link>
              </td>
              <td>{row.team}</td>
              <td>
                <StatusBadge state={row.draft} />
              </td>
              <td>
                <StatusBadge state={row.release} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
