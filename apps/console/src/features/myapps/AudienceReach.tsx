/**
 * "Erreicht etwa N Personen" while somebody chooses an audience (usability
 * review), with the names on demand.
 *
 * The control plane counts from the principal cache (ADR-0119) and decides who
 * sees names: members of the group itself and platform roles that list
 * accounts anyway. Everybody else reads the figure and why no names are shown.
 */
import { type ReactNode, useState } from "react";

import { useRead } from "../../api/queries";
import type { AudienceEstimateKind } from "../../api/types";
import { Button } from "../../components/Button";
import { useI18n } from "../../i18n";

export interface AudienceReachProps {
  readonly appId: string;
  readonly kind: AudienceEstimateKind;
  readonly principal?: string | undefined;
  /** Short name of the audience for the sentence ("Vertrieb"). */
  readonly label?: string | undefined;
}

export function AudienceReach({ appId, kind, principal, label }: AudienceReachProps): ReactNode {
  const { tp, t } = useI18n();
  const [names, setNames] = useState(false);
  const estimate = useRead("audienceEstimate", [appId, kind, principal, names], { enabled: kind !== "only_me" && kind !== "persons" });
  if (kind === "only_me" || kind === "persons") return null;
  if (!estimate.isSuccess) return null;
  const { count, names: listed, names_state: state } = estimate.data;
  const sentence = label === undefined ? tp("sharing.reach.count", count) : tp("sharing.reach.countOf", count, { audience: label });
  return (
    <div className="stack-sm audience-reach" aria-live="polite">
      <p>
        {sentence}
        {state === "not_requested" && kind !== "organisation" && count > 0 ? (
          <>
            {" "}
            <Button variant="ghost" size="sm" onClick={() => { setNames(true); }}>
              {t("sharing.reach.showNames")}
            </Button>
          </>
        ) : null}
      </p>
      {state === "shown" ? (
        listed.length === 0 ? null : (
          <p className="meta">
            {listed.join(", ")}
            {count > listed.length ? ` ${tp("sharing.reach.more", count - listed.length)}` : ""}
          </p>
        )
      ) : null}
      {state === "not_allowed" ? <p className="meta">{t("sharing.reach.namesHidden")}</p> : null}
      <p className="meta">{t("sharing.reach.estimate")}</p>
    </div>
  );
}
