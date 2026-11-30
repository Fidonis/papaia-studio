/**
 * A draft an assistant prepared in a chat (ADR-0072, phase 2).
 *
 * The chat link carries a sealed offer in the URL fragment
 * (`#assistant-draft=...`), which never reaches a server log. This block
 * removes it from the address bar, asks the gateway to open it (only the
 * same person can), and shows what was prepared. Nothing is created until
 * the person presses the button: then a private draft is created like any
 * block app from the start page. Publishing stays a separate, reviewed step.
 */
import { useMutation } from "@tanstack/react-query";
import { type ReactNode, useEffect, useState } from "react";

import { useApi } from "../../api/context";
import type { AssistantDraft } from "../../api/gateway";
import { Button } from "../../components/Button";
import { Alert, ErrorState } from "../../components/Feedback";
import { useI18n } from "../../i18n";
import { governanceText, summaryText, useCreateBlockApp } from "../builder/simple/create";
import type { ManifestOptions } from "../../api/types";

const PREFIX = "#assistant-draft=";

/** The sealed offer in `hash`, if any. */
export function offerFrom(hash: string): string | undefined {
  if (!hash.startsWith(PREFIX)) return undefined;
  const offer = hash.slice(PREFIX.length);
  return /^[A-Za-z0-9_-]{10,200000}$/u.test(offer) ? offer : undefined;
}

export function AssistantDraftOffer({ options, groups }: { readonly options: ManifestOptions | undefined; readonly groups: readonly string[] | undefined }): ReactNode {
  const { t } = useI18n();
  const api = useApi();
  const [offer] = useState(() => offerFrom(window.location.hash));
  const open = useMutation({ mutationFn: (sealed: string) => api.openAssistantDraft(sealed) });
  const create = useCreateBlockApp(options, groups);

  useEffect(() => {
    if (offer === undefined) return;
    // The offer stays out of the history and of anything copied from the address bar.
    window.history.replaceState(window.history.state, "", window.location.pathname + window.location.search);
    open.mutate(offer);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once per page load
  }, [offer]);

  if (offer === undefined) return null;
  if (open.isPending) return <Alert tone="info"><p>{t("assistantDraft.opening")}</p></Alert>;
  if (open.isError) return <ErrorState error={open.error} triggered />;
  const draft: AssistantDraft | undefined = open.data;
  if (draft === undefined) return null;
  const governance = governanceText(draft.governance);
  return (
    <section aria-labelledby="assistant-draft" className="card stack-sm">
      <h2 id="assistant-draft">{t("assistantDraft.title", { name: draft.name })}</h2>
      <p>{summaryText(draft)}</p>
      {governance === undefined ? null : <p className="meta">{t("assistantDraft.sharing", { text: governance })}</p>}
      <p className="meta">{t("assistantDraft.private")}</p>
      <div className="btn-row">
        <Button
          variant="primary"
          icon="check"
          busy={create.isPending}
          onClick={() => {
            create.mutate({ description: draft.description, defaultName: draft.name, name: draft.name, prepared: draft });
          }}
        >
          {t("assistantDraft.create")}
        </Button>
      </div>
      {create.isError ? <ErrorState error={create.error} triggered /> : null}
    </section>
  );
}
