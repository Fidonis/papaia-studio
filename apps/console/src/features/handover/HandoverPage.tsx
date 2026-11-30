/**
 * Landing page of a handover from papaia Data (`/handover/{id}?from=`, S-15).
 *
 * The gateway asks Data, with the person's own rights, for exactly the
 * handed-over analysis version. Only when Data confirms it does the page
 * create the private draft (one block per chart, bound by id and version)
 * and open it in the builder. When Data refuses, no draft is made and the
 * page shows `STUDIO-DATA-003` with the way back to Data (STU-15-A4).
 *
 * A person without build right who opens the page directly sees
 * `STUDIO-BUILD-001` with "Baurecht anfragen" and the way back to Data named
 * by `from=` (S-27, UXA-S04); nothing is created.
 */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { validateScreens } from "@papaia-studio/blocks";
import { type ReactNode, useEffect, useRef } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";

import { useApi, useSession } from "../../api/context";
import type { HandoverLanding } from "../../api/gateway";
import { ApiError } from "../../api/http";
import { invalidate, useRead } from "../../api/queries";
import { Button } from "../../components/Button";
import { Alert, ErrorState, Loading } from "../../components/Feedback";
import { PageHeader } from "../../components/PageHeader";
import { useI18n } from "../../i18n";
import { blockAppFiles, loadBlockTemplate } from "../builder/simple/bundle";
import { defaultTeam } from "../builder/simple/create";
import { uniqueSlug } from "../builder/simple/infer";
import { fromRuntime } from "../builder/simple/model";
import { BackToData } from "./DataOrigin";

/** `/build/{id}?from=…`: the builder address of a draft from Data (STU-15-A2). */
export function draftPath(draftId: string, from: string): string {
  return `/build/${encodeURIComponent(draftId)}?from=${encodeURIComponent(from)}`;
}

/** The way back Data sent with a refusal, when it is an `https:` address. */
function returnUrlOf(error: unknown): string | undefined {
  return error instanceof ApiError ? error.problem.return_url : undefined;
}

/** `STUDIO-BUILD-001`: no build right; "Baurecht anfragen" files one request (RE-77). */
function NoBuildRight({ returnUrl }: { readonly returnUrl: string | undefined }): ReactNode {
  const { t } = useI18n();
  const api = useApi();
  const request = useMutation({ mutationFn: () => api.requestBuildRight() });
  return (
    <Alert
      tone="danger"
      live="assertive"
      title={t("handover.buildRight.title")}
      actions={
        <>
          {request.isSuccess ? null : (
            <Button onClick={() => { request.mutate(); }} disabled={request.isPending}>
              {t("handover.buildRight.request")}
            </Button>
          )}
          <BackToData href={returnUrl}>{t("handover.back")}</BackToData>
        </>
      }
    >
      <p>{t("errors.codes.STUDIO-BUILD-001")}</p>
      {request.isSuccess ? <p role="status">{t("handover.buildRight.requested")}</p> : null}
      {request.isError ? <ErrorState error={request.error} triggered /> : null}
    </Alert>
  );
}

export function HandoverPage(): ReactNode {
  const { handoverId = "" } = useParams();
  const [search] = useSearchParams();
  const from = search.get("from") ?? undefined;
  const { t, locale } = useI18n();
  const api = useApi();
  const client = useQueryClient();
  const navigate = useNavigate();
  const session = useSession();
  const me = useRead("me", []);
  const options = useRead("manifestOptions", []);
  const ready = !me.isPending && !options.isPending;
  const team = defaultTeam(options.data, me.data?.groups, session.user.department);

  const open = useMutation({ mutationFn: () => api.openHandover(handoverId, from) });
  const create = useMutation({
    mutationFn: async (landing: HandoverLanding) => {
      if (landing.state === "drafted") return landing.draft_id;
      const checked = validateScreens(landing.screens);
      if (!checked.ok) throw new Error("invalid screens");
      const screens = fromRuntime(checked.value);
      const name = landing.banner.title.slice(0, 120);
      const template = await loadBlockTemplate();
      const taken = new Set<string>();
      // Slugs are unique per tenant: retry with the next free one on a conflict.
      for (let attempt = 0; ; attempt += 1) {
        const meta = { slug: uniqueSlug(name, taken), name, team, description: "" };
        try {
          const app = await api.createHandoverDraft(handoverId, { ...meta, files: blockAppFiles(template, screens, meta, locale) });
          await invalidate(client, "createHandoverDraft");
          return app.id;
        } catch (error) {
          if (!(error instanceof ApiError && error.status === 409 && error.code === "slug_taken") || attempt >= 4) throw error;
          taken.add(meta.slug);
        }
      }
    },
    onSuccess: async (draftId, landing) => {
      await navigate(draftPath(draftId, landing.banner.from), { replace: true });
    },
  });

  const check = (): void => {
    open.mutate(undefined, {
      onSuccess: (landing) => {
        create.mutate(landing);
      },
    });
  };

  const started = useRef(false);
  useEffect(() => {
    if (started.current || !ready || handoverId === "") return;
    started.current = true;
    check();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, after team and groups are known
  }, [ready, handoverId]);

  const header = <PageHeader title={t("handover.title")} />;
  if (open.isError) {
    const error = open.error;
    const code = error instanceof ApiError ? error.code : "";
    if (code === "STUDIO-BUILD-001") {
      return (
        <>
          {header}
          <NoBuildRight returnUrl={returnUrlOf(error)} />
        </>
      );
    }
    if (code === "STUDIO-DATA-003") {
      return (
        <>
          {header}
          <Alert tone="danger" live="assertive" title={t("handover.refusedTitle")} actions={<BackToData href={returnUrlOf(error)}>{t("handover.back")}</BackToData>}>
            <p>{t("errors.codes.STUDIO-DATA-003")}</p>
          </Alert>
        </>
      );
    }
    if (error instanceof ApiError && error.status === 404) {
      return (
        <>
          {header}
          <Alert tone="warning" live="polite">
            <p>{t("handover.notFound")}</p>
          </Alert>
        </>
      );
    }
    if (code === "STUDIO-DATA-001") {
      return (
        <>
          {header}
          <Alert
            tone="warning"
            live="polite"
            title={t("handover.unavailableTitle")}
            actions={
              <>
                <Button onClick={check}>{t("handover.retry")}</Button>
                <BackToData href={returnUrlOf(error)}>{t("handover.back")}</BackToData>
              </>
            }
          >
            <p>{t("handover.unavailable")}</p>
          </Alert>
        </>
      );
    }
    return (
      <>
        {header}
        <ErrorState error={error} target="data" />
      </>
    );
  }
  if (create.isError) {
    return (
      <>
        {header}
        <ErrorState error={create.error} triggered onRetry={() => {
            if (open.data !== undefined) create.mutate(open.data);
          }} />
      </>
    );
  }
  const landing = open.data;
  return (
    <>
      {header}
      {landing === undefined ? null : <p className="meta">{t("handover.analysis", { analysis: landing.banner.analysis.id, version: landing.banner.analysis.version })}</p>}
      <Loading label={landing === undefined ? t("handover.checking") : t("handover.creating")} />
    </>
  );
}
