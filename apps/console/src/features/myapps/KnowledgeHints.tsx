/**
 * "Where data for this purpose lives" (contract §7 KM-5).
 *
 * When the organisation runs a knowledge map, the gateway asks it (with the
 * person's own token, so the map filters by their roles) which systems hold
 * data for the stated purpose. Three cases are worded differently: a studio
 * connector the person may use (with the scopes to ask for), a system that
 * exists but is not connected for them ("ask the administrators", never
 * more), and a reference such as a document collection. Without a knowledge
 * map the block is not shown at all.
 */
import type { ReactNode } from "react";

import type { KnowledgeHint, KnowledgeHints } from "../../api/contract02";
import { Card } from "../../components/Card";
import { Badge } from "../../components/Feedback";
import { useI18n } from "../../i18n";

function Hint({ hint }: { readonly hint: KnowledgeHint }): ReactNode {
  const { t } = useI18n();
  if (hint.kind === "studio_connector") {
    return (
      <li className="stack-sm">
        <p>
          <strong>{hint.system}</strong> <Badge tone="success" icon="plug">{t("newApp.knowledge.connected")}</Badge>
        </p>
        <p className="meta">{t("newApp.knowledge.connectorText", { integration: hint.connector ?? hint.system })}</p>
        {hint.suggested_scopes.length === 0 ? null : (
          <ul className="chip-list" aria-label={t("newApp.knowledge.scopes")}>
            {hint.suggested_scopes.map((s) => (
              <li key={s} className="chip">
                <code>{s}</code>
              </li>
            ))}
          </ul>
        )}
      </li>
    );
  }
  return (
    <li className="stack-sm">
      <p>
        <strong>{hint.system}</strong>{" "}
        {hint.kind === "not_connected" ? <Badge tone="warning">{t("newApp.knowledge.notConnected")}</Badge> : <Badge tone="neutral">{t("newApp.knowledge.reference")}</Badge>}
      </p>
      <p className="meta">{hint.kind === "not_connected" ? t("newApp.knowledge.notConnectedText") : t("newApp.knowledge.referenceText")}</p>
    </li>
  );
}

export function KnowledgeHintsBlock({ hints }: { readonly hints: KnowledgeHints | undefined }): ReactNode {
  const { t } = useI18n();
  if (hints === undefined || !hints.available || hints.hints.length === 0) return null;
  return (
    <Card title={t("newApp.knowledge.title")} description={t("newApp.knowledge.intro")} level={2}>
      <ul className="stack">
        {hints.hints.map((h) => (
          <Hint key={h.source_id} hint={h} />
        ))}
      </ul>
    </Card>
  );
}
