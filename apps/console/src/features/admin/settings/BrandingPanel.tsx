/**
 * Branding tab of the settings (ADR-0059): name, tagline, accent colour and
 * logo of the console, for platform administrators.
 *
 * A custom colour is checked here as on the server: white or ink text must
 * reach 4.5:1 on it, otherwise the form says so and does not send it. The
 * preview applies the chosen palette to its own element through the CSSOM,
 * so it shows a choice before it is saved without touching the rest of the
 * page. The logo is only ever shown through `<img>`.
 *
 * Four eyes (ADR-0030): saving, a logo upload or removal and a reset only
 * propose the change. It waits, shown at the top with its proposer, until a
 * platform administrator approves or rejects it here (or in the configuration
 * changes list); the proposer can do either only while four eyes are off.
 */
import { classes } from "@papaia/kit";
import { type ReactNode, type SubmitEvent, useEffect, useRef, useState } from "react";

import { useFourEyesOn } from "../../../api/fourEyes";
import { useRead, useWrite } from "../../../api/queries";
import type { Schemas } from "../../../api/schema";
import { BrandMark } from "../../../components/BrandMark";
import { Button } from "../../../components/Button";
import { Card } from "../../../components/Card";
import { CodeBlock } from "../../../components/CodeBlock";
import { ConfirmDialog } from "../../../components/Dialog";
import { titleContent } from "../../../components/PageHeader";
import { Badge, errorMessage, ErrorState } from "../../../components/Feedback";
import { RadioGroup, TextArea, TextField } from "../../../components/Form";
import { useToast } from "../../../components/Toasts";
import { useI18n } from "../../../i18n";
import { type AccentPalette, accentPalette, contrast, INK, normaliseHex, PRESET_PALETTES, textOn, WHITE } from "../../../lib/brandColor";
import { type AccentChoice, setPaletteProperties } from "../../../lib/branding";
import { useTheme } from "../../../lib/theme";
import { QueryView } from "../shared/ui";

type AdminBranding = Schemas["BrandingAdminOut"];
type PendingBranding = Schemas["BrandingPendingOut"];
type TaglineMode = "default" | "custom" | "hidden";

const LOGO_TYPES = "image/png,image/jpeg,image/webp,image/svg+xml";

function ratio(value: number, locale: string): string {
  return value.toLocaleString(locale, { minimumFractionDigits: 1, maximumFractionDigits: 1 });
}

/** The palette a choice would give in `theme`; `undefined` for an unusable custom colour. */
export function previewPalette(accent: AccentChoice, custom: string, theme: "light" | "dark"): AccentPalette | undefined {
  return accent === "custom" ? accentPalette(custom, theme) : PRESET_PALETTES[accent][theme];
}

function Preview({ name, tagline, logoUrl, palette }: {
  readonly name: string;
  readonly tagline: string;
  readonly logoUrl: string | null;
  readonly palette: AccentPalette | undefined;
}): ReactNode {
  const { t } = useI18n();
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (ref.current !== null) setPaletteProperties(ref.current, palette);
  }, [palette]);
  return (
    <div ref={ref} className="branding-preview" aria-hidden="true">
      <div className="branding-preview__side">
        <span className="brand">
          {logoUrl === null ? <BrandMark /> : <img className="brand__logo" src={logoUrl} alt="" width={32} height={32} />}
          <span className="brand__text">
            <span className="brand__name">{name}</span>
            {tagline === "" ? null : <span className="brand__byline">{tagline}</span>}
          </span>
        </span>
        <span className="branding-preview__row is-active">{t("catalog.title")}</span>
        <span className="branding-preview__row">{t("myApps.title")}</span>
      </div>
      <div className="branding-preview__main">
        <span className="eyebrow">{t("simple.start.eyebrow")}</span>
        <span className="branding-preview__title">{titleContent(t("simple.start.title"), t("simple.start.titleHighlight"))}</span>
        <span className="btn btn--primary btn--sm">
          {t("adminArea.settings.branding.previewButton")}
          <span className="btn__arrow">→</span>
        </span>
      </div>
    </div>
  );
}

