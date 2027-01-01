/**
 * The blocks (block runtime) of an app compared with the current ones (ADR-0119).
 *
 * An app keeps the copy of the runtime it was built with. When its draft or its
 * running release has an earlier vetted copy, the app's page says so with the
 * change lines, and the owners bring the current copy in with one button: it
 * becomes one commit on the draft, the checks run again and the result is
 * shown here. Nothing goes live on its own; the released version keeps running
 * until a new release is approved. Apps with the current runtime, or none,
 * show nothing.
 */
import type { ReactNode } from "react";
import { Link } from "react-router";

import { useRead, useWrite } from "../../api/queries";
import type { BlockRuntime } from "../../api/types";
import { Button } from "../../components/Button";
import { Badge, ErrorState } from "../../components/Feedback";
import { useI18n } from "../../i18n";

export interface BlockRuntimeProps {
  readonly appId: string;
}

function ChangeList({ data }: { readonly data: BlockRuntime }): ReactNode {
  const { t, locale } = useI18n();
  if (data.changes.length === 0) return null;
  // The change lines come from the runtime's changelog, which is kept in English.
  const english = locale === "en";
  return (
    <details>
      <summary>{t("blockRuntime.changes")}</summary>
      {english ? null : <p className="meta">{t("blockRuntime.changesNote")}</p>}
      {data.changes.map((group) => (
        <div key={group.version} className="stack-sm">
          <h3 className="meta">{group.version === "Unreleased" ? t("blockRuntime.unreleased") : t("blockRuntime.version", { version: group.version })}</h3>
          <ul lang={english ? undefined : "en"}>
            {group.lines.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </div>
      ))}
    </details>
  );
}

export function BlockRuntimeBlock({ appId }: BlockRuntimeProps): ReactNode {
  const { t } = useI18n();
  const runtime = useRead("blockRuntime", [appId], { retry: false });
  const upgrade = useWrite("upgradeBlockRuntime");
  const data = runtime.data;
  if (data === undefined) return null;
  const draftOutdated = data.draft.status === "outdated";
  const releaseOutdated = data.release?.status === "outdated";
  const unknown = data.draft.status === "unknown";
  const result = upgrade.data;
  if (!draftOutdated && !releaseOutdated && !unknown && result === undefined) return null;
  const earlier = t("blockRuntime.earlier");
  return (
    <section className="card stack-sm" aria-labelledby={`block-runtime-${appId}`}>
      <h2 id={`block-runtime-${appId}`}>{t("blockRuntime.title")}</h2>
      {draftOutdated ? (
        <p>
          <Badge tone="warning">{t("blockRuntime.inventory.status.outdated")}</Badge>{" "}
          {data.draft.version === data.current_version
            ? t("blockRuntime.draftOutdatedBuild", { build: data.draft.build ?? earlier, current: data.current_build })
            : t("blockRuntime.draftOutdated", { version: data.draft.version ?? earlier, current: data.current_version })}
        </p>
      ) : null}
      {releaseOutdated && data.release_number != null ? <p>{t("blockRuntime.releaseOutdated", { number: data.release_number })}</p> : null}
      {unknown ? <p className="meta">{t("blockRuntime.unknown")}</p> : null}
      <ChangeList data={data} />
      {data.may_upgrade ? (
        <>
          <p className="meta">{t("blockRuntime.hint")}</p>
          <div className="btn-row">
            <Button
              variant="primary"
              busy={upgrade.isPending}
              onClick={() => {
                upgrade.mutate([appId]);
              }}
            >
              {t("blockRuntime.action")}
            </Button>
          </div>
        </>
      ) : null}
      {result !== undefined ? (
        <div className="stack-sm" role="status">
          <p>{t(result.report.blocked ? "blockRuntime.doneBlocked" : "blockRuntime.done")}</p>
          <Link to={`/apps/${appId}/versions`}>{t("blockRuntime.versions")}</Link>
        </div>
      ) : null}
      {upgrade.isError ? <ErrorState error={upgrade.error} triggered /> : null}
    </section>
  );
}
