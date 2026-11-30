/**
 * Start a new app.
 *
 * Before creating it, the console asks the server for apps with a similar
 * purpose and shows them (duplicate hint, avoids shadow copies); the person
 * may still continue. The app can start empty (the server's default files)
 * or from a starter template; a template's manifest is adapted to the new
 * name and slug and keeps `reach: private`, so nobody else sees the app until
 * its author widens the audience through a reviewed change.
 */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type SubmitEvent, type ReactNode, useDeferredValue, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";

import { useApi, useSession } from "../../api/context";
import { invalidate, useRead } from "../../api/queries";
import type { SimilarApp } from "../../api/types";
import { Button } from "../../components/Button";
import { Alert, ErrorState } from "../../components/Feedback";
import { ChoiceGroup, ErrorSummary, FormActions, FormSection, TextArea, TextField } from "../../components/Form";
import { TierBadge } from "../../components/Governance";
import { PageHeader } from "../../components/PageHeader";
import { useI18n } from "../../i18n";
import { defaultTeam } from "../builder/simple/create";
import { adaptTemplate, isTemplateId, loadTemplate, TEMPLATE_IDS, type TemplateId } from "../builder/templates";
import { UploadDialog } from "../upload/UploadDialog";
import { AssistantDraftOffer } from "./AssistantDraftOffer";
import { KnowledgeHintsBlock } from "./KnowledgeHints";
import { builderPath } from "./MyAppsPage";

/** Starter templates (spec §11). */
export const TEMPLATES = TEMPLATE_IDS;

/** URL-safe short name (`^[a-z0-9-]{3,40}$`) derived from the display name. */
export function slugFrom(name: string): string {
  const base = name
    .normalize("NFKD")
    .replace(/[̀-ͯ]/gu, "")
    .toLowerCase()
    .replace(/ß/gu, "ss")
    .replace(/[^a-z0-9]+/gu, "-")
    .replace(/^-+|-+$/gu, "")
    .slice(0, 40)
    .replace(/-+$/u, "");
  return base.length >= 3 ? base : `${base}-app`.replace(/^-/u, "");
}

const NO_TEMPLATE = "none";