function PendingDecision({ pending, mode, onClose }: { readonly pending: PendingBranding; readonly mode: "approve" | "reject"; readonly onClose: () => void }): ReactNode {
  const tr = useI18n();
  const { t } = tr;
  const toast = useToast();
  const [reason, setReason] = useState("");
  const prefix = "adminArea.settings.branding";
  const approve = useWrite("approveConfigChange", { onSuccess: () => { toast.show(t(`${prefix}.approved`), "success"); onClose(); } });
  const reject = useWrite("rejectConfigChange", { onSuccess: () => { toast.show(t(`${prefix}.rejected`), "success"); onClose(); } });
  const write = mode === "approve" ? approve : reject;
  const reasonMissing = mode === "reject" && reason.trim().length < 3;
  return (
    <ConfirmDialog
      open
      title={t(mode === "approve" ? `${prefix}.approveTitle` : `${prefix}.rejectTitle`)}
      description={t(mode === "approve" ? `${prefix}.approveText` : `${prefix}.rejectText`)}
      confirmLabel={t(mode === "approve" ? `${prefix}.approve` : `${prefix}.reject`)}
      tone={mode === "approve" ? "primary" : "danger"}
      busy={write.isPending}
      {...(write.isError ? { error: errorMessage(tr, write.error) } : {})}
      onCancel={onClose}
      onConfirm={() => {
        if (reasonMissing) return;
        const r = reason.trim() === "" ? undefined : reason.trim();
        if (mode === "approve") approve.mutate([pending.change_id, r]);
        else reject.mutate([pending.change_id, r]);
      }}
    >
      <TextArea
        label={t("adminArea.common.reason")}
        hint={mode === "reject" ? t("adminArea.common.reasonRequired") : t("adminArea.policies.reasonOptional")}
        value={reason}
        onChange={setReason}
        rows={2}
        maxLength={500}
        required={mode === "reject"}
      />
    </ConfirmDialog>
  );
}

/** The change that waits for a decision: who proposed what, and approve or reject. */
export function PendingChange({ pending, defaults }: { readonly pending: PendingBranding; readonly defaults: { readonly name: string; readonly tagline: string } }): ReactNode {
  const { t, dateTime } = useI18n();
  const { resolved } = useTheme();
  const [deciding, setDeciding] = useState<"approve" | "reject" | null>(null);
  const prefix = "adminArea.settings.branding";
  const palette = previewPalette(pending.accent, pending.accent_custom ?? "", resolved);
  // The proposer decides herself only while four eyes are off (Fidonis/papaia#808).
  const fourEyes = useFourEyesOn();
  const locked = pending.is_own && fourEyes;
  const ownHint = locked ? { title: t("fourEyes.ownHint") } : {};
  return (
    <section className="card card--pad-md branding-pending" aria-labelledby="branding-pending-title" data-testid="branding-pending">
      <div className="branding-pending__head">
        <Badge tone="warning" icon="clock" dot>{t(`${prefix}.pendingBadge`)}</Badge>
        <h2 id="branding-pending-title" className="card__title">{t(`${prefix}.pendingActions.${pending.action}`)}</h2>
        <p className="meta">{t(`${prefix}.pendingBy`, { name: pending.proposed_by, date: dateTime(pending.proposed_at) })}</p>
      </div>
      <div className="branding-pending__body">
        <Preview
          name={pending.name ?? defaults.name}
          tagline={pending.tagline ?? defaults.tagline}
          logoUrl={pending.logo_url}
          palette={palette}
        />
        <div className="stack">
          <p>{locked ? t(`${prefix}.pendingOwn`) : t(`${prefix}.pendingOther`)}</p>
          <div className="btn-row">
            <Button variant="primary" icon="check" disabled={locked} {...ownHint} onClick={() => { setDeciding("approve"); }}>
              {t(`${prefix}.approve`)}
            </Button>
            <Button variant="ghost" icon="x" disabled={locked} {...ownHint} onClick={() => { setDeciding("reject"); }}>
              {t(`${prefix}.reject`)}
            </Button>
          </div>
          <details className="branding-pending__diff">
            <summary>{t(`${prefix}.pendingDiff`)}</summary>
            <CodeBlock code={pending.diff} maxHeight="14rem" />
          </details>
        </div>
      </div>
      {deciding === null ? null : <PendingDecision pending={pending} mode={deciding} onClose={() => { setDeciding(null); }} />}
    </section>
  );
}

