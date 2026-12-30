/**
 * Start page for building (`/build/new`): "What would you like to build?"
 *
 * Laid out like the hero of the Fidonis website: eyebrow, display heading
 * and lead text, then one describe box as a form card and six starter tiles
 * (dashboard, display, voice app, form, checklist, list) with an icon tile
 * and a mono kicker; a seventh, "Request with approval", appears when papaia
 * Flow offers a process that apps may start.
 * Dashboard and display first ask where the figures come from (`StartSource`).
 * Any other choice creates a private block app right away and opens the simple
 * workspace; name, slug and team are inferred (the name can be edited as
 * soon as there is a description, next to apps with a similar purpose). When
 * the platform has no describe assistant, the box says so before anyone
 * types and asks what the app records instead (M2). Below, a gallery of
 * ready-made block templates (example apps with content) opens in the same
 * simple workspace. Code templates, the code-first start and the command
 * line live only under "For developers".
 */
import { type ReactNode, type SubmitEvent, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { useRead } from "../../../api/queries";
import { Button, LinkButton } from "../../../components/Button";
import { Card } from "../../../components/Card";
import { Alert, ErrorState } from "../../../components/Feedback";
import { Checkbox, TextArea, TextField } from "../../../components/Form";
import { Icon, type IconName } from "../../../components/Icon";
import { PageHeader } from "../../../components/PageHeader";
import { useI18n } from "../../../i18n";
import { DRAFTS_PATH } from "../../myapps/MyAppsPage";
import { RecentApps } from "../BuilderHomePage";
import { TemplateManifestError } from "../templates";
import { isUsable, startOf, useProcesses } from "../processes/api";
import { levelNumber, PERSONAL_DATA_LEVEL } from "./context";
import { templateName, useCreateBlockApp } from "./create";
import { fieldsFrom, nameFrom, STARTER_KINDS, type StarterKind, TEMPLATE_KINDS, type TemplateKind } from "./infer";
import { StartSource } from "./StartSource";
import type { StartData } from "./startFromSource";
import "../builder.css";
import "./simple.css";

const ICONS: Readonly<Record<TemplateKind | "request", IconName>> = { request: "workflow", orders: "route", dashboard: "chart-column", display: "monitor", voice: "mic", form: "clipboard-check", checklist: "list-checks", list: "table-2", document: "scan-eye", lab: "gauge", notes: "message-square", acceptance: "truck", help: "circle-help" };

/** Wait after the last key before asking for similar apps. */
const SIMILAR_DEBOUNCE_MS = 500;
/** Shortest description that is looked up for similar apps. */
const SIMILAR_MIN = 8;

/** Whether a description only repeats the name (a name taken from the description, N7); empty counts as the same. */
function sameText(description: string, name: string): boolean {
  const plain = (text: string): string => text.replace(/[\s.!?]+/gu, " ").trim().toLocaleLowerCase();
  return plain(description) === "" || plain(description) === plain(name);
}

/** Apps with a similar purpose, while the person describes theirs (M9). */
function SimilarApps({ purpose }: { readonly purpose: string }): ReactNode {
  const { t } = useI18n();
  const [settled, setSettled] = useState(purpose);
  useEffect(() => {
    const timer = setTimeout(() => {
      setSettled(purpose);
    }, SIMILAR_DEBOUNCE_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [purpose]);
  const query = settled.trim();
  const similar = useRead("similarApps", [query], { enabled: query.length >= SIMILAR_MIN });
  const items = query.length >= SIMILAR_MIN ? (similar.data?.items ?? []) : [];
  if (items.length === 0) return null;
  return (
    <Alert tone="info" title={t("simple.start.similarTitle")} live="polite">
      <p>{t("simple.start.similarIntro")}</p>
      <ul>
        {items.slice(0, 5).map((app) => (
          <li key={app.id}>
            <Link to={`/a/${encodeURIComponent(app.slug)}`}>{app.name}</Link>
            {sameText(app.description, app.name) ? null : ` – ${app.description}`}
          </li>
        ))}
      </ul>
    </Alert>
  );
}

export function SimpleStartPage(): ReactNode {
  const { t, locale, list } = useI18n();
  const [search] = useSearchParams();
  // From the catalog: the search words as a first description.
  const [description, setDescription] = useState(() => (search.get("describe") ?? "").slice(0, 1000));
  const [chosen, setChosen] = useState<StarterKind | "request" | `template:${TemplateKind}` | "describe" | undefined>();
  const [error, setError] = useState<string | undefined>();
  /** The dashboard or display whose source is being asked for; nothing is created meanwhile. */
  const [asking, setAsking] = useState<"dashboard" | "display" | undefined>();
  /** Whether the delivery-note template also checks for hazardous waste. */
  const [waste, setWaste] = useState(false);
  /** Whether its checked notes go on to a process; the process may be enabled later. */
  const [handOver, setHandOver] = useState(false);
  /** Whether the delivery-note template also offers a booking proposal file (ADR-0114). */
  const [booking, setBooking] = useState(false);
  const tileList = useRef<HTMLUListElement>(null);
  const returnTo = useRef<string | undefined>(undefined);
  // The name follows the description until the person changes it.
  const [ownName, setOwnName] = useState<string | undefined>();
  const [fieldsText, setFieldsText] = useState("");
  const options = useRead("manifestOptions", []);
  const me = useRead("me", []);
  // Known before anyone types: without an assistant the box asks what is recorded instead.
  const status = useRead("builderStatus", []);
  const guided = status.data?.available === false;
  const create = useCreateBlockApp(options.data, me.data?.groups);
  // Said as soon as the fields are named, not at the end of the share dialog (SK-3).
  const personalFields = guided && options.data !== undefined && levelNumber(options.data.author.level) < PERSONAL_DATA_LEVEL ? fieldsFrom(fieldsText).filter((f) => f.personal === true).map((f) => f.label) : [];
  const described = description.trim().length >= 3;
  const name = ownName ?? nameFrom(description);

  // A request needs a process apps may start already; without one the tile is not offered.
  const process = useProcesses().items.find(isUsable);
  const tiles: readonly (StarterKind | "request")[] = process === undefined ? STARTER_KINDS : [...STARTER_KINDS, "request"];

  // Back from the question: the keyboard goes on at the tile it came from.
  useEffect(() => {
    if (asking !== undefined || returnTo.current === undefined) return;
    tileList.current?.querySelector<HTMLElement>(`[data-kind="${returnTo.current}"]`)?.focus();
    returnTo.current = undefined;
  }, [asking]);

  const start = (kind: StarterKind | "request" | undefined, source?: StartData): void => {
    setChosen(kind ?? "describe");
    const fields = guided && kind === undefined ? fieldsFrom(fieldsText) : [];
    create.mutate({
      description,
      ...(kind === undefined ? {} : kind !== "request" ? { kind } : process === undefined ? {} : { process: startOf(process, locale) }),
      ...(described && name.trim() !== "" ? { name } : {}),
      ...(fields.length > 0 ? { fields } : {}),
      ...(source === undefined ? {} : { source }),
      defaultName: t(`simple.start.kinds.${kind ?? "form"}.defaultName`),
    });
  };

  const fromTemplate = (kind: TemplateKind): void => {
    setChosen(`template:${kind}`);
    create.mutate({ description: "", template: kind, ...(kind === "document" ? { waste, handOver, booking } : {}), defaultName: templateName(kind, locale) });
  };

  const submit = (event: SubmitEvent): void => {
    event.preventDefault();
    if (!described && !(guided && fieldsFrom(fieldsText).length > 0)) {
      setError(guided ? t("simple.start.guidedRequired") : t("simple.start.describeRequired"));
      return;
    }
    setError(undefined);
    start(undefined);
  };

  const busy = create.isPending;
  const failure = !create.isError ? null : create.error instanceof TemplateManifestError ? (
    <Alert tone="danger" live="assertive">
      <p>{t("gallery.templateBroken")}</p>
    </Alert>
  ) : (
    <ErrorState error={create.error} triggered />
  );
  if (asking !== undefined) {
    return (
      <div className="simple-start">
        <PageHeader hero eyebrow={t("simple.start.eyebrow")} title={t("simple.start.title")} highlight={t("simple.start.titleHighlight")} />
        <StartSource
          kind={asking}
          options={options.data}
          {...(options.isError ? { optionsError: options.error } : {})}
          onRetry={() => {
            void options.refetch();
          }}
          busy={busy}
          onBack={() => {
            returnTo.current = asking;
            create.reset();
            setAsking(undefined);
          }}
          onCreate={(source) => {
            start(asking, source);
          }}
        />
        {failure}
      </div>
    );
  }
  return (
    <>
      <div className="simple-start">
        <div className="simple-hero">
          <PageHeader
            hero
            eyebrow={t("simple.start.eyebrow")}
            title={t("simple.start.title")}
            highlight={t("simple.start.titleHighlight")}
            intro={t("simple.start.intro")}
            actions={
              <LinkButton to="/build/developers" icon="square-terminal" variant="ghost">
                {t("simple.start.forDevelopers")}
              </LinkButton>
            }
          />
          <form className="simple-start__describe" onSubmit={submit} noValidate data-tour="builder-describe" aria-busy={busy && chosen === "describe" ? true : undefined}>
            {guided ? (
              <Alert tone="info">
                <p>{t("simple.start.guidedNotice")}</p>
              </Alert>
            ) : null}
            <TextArea
              label={t("simple.start.describeLabel")}
              hint={t("simple.start.describeHint")}
              value={description}
              onChange={setDescription}
              rows={3}
              maxLength={1000}
              error={error}
            />
            {guided ? <TextField label={t("simple.start.fieldsLabel")} hint={t("simple.start.fieldsHint")} value={fieldsText} onChange={setFieldsText} maxLength={1000} /> : null}
            {personalFields.length > 0 ? (
              <p className="meta" role="status">
                {t("simple.start.fieldsPersonal", { fields: list(personalFields), level: `Q${String(PERSONAL_DATA_LEVEL)}` })}{" "}
                <Link to="/qualification">{t("simple.data.personalQualification")}</Link>
              </p>
            ) : null}
            {described ? (
              <TextField
                label={t("simple.start.nameLabel")}
                hint={t("simple.start.nameHint")}
                value={name}
                onChange={setOwnName}
                maxLength={80}
              />
            ) : null}
            <SimilarApps purpose={description} />
            <div className="btn-row">
              <Button type="submit" variant="primary" size="lg" arrow busy={busy && chosen === "describe"} disabled={busy}>
                {t("simple.start.describeSubmit")}
              </Button>
              {busy && chosen === "describe" ? (
                <p className="meta" role="status">
                  {t("simple.start.working")}
                </p>
              ) : null}
            </div>
          </form>
        </div>

        <section aria-labelledby="simple-start-kinds" className="stack">
          <h2 id="simple-start-kinds" className="eyebrow simple-start__subtitle">
            {t("simple.start.kindsTitle")}
          </h2>
          <ul ref={tileList} className="starter-grid" data-tour="builder-starters">
            {tiles.map((kind) => (
              <li key={kind}>
                <button
                  type="button"
                  className="starter-card"
                  disabled={busy}
                  aria-busy={busy && chosen === kind ? true : undefined}
                  aria-describedby={`starter-${kind}-text`}
                  data-kind={kind}
                  onClick={() => {
                    if (kind === "dashboard" || kind === "display") {
                      create.reset();
                      setAsking(kind);
                    } else start(kind);
                  }}
                >
                  <span className="starter-card__head" aria-hidden="true">
                    <span className="icon-tile">
                      <Icon name={ICONS[kind]} size={18} />
                    </span>
                    <span className="kicker">{t(`simple.start.kinds.${kind}.kicker`)}</span>
                  </span>
                  <span className="starter-card__title">{t(kind === "request" ? "simple.start.kinds.request.name" : `simple.start.kinds.${kind}.title`)}</span>
                  <span id={`starter-${kind}-text`} className="starter-card__text">
                    {t(`simple.start.kinds.${kind}.text`)}
                  </span>
                  <span className="starter-card__go" aria-hidden="true">
                    {t("simple.start.kindsGo")} <span className="btn__arrow">→</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
          <p className="meta">{t("simple.start.privateNote")}</p>
        </section>

        {failure}

        <section aria-labelledby="simple-start-templates" className="stack" id="templates">
          <h2 id="simple-start-templates" className="eyebrow simple-start__subtitle">
            {t("simple.start.templatesTitle")}
          </h2>
          <p className="meta">{t("simple.start.templatesIntro")}</p>
          <ul className="starter-grid" data-tour="builder-templates">
            {TEMPLATE_KINDS.map((kind) => (
              <li key={kind}>
                <button
                  type="button"
                  className="starter-card"
                  disabled={busy}
                  aria-busy={busy && chosen === `template:${kind}` ? true : undefined}
                  aria-describedby={`template-${kind}-text`}
                  onClick={() => {
                    fromTemplate(kind);
                  }}
                >
                  <span className="starter-card__head" aria-hidden="true">
                    <span className="icon-tile">
                      <Icon name={ICONS[kind]} size={18} />
                    </span>
                    <span className="kicker">{t("simple.start.templateKicker")}</span>
                  </span>
                  <span className="starter-card__title">{templateName(kind, locale)}</span>
                  <span id={`template-${kind}-text`} className="starter-card__text">
                    {t(`simple.start.templates.${kind}`)}
                  </span>
                  <span className="starter-card__go" aria-hidden="true">
                    {t("simple.start.templateGo")} <span className="btn__arrow">→</span>
                  </span>
                </button>
                {kind === "document" ? <Checkbox label={t("simple.start.templateWaste")} checked={waste} disabled={busy} onChange={setWaste} /> : null}
                {kind === "document" ? <Checkbox label={t("simple.start.templateHandOver")} checked={handOver} disabled={busy} onChange={setHandOver} /> : null}
                {kind === "document" ? <Checkbox label={t("simple.start.templateBooking")} checked={booking} disabled={busy} onChange={setBooking} /> : null}
              </li>
            ))}
          </ul>
        </section>

        <Card title={t("gallery.recentTitle")} icon="history" landmark>
          <RecentApps />
          <p>
            <Link to={DRAFTS_PATH}>{t("gallery.allDrafts")}</Link>
          </p>
        </Card>
      </div>
    </>
  );
}