export function NewAppPage(): ReactNode {
  const { t } = useI18n();
  const api = useApi();
  const client = useQueryClient();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const initialTemplate = params.get("template");
  const [name, setName] = useState("");
  const [purpose, setPurpose] = useState(params.get("purpose") ?? "");
  const [template, setTemplate] = useState<TemplateId | typeof NO_TEMPLATE>(isTemplateId(initialTemplate) ? initialTemplate : NO_TEMPLATE);
  const [similar, setSimilar] = useState<readonly SimilarApp[] | undefined>();
  const [legacy, setLegacy] = useState(0);
  const session = useSession();
  // The new app belongs to the author's department when it is one of their
  // teams, chosen exactly like for a block app: the first directory group can
  // be a qualification group (`papaia-studio-q3`), in which no reviewer sits.
  const me = useRead("me", []);
  const options = useRead("manifestOptions", []);
  const team = defaultTeam(options.data, me.data?.groups, session.user.department);
  // Creating before both answers arrived would fall back to the first group.
  const teamPending = me.isPending || options.isPending;
  const [errors, setErrors] = useState<{ name?: string; purpose?: string }>({});
  // Counts failed submits; the error summary takes focus on each (ADR-0064).
  const [attempt, setAttempt] = useState(0);
  const [uploading, setUploading] = useState(false);
  // The app the file upload created (UI-04). Once it exists, this form must not
  // create another one: closing the dialog moves on to that app's editor.
  const [imported, setImported] = useState<string | null>(null);
  // Apps of the same name the person already has: a second upload of the same
  // chat export should go into that app's draft, not into a new app (UI-04).
  // Asked by name: the plain list is one page, oldest first, so a recent app
  // of the same name was missed once the person had more apps than one page.
  const typedName = useDeferredValue(name.trim().slice(0, 120));
  const mine = useRead("myApps", [undefined, typedName], { enabled: typedName !== "" });
  const sameName = name.trim() === "" ? [] : (mine.data?.items ?? []).filter((app) => app.name.trim().toLocaleLowerCase() === name.trim().toLocaleLowerCase());

  // Knowledge-map hints run next to the similar-apps check; failures only hide the block.
  const hints = useMutation({ mutationFn: () => api.knowledgeHints(purpose.trim()) });
  const check = useMutation({
    mutationFn: () => {
      hints.mutate();
      return api.similarApps(purpose.trim());
    },
    onSuccess: (data) => {
      setSimilar(data.items);
      setLegacy(data.legacy_tools);
    },
  });
  const create = useMutation({
    mutationFn: async () => {
      const base = { name: name.trim(), slug: slugFrom(name), team, description: purpose.trim(), via: "ui" as const };
      if (template === NO_TEMPLATE) return api.createApp(base);
      const files = adaptTemplate(await loadTemplate(template), base);
      return api.createApp({ ...base, files });
    },
    onSuccess: async (created) => {
      await invalidate(client, "createApp");
      await navigate(builderPath(created.id));
    },
  });

  /** Checks name and purpose; both are needed for a template start and a file import alike. */
  const validate = (): boolean => {
    const next: { name?: string; purpose?: string } = {};
    if (name.trim() === "") next.name = t("newApp.nameRequired");
    if (purpose.trim().length < 3) next.purpose = t("newApp.purposeRequired");
    setErrors(next);
    const ok = next.name === undefined && next.purpose === undefined;
    if (!ok) setAttempt((n) => n + 1);
    return ok;
  };
  const summary = [
    ...(errors.name === undefined ? [] : [{ field: "new-app-name", message: errors.name }]),
    ...(errors.purpose === undefined ? [] : [{ field: "new-app-purpose", message: errors.purpose }]),
  ];

  const submit = (event: SubmitEvent): void => {
    event.preventDefault();
    if (!validate()) return;
    if (similar === undefined) {
      check.mutate();
      return;
    }
    create.mutate();
  };

  return (
    <>
      <PageHeader title={t("newApp.title")} intro={t("newApp.intro")} breadcrumbs={[{ label: t("myApps.title"), to: "/apps" }, { label: t("newApp.title") }]} />
      <AssistantDraftOffer options={options.data} groups={me.data?.groups} />
      <form onSubmit={submit} noValidate className="stack">
        <ErrorSummary errors={summary} attempt={attempt} />
        <FormSection title={t("gallery.aboutTitle")}>
          <TextField id="new-app-name" label={t("newApp.name")} value={name} onChange={setName} required error={errors.name} maxLength={120} hint={name.trim() === "" ? undefined : t("gallery.slugPreview", { address: `/a/${slugFrom(name)}` })} />
          <TextArea
            id="new-app-purpose"
            label={t("newApp.purpose")}
            hint={t("newApp.purposeHint")}
            value={purpose}
            onChange={(v) => {
              setPurpose(v);
              setSimilar(undefined);
            }}
            required
            error={errors.purpose}
            rows={2}
            maxLength={500}
          />
          {sameName.length > 0 ? (
            <Alert tone="warning" live="polite">
              <p>{t("newApp.sameName", { name: name.trim() })}</p>
              <ul>
                {sameName.map((app) => (
                  <li key={app.id}>
                    <Link to={builderPath(app.id)}>{t("newApp.openExisting", { name: app.name })}</Link>
                  </li>
                ))}
              </ul>
            </Alert>
          ) : null}
        </FormSection>
        <FormSection title={t("newApp.template")} description={t("gallery.templateIntro")}>
          <ChoiceGroup
            label={t("newApp.template")}
            multiple={false}
            variant="cards"
            options={[
              { value: NO_TEMPLATE, label: t("newApp.noTemplate"), description: t("gallery.emptyDescription") },
              ...TEMPLATE_IDS.map((id) => ({ value: id, label: t(`templates.${id}`), description: t(`gallery.description.${id}`) })),
            ]}
            selected={[template]}
            onChange={(v) => {
              const next = v[0];
              setTemplate(isTemplateId(next) ? next : NO_TEMPLATE);
            }}
          />
          <p className="meta">{t("gallery.privateStart")}</p>
        </FormSection>
        {similar !== undefined && similar.length > 0 ? (
          <Alert tone="info" title={t("newApp.similarTitle")} live="polite">
            <p>{t("newApp.similarIntro")}</p>
            <ul>
              {similar.map((app) => (
                <li key={app.id}>
                  <Link to={`/a/${encodeURIComponent(app.slug)}`}>{app.name}</Link> <TierBadge tier={app.tier} compact /> – {app.description}
                </li>
              ))}
            </ul>
          </Alert>
        ) : null}
        {similar?.length === 0 ? (
          <Alert tone="success" live="polite">
            <p>{t("newApp.noSimilar")}</p>
          </Alert>
        ) : null}
        <KnowledgeHintsBlock hints={hints.data} />
        {similar !== undefined && legacy > 0 ? (
          <Alert tone="info">
            <p>{t("gallery.legacyMatches", { count: legacy })}</p>
          </Alert>
        ) : null}
        {check.isError ? <ErrorState error={check.error} triggered /> : null}
        {create.isError ? (
          create.error instanceof Error && create.error.name === "TemplateManifestError" ? (
            <Alert tone="danger" live="assertive">
              <p>{t("gallery.templateBroken")}</p>
            </Alert>
          ) : (
            <ErrorState error={create.error} triggered />
          )
        ) : null}
        <FormActions>
          <Button type="submit" variant="primary" busy={check.isPending || create.isPending || (similar !== undefined && teamPending)} icon={similar === undefined ? "search" : "plus"}>
            {similar === undefined ? t("newApp.check") : t("newApp.create")}
          </Button>
          <Button
            icon="upload"
            onClick={() => {
              if (validate()) setUploading(true);
            }}
          >
            {t("upload.title")}
          </Button>
        </FormActions>
      </form>
      <UploadDialog
        open={uploading}
        target={{ kind: "app", fields: { name: name.trim(), team, purpose: purpose.trim() } }}
        onClose={() => {
          setUploading(false);
          if (imported !== null) void navigate(builderPath(imported));
        }}
        onImported={(app) => { setImported(app.id); }}
        onOpenBuilder={(id) => { void navigate(builderPath(id)); }}
      />
    </>
  );
}