function BrandingForm({ data }: { readonly data: AdminBranding }): ReactNode {
  const tr = useI18n();
  const { t, locale } = tr;
  const toast = useToast();
  const { resolved } = useTheme();
  const settings = data.settings;
  const [name, setName] = useState(settings.name ?? "");
  const [taglineMode, setTaglineMode] = useState<TaglineMode>(settings.tagline === null ? "default" : settings.tagline === "" ? "hidden" : "custom");
  const [tagline, setTagline] = useState(settings.tagline ?? "");
  const [accent, setAccent] = useState<AccentChoice>(settings.accent);
  const [custom, setCustom] = useState(settings.accent_custom ?? "#1b5e8c");
  const [logoError, setLogoError] = useState<string | undefined>();
  const [confirmReset, setConfirmReset] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const prefix = "adminArea.settings.branding";

  // Every write only proposes; with nothing to change the server answers without a proposal.
  const proposed = (result: AdminBranding): void => {
    if (result.pending === null) toast.show(t(`${prefix}.unchanged`), "info");
    else toast.show(t(`${prefix}.proposed`), "success");
  };
  const save = useWrite("updateBranding", { onSuccess: proposed });
  const upload = useWrite("uploadBrandingLogo", { onSuccess: proposed });
  const remove = useWrite("deleteBrandingLogo", { onSuccess: proposed });
  const reset = useWrite("resetBranding", {
    onSuccess: (result) => {
      setConfirmReset(false);
      proposed(result);
    },
  });

  const hex = normaliseHex(custom);
  const fillText = hex === undefined ? undefined : textOn(hex);
  const colourError = accent !== "custom" ? undefined : hex === undefined ? t(`${prefix}.colorInvalid`) : fillText === undefined ? t(`${prefix}.contrastLow`, { white: ratio(contrast(hex, WHITE), locale), ink: ratio(contrast(hex, INK), locale) }) : undefined;
  const effectiveTagline = taglineMode === "default" ? data.default_tagline : taglineMode === "hidden" ? "" : tagline.trim();
  const palette = previewPalette(accent, custom, resolved);
  const logoKb = Math.round(data.max_logo_bytes / 1024);

  const submit = (e: SubmitEvent): void => {
    e.preventDefault();
    if (colourError !== undefined) return;
    const next = {
      name: name.trim() === "" ? null : name.trim(),
      tagline: taglineMode === "default" ? null : taglineMode === "hidden" ? "" : tagline.trim(),
      accent,
      accent_custom: accent === "custom" ? (hex ?? null) : null,
    };
    const same =
      next.name === (settings.name ?? null) &&
      next.tagline === (settings.tagline ?? null) &&
      next.accent === settings.accent &&
      (next.accent !== "custom" || next.accent_custom === settings.accent_custom);
    if (same) {
      toast.show(t(`${prefix}.unchanged`), "info");
      return;
    }
    save.mutate([{ ...next, version: settings.version }]);
  };

  const pickLogo = (file: File | undefined): void => {
    if (file === undefined) return;
    if (file.size > data.max_logo_bytes) {
      setLogoError(t(`${prefix}.logoTooLarge`, { size: logoKb }));
      return;
    }
    setLogoError(undefined);
    upload.mutate([file, file.name]);
  };

  const accentOptions = (["gold", "blue", "custom"] as const).map((value) => ({
    value,
    label: t(`${prefix}.accents.${value}`),
    description: t(`${prefix}.accents.${value}Text`),
  }));

  return (
    <div className="stack-lg">
      <p className="meta">{t(`${prefix}.fourEyesIntro`)}</p>
      {data.pending === null ? null : <PendingChange pending={data.pending} defaults={{ name: data.default_name, tagline: data.default_tagline }} />}
      <div className="branding-layout">
        <form className="stack-lg" onSubmit={submit} noValidate>
          <Card title={t(`${prefix}.identityTitle`)} level={2}>
            <div className="stack">
              <TextField label={t(`${prefix}.name`)} hint={t(`${prefix}.nameHint`, { max: data.max_name_length, fallback: data.default_name })} value={name} onChange={setName} maxLength={data.max_name_length} placeholder={data.default_name} />
              <RadioGroup
                label={t(`${prefix}.taglineMode`)}
                variant="inline"
                value={taglineMode}
                onChange={(v) => { setTaglineMode(v as TaglineMode); }}
                options={(["default", "custom", "hidden"] as const).map((v) => ({ value: v, label: t(`${prefix}.taglineModes.${v}`, { fallback: data.default_tagline }) }))}
              />
              {taglineMode === "custom" ? (
                <TextField label={t(`${prefix}.tagline`)} hint={t(`${prefix}.taglineHint`, { max: data.max_tagline_length })} value={tagline} onChange={setTagline} maxLength={data.max_tagline_length} />
              ) : null}
            </div>
          </Card>
          <Card title={t(`${prefix}.accentTitle`)} description={t(`${prefix}.accentIntro`)} level={2}>
            <div className="stack">
              <RadioGroup label={t(`${prefix}.accentTitle`)} hideLabel variant="cards" value={accent} onChange={(v) => { setAccent(v as AccentChoice); }} options={accentOptions} />
              {accent === "custom" ? (
                <div className="branding-custom">
                  <TextField
                    label={t(`${prefix}.customColor`)}
                    hint={colourError === undefined ? t(`${prefix}.customColorHint`) : undefined}
                    error={colourError}
                    value={custom}
                    onChange={setCustom}
                    maxLength={7}
                    className="branding-custom__hex"
                  />
                  <label className="branding-custom__picker">
                    <span className={classes.srOnly}>{t(`${prefix}.colorPicker`)}</span>
                    <input type="color" value={hex ?? "#000000"} onChange={(e) => { setCustom(e.target.value); }} />
                  </label>
                </div>
              ) : null}
              {accent === "custom" && hex !== undefined && fillText !== undefined ? (
                <p className="meta" role="status">
                  {t(`${prefix}.contrastOk`, { text: t(fillText === WHITE ? `${prefix}.textWhite` : `${prefix}.textInk`), ratio: ratio(contrast(hex, fillText), locale) })}
                </p>
              ) : null}
            </div>
          </Card>
          {save.isError ? <ErrorState error={save.error} triggered /> : null}
          <div className="btn-row">
            <Button type="submit" variant="primary" busy={save.isPending} disabled={colourError !== undefined} arrow>
              {t(`${prefix}.save`)}
            </Button>
            <Button variant="ghost" icon="refresh-cw" onClick={() => { setConfirmReset(true); }}>
              {t(`${prefix}.reset`)}
            </Button>
          </div>
        </form>
        <div className="stack-lg">
          <Card title={t(`${prefix}.previewTitle`)} level={2}>
            <Preview name={name.trim() === "" ? data.default_name : name.trim()} tagline={effectiveTagline} logoUrl={data.effective.logo_url} palette={palette} />
          </Card>
          <Card title={t(`${prefix}.logoTitle`)} description={t(`${prefix}.logoIntro`, { size: logoKb })} level={2}>
            <div className="stack">
              {data.effective.logo_url === null ? (
                <p className="meta">{t(`${prefix}.logoNone`)}</p>
              ) : (
                <div className="branding-logo">
                  <img src={data.effective.logo_url} alt={t(`${prefix}.logoCurrent`)} width={64} height={64} />
                </div>
              )}
              <input
                ref={fileInput}
                type="file"
                className={classes.srOnly}
                tabIndex={-1}
                aria-hidden="true"
                accept={LOGO_TYPES}
                onChange={(event) => {
                  pickLogo(event.target.files?.[0]);
                  event.target.value = "";
                }}
              />
              {logoError === undefined ? null : <p className="field__error" role="alert">{logoError}</p>}
              {upload.isError ? <ErrorState error={upload.error} triggered /> : null}
              {remove.isError ? <ErrorState error={remove.error} triggered /> : null}
              <div className="btn-row">
                <Button icon="upload" variant="secondary" busy={upload.isPending} onClick={() => fileInput.current?.click()}>
                  {data.effective.logo_url === null ? t(`${prefix}.logoUpload`) : t(`${prefix}.logoReplace`)}
                </Button>
                {data.effective.logo_url === null ? null : (
                  <Button icon="trash-2" variant="ghost" busy={remove.isPending} onClick={() => { remove.mutate([]); }}>
                    {t(`${prefix}.logoRemove`)}
                  </Button>
                )}
              </div>
            </div>
          </Card>
        </div>
        <ConfirmDialog
          open={confirmReset}
          title={t(`${prefix}.resetTitle`)}
          description={t(`${prefix}.resetText`)}
          confirmLabel={t(`${prefix}.resetConfirm`)}
          onConfirm={() => { reset.mutate([]); }}
          onCancel={() => { setConfirmReset(false); }}
          busy={reset.isPending}
          {...(reset.isError ? { error: errorMessage(tr, reset.error) } : {})}
        />
      </div>
    </div>
  );
}

/** The branding tab: loads the settings and shows the form. */
export function BrandingPanel(): ReactNode {
  const query = useRead("adminBranding", []);
  return <QueryView query={query}>{(data) => <BrandingForm key={String(data.settings.version)} data={data} />}</QueryView>;
}
