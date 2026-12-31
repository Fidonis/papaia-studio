/**
 * "Request review" (spec §11) as a four-step flow; block apps (`simple`) get
 * an audience step first (ADR-0062):
 *
 * 0. **Audience** (block apps): "Who may use the app?" as cards (only me,
 *    my team, my department, everyone). The choice is written into
 *    `spec.visibility` of the manifest (`manifestEdit.setReach`) through the
 *    workspace's own save, so it is part of the reviewed release. A reach the
 *    author's level does not allow is shown with the reason. For a shared app
 *    the same step asks who may do what with each own table (ADR-0093); the
 *    answers are written as grants in the same save.
 *
 * 1. **Checks**: the check pipeline's findings; blocking findings stop here
 *    and link back to the file and line.
 * 2. **What changes**: the capability diff in plain language, the computed
 *    risk tier, approvers, SLA and works-council handling.
 * 3. **Data sheet**: purpose, data classes, retention, reach, channels. When
 *    the preset requires a purpose or retention period that the manifest
 *    lacks, the answers are written into `papaia-studio.yaml` as a commit by the
 *    author (`manifestEdit.ts`), so they become part of the reviewed release
 *    instead of travelling beside it.
 * 4. **Send**: what will happen (review, post-review, automatic promotion)
 *    and the request itself.
 *
 * What the request still needs (a deputy for a shared app, ADR-0060) is said
 * on the first step and solved in the last one: the deputy is chosen right
 * there from the author's own team. Every refusal names its next step
 * (settings, qualification, app management) instead of one generic text.
 * For block apps (`simple`) checks and changes read as plain sentences; the
 * technical lines stay behind a "Technical details" disclosure.
 *
 * Publishing is never automatic from here: this sends a *request*; the
 * server decides between review and auto-promotion (spec §6.3) and enforces
 * qualification, separation of duties and the check result again.
 */
import { type SubmitEvent, type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router";

import { useApi } from "../../api/context";
import { useRead, useWrite } from "../../api/queries";
import { publishOutcomeOf, type PublishPreview, type PublishRequestResult } from "../../api/types";
import { ApprovalSentence, approvalSentence } from "../../components/Approval";
import { Button, LinkButton } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { asksForSignIn, forgetSubmit, rememberSubmit, resumedSubmit } from "./submitResume";
import { Alert, ErrorState, errorMessage, LoadingBlock } from "../../components/Feedback";
import { Checkbox, TextArea, TextField } from "../../components/Form";
import { Ampel, DataSheetView } from "../../components/Governance";
import { Stepper } from "../../components/Stepper";
import { severityCounts } from "../../api/types";
import { useI18n } from "../../i18n";
import { DeputyPicker } from "../myapps/DeputyPicker";
import { MANIFEST_PATH } from "./manifest/model";
import { SCREENS_PATH } from "./simple/model";
import { ChangesPanel, ChecksPanel } from "./ChecksPanel";
import { changesGrants, type GrantFacts, initialRights, needsPersonalConsent, ownTables, type OwnTable, type RightsChoice, rightsOf, setTableRights, sharedWith } from "./manifest/shareRights";
import { AudienceReach } from "../myapps/AudienceReach";
import { type Reach, readGroups, readMetadata, setMetadata, setReach } from "./manifestEdit";
import { ShareRights, type TableQuestion } from "./ShareRights";
import { type PlainLabels, plainChanges, problemsOf, type Refusal, refusalOf, STORE_UNREACHABLE, teamName } from "./shareText";

export interface PublishDialogProps {
  readonly open: boolean;
  readonly appId: string;
  readonly draftId: string;
  readonly headCommitId: string;
  readonly onClose: () => void;
  readonly onPublished?: (result: PublishRequestResult) => void;
  /** Opens a file at a line in the builder (from a blocking finding). */
  readonly onOpenFile?: (path: string, line: number | null) => void;
  /** Opens the app's settings (refusals that are fixed there, such as the team). */
  readonly onOpenSettings?: () => void;
  /** Block app: plain-language checks and changes, technical lines behind "Details". */
  readonly simple?: boolean;
  /** Names of tables and fields for the plain-language changes. */
  readonly labels?: PlainLabels;
  /** The app's address name, for "Open app" and "Copy link" after success. */
  readonly appSlug?: string;
  /** Current reach of the draft (block apps: preselects the audience step). */
  readonly reach?: Reach;
  /**
   * Writes the manifest through the caller's own save (block workspace);
   * resolves with the new head, `undefined` when the edit is not possible.
   * Without it the dialog commits the file itself (code workspace).
   */
  readonly writeManifest?: (label: string, edit: (text: string) => string | undefined) => Promise<string | undefined>;
  /** Display name of the app's team, for "My team (…)". */
  readonly teamLabel?: string;
}

/** Audiences offered in the share dialog, smallest first; test groups stay in the settings (they need a list of people). */
export const AUDIENCES = ["private", "team", "department", "org"] as const satisfies readonly Reach[];

/** Level each audience needs from its author on its own (spec 6.1); data classes may need more. */
export const AUDIENCE_LEVEL: Readonly<Record<(typeof AUDIENCES)[number], number>> = { private: 1, team: 2, department: 2, org: 3 };

interface FormErrors {
  purpose?: string;
  retention?: string;
}

/** Validates the questions; returns errors keyed by field. Exported for tests. */
export function validatePublishForm(
  preview: Pick<PublishPreview, "purpose_required" | "retention_required">,
  purpose: string,
  retention: string,
  messages: { purpose: string; retention: string },
): FormErrors {
  const errors: FormErrors = {};
  if (preview.purpose_required && purpose.trim() === "") {
    errors.purpose = messages.purpose;
  }
  if (preview.retention_required) {
    const days = Number(retention);
    if (retention.trim() === "" || !Number.isInteger(days) || days < 1 || days > 36500) {
      errors.retention = messages.retention;
    }
  }
  return errors;
}

/** Manifest fields the data-sheet answers change (empty when nothing changes). */
export function manifestChanges(
  preview: Pick<PublishPreview, "data_sheet">,
  purpose: string,
  retention: string,
): { purpose?: string; retention_days?: number } {
  const out: { purpose?: string; retention_days?: number } = {};
  const p = purpose.trim();
  if (p !== "" && p !== (preview.data_sheet.purpose ?? "")) out.purpose = p.slice(0, 500);
  const days = Number(retention);
  if (retention.trim() !== "" && Number.isInteger(days) && days !== preview.data_sheet.retention_days) out.retention_days = days;
  return out;
}

/** Blocking findings the data sheet of this dialog asks for, two steps later. */
const ANSWERED_IN_SHEET: ReadonlySet<string> = new Set(["manifest.purpose_missing", "manifest.retention_missing"]);

/**
 * The preview without the blockers the data sheet resolves, once nothing else
 * blocks: they are questions still to come and must not end the way to them.
 */
export function withoutSheetBlockers<P extends Pick<PublishPreview, "check_report">>(preview: P): P {
  const { findings, counts, blocked } = preview.check_report;
  const blockers = findings.filter((f) => f.severity === "block");
  if (!blocked || blockers.length === 0 || !blockers.every((f) => ANSWERED_IN_SHEET.has(f.code))) return preview;
  return {
    ...preview,
    check_report: { ...preview.check_report, blocked: false, findings: findings.filter((f) => f.severity !== "block"), counts: { ...counts, block: 0 } },
  };
}

const STEPS = ["checks", "changes", "sheet", "send"] as const;
const SIMPLE_STEPS = ["audience", ...STEPS] as const;
type StepId = (typeof SIMPLE_STEPS)[number];

/** Names of the levels an audience needs, as the qualification page shows them. */
const LEVEL_NAME: Readonly<Record<number, "qualification.levels.q0" | "qualification.levels.q1" | "qualification.levels.q2" | "qualification.levels.q3" | "qualification.levels.q4">> = {
  0: "qualification.levels.q0",
  1: "qualification.levels.q1",
  2: "qualification.levels.q2",
  3: "qualification.levels.q3",
  4: "qualification.levels.q4",
};

/** "Who may use the app?": one card per audience with its consequence. */
function AudienceStep({ appId, value, onChange, level, team, listDecides, privateReview }: { readonly appId: string; readonly listDecides: boolean; readonly value: Reach; readonly onChange: (reach: Reach) => void; readonly level: number | undefined; readonly team: string; readonly privateReview: string }): ReactNode {
  const { t } = useI18n();
  return (
    <fieldset className="share-audience">
      <legend className="share-audience__legend">{t("share.audience.question")}</legend>
      <p className="meta">{t("share.audience.intro")}</p>
      {listDecides ? (
        <Alert tone="info">
          <p>{t("share.audience.listDecides")}</p>
        </Alert>
      ) : null}
      <div className="share-audience__cards">
        {AUDIENCES.map((reach) => {
          const needed = AUDIENCE_LEVEL[reach];
          const locked = level !== undefined && level < needed;
          const id = `share-audience-${reach}`;
          return (
            <label key={reach} className={`share-audience__card${value === reach ? " is-selected" : ""}${locked ? " is-locked" : ""}`} htmlFor={id}>
              <input
                id={id}
                type="radio"
                name="share-audience"
                value={reach}
                checked={value === reach}
                disabled={locked}
                aria-labelledby={`${id}-title`}
                aria-describedby={`${id}-text`}
                onChange={() => {
                  onChange(reach);
                }}
              />
              <span id={`${id}-title`} className="share-audience__title">{t(`share.audience.${reach}.title`, { team })}</span>
              <span id={`${id}-text`} className="share-audience__text">
                {t(`share.audience.${reach}.text`)}
                {reach === "private" ? ` ${privateReview}` : ""}
                {locked ? ` ${t("share.audience.needsLevel", { level: t(LEVEL_NAME[needed] ?? "qualification.levels.q4") })}` : ""}
              </span>
            </label>
          );
        })}
      </div>
      {/* How many people the choice reaches, names on demand (usability review). */}
      {value === "team" ? <AudienceReach appId={appId} kind="team" label={team === "" ? undefined : team} /> : null}
      {value === "org" ? <AudienceReach appId={appId} kind="organisation" /> : null}
      {/* What a level is and where to get it, once a card is out of reach (GF-4). */}
      {level !== undefined && AUDIENCES.some((reach) => level < AUDIENCE_LEVEL[reach]) ? (
        <p className="meta">
          {t("share.audience.levelHelp")} <Link to="/qualification">{t("share.audience.levelLink")}</Link>
        </p>
      ) : null}
    </fieldset>
  );
}

/** What is still needed before sending, as a list on the first step (no dead ends later). */
function Prechecks({ preview }: { readonly preview: PublishPreview }): ReactNode {
  const { t } = useI18n();
  const { owners } = preview;
  const items = [
    owners.accountable_missing ? t("share.precheck.accountable") : undefined,
    owners.deputy_missing && !owners.accountable_missing ? t("share.precheck.deputy") : undefined,
    owners.emergency_contact_missing ? t("share.precheck.emergency") : undefined,
    preview.check_report.findings.some((f) => f.code === "manifest.purpose_missing") ? t("share.precheck.purpose") : undefined,
    preview.check_report.findings.some((f) => f.code === "manifest.retention_missing") ? t("share.precheck.retention") : undefined,
  ].filter((x) => x !== undefined);
  if (items.length === 0) return null;
  return (
    <Alert tone="info" title={t("share.precheck.title")}>
      <ul>
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </Alert>
  );
}

/** A refusal with the button that leads to where it is fixed. */
function RefusalNote({ refusal, appId, onOpenSettings }: { readonly refusal: Refusal; readonly appId: string; readonly onOpenSettings: (() => void) | undefined }): ReactNode {
  const { t } = useI18n();
  const manage = `/apps/${encodeURIComponent(appId)}?tab=${refusal.code === "emergency_contact_required" ? "overview" : "owners"}`;
  const action =
    refusal.action === "qualification" ? (
      <LinkButton to="/qualification" size="sm">
        {t("share.refusal.toQualification")}
      </LinkButton>
    ) : refusal.action === "manage" ? (
      <LinkButton to={manage} size="sm">
        {t("share.refusal.toManage")}
      </LinkButton>
    ) : refusal.action === "settings" && onOpenSettings !== undefined ? (
      <Button size="sm" icon="settings" onClick={onOpenSettings}>
        {t("share.refusal.toSettings")}
      </Button>
    ) : undefined;
  return (
    <Alert tone={refusal.action === "deputy" ? "info" : "warning"} title={t("share.refusal.title")} live="polite" {...(action === undefined ? {} : { actions: action })}>
      <p>{refusal.text}</p>
    </Alert>
  );
}

/** Warnings and blocking findings once each, in plain words (block apps). */
function PlainChecks({ preview, onChooseRights }: { readonly preview: PublishPreview; readonly onChooseRights: () => void }): ReactNode {
  const tr = useI18n();
  const problems = problemsOf(tr, preview.check_report.findings);
  if (problems.length === 0) return <p>{tr.t("share.checks.fine")}</p>;
  return (
    <div className="stack-xs">
      <p>{tr.t("share.checks.problems")}</p>
      <ul>
        {problems.map((p) => (
          <li key={`${p.severity}-${p.text}`}>
            {p.text}
            {p.count > 1 ? <span className="meta"> {tr.t("share.checks.repeated", { count: p.count })}</span> : null}
            {p.code === STORE_UNREACHABLE ? (
              <>
                {" "}
                <Button variant="link" size="sm" onClick={onChooseRights}>
                  {tr.t("share.rights.open")}
                </Button>
              </>
            ) : null}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** The draft's files the audience step reads: its own tables and how the screens use them. */
interface DraftTexts {
  readonly manifest: string;
  readonly screens: string | null;
}

/** Showing personal entries to these people was confirmed when it was saved before. */
function hasConsent(table: OwnTable, people: readonly GrantFacts[], choice: RightsChoice | undefined): boolean {
  return choice !== undefined && rightsOf(table, people) === choice;
}

/** Whom the table rights are for, by reach. The chosen groups stay while the reach stays. */
function peopleOf(manifest: string, reach: Reach, savedReach: Reach, teamLabel: string): readonly GrantFacts[] {
  const team = readMetadata(manifest, "team");
  const own = team === undefined || team === "" ? [] : [team];
  const groups = reach === savedReach ? readGroups(manifest) : [];
  return sharedWith(reach, groups.length > 0 ? groups : own, teamLabel);
}

function PublishFlow({ preview, appId, draftId, headCommitId, onDone, onOpenFile, onOpenSettings, simple, labels, initialReach, writeManifest, teamLabel, texts }: {
  readonly preview: PublishPreview;
  readonly appId: string;
  readonly draftId: string;
  readonly headCommitId: string;
  readonly onDone: (result: PublishRequestResult, reach: Reach) => void;
  readonly initialReach: Reach;
  readonly writeManifest: PublishDialogProps["writeManifest"];
  readonly teamLabel: string;
  readonly onOpenFile: ((path: string, line: number | null) => void) | undefined;
  readonly onOpenSettings: (() => void) | undefined;
  readonly simple: boolean;
  readonly labels: PlainLabels | undefined;
  /** `undefined`: the files could not be read; the audience can still be chosen. */
  readonly texts: DraftTexts | undefined;
}): ReactNode {
  const tr = useI18n();
  const { t } = tr;
  const api = useApi();
  const steps: readonly StepId[] = simple ? SIMPLE_STEPS : STEPS;
  // After a fresh sign-in the dialog goes on where it stood (the answers before are in the draft).
  const [resume] = useState(() => resumedSubmit(draftId));
  const [step, setStep] = useState<StepId>(() => (resume !== undefined && (steps as readonly string[]).includes(resume.step) ? (resume.step as StepId) : (steps[0] ?? "checks")));
  const [reach, setReachChoice] = useState<Reach>(initialReach);
  const [savedReach, setSavedReach] = useState<Reach>(initialReach);
  const [audienceBusy, setAudienceBusy] = useState(false);
  // `cause` is what the platform answered, when it answered (the reason, for example a missing authorisation).
  const [audienceError, setAudienceError] = useState<{ readonly cause?: unknown } | undefined>(undefined);
  // Answers per reach and table: another audience is another question.
  const [rights, setRights] = useState<Readonly<Record<string, RightsChoice>>>({});
  const [consents, setConsents] = useState<Readonly<Record<string, boolean>>>({});
  const [rightsMissing, setRightsMissing] = useState(false);
  const shared = reach !== "private" && writeManifest !== undefined && texts !== undefined;
  const people = shared ? peopleOf(texts.manifest, reach, savedReach, teamLabel) : [];
  const before = shared ? peopleOf(texts.manifest, savedReach, savedReach, teamLabel) : [];
  const answerKey = (table: string): string => `${reach}:${table}`;
  const questions: readonly TableQuestion[] = (shared ? ownTables(texts.manifest, texts.screens) : []).map((table) => {
    const answered = rights[answerKey(table.name)];
    const choice = answered ?? initialRights(table, people, before);
    return {
      table,
      choice,
      suggested: answered === undefined && rightsOf(table, people) !== choice,
      written: rightsOf(table, people) === "keep",
      consent: consents[answerKey(table.name)] ?? hasConsent(table, people, choice),
    };
  });
  const options = useRead("manifestOptions", [], { enabled: simple });
  const listDecides = useRead("shares", [appId], { enabled: simple }).data?.list_decides === true;
  const level = options.data === undefined ? undefined : Number(/^Q([0-4])$/u.exec(options.data.author.level)?.[1] ?? "0");
  const [purpose, setPurpose] = useState(preview.data_sheet.purpose ?? "");
  const [retention, setRetention] = useState(preview.data_sheet.retention_days === null ? "" : String(preview.data_sheet.retention_days));
  const [promote, setPromote] = useState(resume?.promote ?? true);
  const [errors, setErrors] = useState<FormErrors>({});
  const [manifestError, setManifestError] = useState(false);
  // The release pins this commit; it moves when the data sheet is written into the manifest.
  const [commit, setCommit] = useState(headCommitId);
  const saveFile = useWrite("saveFile");
  const request = useWrite("requestPublish", {
    onSuccess: (result) => {
      onDone(result, savedReach);
    },
  });

  useEffect(() => {
    if (resume !== undefined) forgetSubmit();
  }, [resume]);
  // Choosing the deputy is an owner change and can ask for a fresh sign-in of its own (GF-9).
  const [deputySignIn, setDeputySignIn] = useState(false);
  const deputyAsksForSignIn = useCallback(() => {
    setDeputySignIn(true);
  }, []);
  // The step-up link leaves the page: keep the place, so the way back opens the dialog there again.
  const signInNeeded = deputySignIn || [request.error, saveFile.error, audienceError?.cause].some(asksForSignIn);
  useEffect(() => {
    if (signInNeeded) rememberSubmit({ draftId, step, promote });
  }, [signInNeeded, draftId, step, promote]);

  const [changingDeputy, setChangingDeputy] = useState(false);
  // The data sheet still asks for some answers, so they do not end the way to it.
  const shown = withoutSheetBlockers(preview);
  const checksBlocked = shown.check_report.blocked;
  const blocked = preview.check_report.blocked || preview.forbidden_purpose || preview.outcome === "blocked" || !preview.authorization.allowed;
  const refusal = refusalOf(tr, preview);
  const index = steps.indexOf(step);
  // "Nur ich" says what the platform will really ask for (CT-7): the preview
  // answers for the audience saved in the draft, so only then is it known.
  const privateReview =
    savedReach !== "private"
      ? t("share.audience.privateUnknown")
      : !preview.review_required
        ? t("share.audience.privateNoReview")
        : preview.approval == null
          ? t("share.audience.privateReview")
          : approvalSentence(tr, preview.approval);
  // A refusal for lack of qualification is said on the first step, not only on the last (SK-3).
  const earlyRefusal = refusal?.action === "qualification" ? refusal : undefined;
  // After "Weiter" and "Zurück" the keyboard and screen readers start at the new step's heading (CT-18).
  const stepRoot = useRef<HTMLDivElement>(null);
  const shownStep = useRef(step);
  useEffect(() => {
    if (shownStep.current === step) return;
    shownStep.current = step;
    const heading = stepRoot.current?.querySelector<HTMLElement>("section h3, section legend, form h3");
    if (heading === null || heading === undefined) return;
    if (!heading.hasAttribute("tabindex")) heading.tabIndex = -1;
    heading.focus();
  }, [step]);

  const next = (): void => {
    const following = steps[index + 1];
    if (following !== undefined) setStep(following);
  };
  const back = (): void => {
    const previous = steps[index - 1];
    if (previous !== undefined) setStep(previous);
  };

  /** Writes a changed audience into the manifest, then moves on (the preview follows the new head). */
  const confirmAudience = async (): Promise<void> => {
    const open = questions.some((q) => q.choice === undefined || (needsPersonalConsent(q.table, q.choice) && !q.consent));
    setRightsMissing(open);
    if (open) return;
    const rightsChanged = questions.some((q) => changesGrants(q.table, q.choice, people));
    if ((reach === savedReach && !rightsChanged) || writeManifest === undefined) {
      next();
      return;
    }
    setAudienceBusy(true);
    setAudienceError(undefined);
    try {
      const head = await writeManifest(t("share.audience.history", { audience: tr.label("reach", reach) }), (text) => {
        const team = readMetadata(text, "team");
        const reached = reach === savedReach ? text : setReach(text, reach, team === undefined || team === "" ? [] : [team]);
        if (reached === undefined || !rightsChanged) return reached;
        return setTableRights(reached, Object.fromEntries(questions.map((q) => [q.table.name, q.choice])), people);
      });
      if (head === undefined) {
        setAudienceError({});
        return;
      }
      setCommit(head);
      setSavedReach(reach);
      next();
    } catch (error) {
      setAudienceError({ cause: error });
    } finally {
      setAudienceBusy(false);
    }
  };

  /** Writes changed data-sheet answers into the manifest as a commit, then moves on. */
  const confirmSheet = async (): Promise<void> => {
    const found = validatePublishForm(preview, purpose, retention, {
      purpose: t("publish.purposeRequired"),
      retention: t("publish.retentionRequired"),
    });
    setErrors(found);
    if (Object.keys(found).length > 0) return;
    const changes = manifestChanges(preview, purpose, retention);
    if (Object.keys(changes).length === 0) {
      next();
      return;
    }
    setManifestError(false);
    if (writeManifest !== undefined) {
      const head = await writeManifest(t("submit.manifestNote"), (text) => setMetadata(text, changes));
      if (head === undefined) {
        setManifestError(true);
        return;
      }
      setCommit(head);
      next();
      return;
    }
    const file = await api.readFile(appId, draftId, "papaia-studio.yaml");
    const updated = file.content === null ? undefined : setMetadata(file.content, changes);
    if (updated === undefined) {
      setManifestError(true);
      return;
    }
    const result = await saveFile.mutateAsync([appId, draftId, "papaia-studio.yaml", { content: updated, base_commit_id: file.head_commit_id, note: t("submit.manifestNote") }]);
    setCommit(result.sha);
    next();
  };

  const submit = (event: SubmitEvent): void => {
    event.preventDefault();
    if (blocked) return;
    request.mutate([appId, { draft: draftId, commit, promote_on_approval: promote }]);
  };

  return (
    <div className="stack" ref={stepRoot}>
      <Stepper
        label={t("submit.progress")}
        steps={steps.map((id) => ({ id, label: t(`submit.steps.${id}`) }))}
        current={index}
        failed={step === "checks" && checksBlocked}
      />

      {step === "audience" ? (
        <section className="stack-sm">
          <AudienceStep
            appId={appId}
            value={reach}
            onChange={(chosen) => {
              setReachChoice(chosen);
              setRightsMissing(false);
            }}
            level={level}
            team={teamLabel}
            listDecides={listDecides}
            privateReview={privateReview}
          />
          {earlyRefusal === undefined ? null : <RefusalNote refusal={earlyRefusal} appId={appId} onOpenSettings={onOpenSettings} />}
          <ShareRights
            questions={questions}
            labels={labels}
            missing={rightsMissing}
            onChoose={(table, choice) => {
              setRights({ ...rights, [answerKey(table)]: choice });
              // Another answer is another decision: it is confirmed anew.
              setConsents({ ...consents, [answerKey(table)]: false });
              setRightsMissing(false);
            }}
            onConsent={(table, given) => {
              setConsents({ ...consents, [answerKey(table)]: given });
              setRightsMissing(false);
            }}
          />
          {reach !== "private" && writeManifest !== undefined && texts === undefined ? <p className="meta">{t("share.rights.unreadable")}</p> : null}
          {audienceError ? (
            <Alert tone="danger" live="assertive">
              <p>{t("share.audience.error")}</p>
              {audienceError.cause === undefined ? null : <p>{errorMessage(tr, audienceError.cause)}</p>}
            </Alert>
          ) : null}
        </section>
      ) : null}

      {step === "checks" ? (
        <section aria-labelledby="publish-checks" className="stack-sm">
          <h3 id="publish-checks">{t("publish.checks")}</h3>
          {simple || earlyRefusal === undefined ? null : <RefusalNote refusal={earlyRefusal} appId={appId} onOpenSettings={onOpenSettings} />}
          <Prechecks preview={preview} />
          {simple ? (
            <>
              <Ampel counts={severityCounts(shown.check_report.counts)} blocked={checksBlocked} />
              <PlainChecks
                preview={shown}
                onChooseRights={() => {
                  setStep("audience");
                }}
              />
              <details className="share-details">
                <summary>{t("share.details")}</summary>
                <ChecksPanel preview={preview} onOpenLocation={(file, line) => onOpenFile?.(file, line)} />
              </details>
            </>
          ) : (
            <ChecksPanel preview={preview} onOpenLocation={(file, line) => onOpenFile?.(file, line)} />
          )}
          {checksBlocked ? (
            <Alert tone="danger" live="polite">
              <p>{t("publish.blocked")}</p>
            </Alert>
          ) : null}
        </section>
      ) : null}

      {step === "changes" ? (
        <section aria-labelledby="publish-diff" className="stack-sm">
          <h3 id="publish-diff">{t("publish.diff")}</h3>
          {simple ? (
            <>
              {preview.capability_diff.length === 0 ? (
                <p>{t("share.plain.empty")}</p>
              ) : (
                <>
                  <p>{t("share.plain.intro")}</p>
                  <ul className="share-plain">
                    {plainChanges(tr, preview.capability_diff, labels).map((sentence) => (
                      <li key={sentence}>{sentence}</li>
                    ))}
                  </ul>
                </>
              )}
              <details className="share-details">
                <summary>{t("share.details")}</summary>
                <p className="meta">{t("publish.diffIntro")}</p>
                <ChangesPanel preview={preview} />
              </details>
            </>
          ) : (
            <>
              <p className="meta">{t("publish.diffIntro")}</p>
              <ChangesPanel preview={preview} />
            </>
          )}
          {preview.works_council !== "not_required" ? (
            <Alert tone="info" title={t("submit.worksCouncilTitle")}>
              <p>{tr.label("submit.worksCouncil", preview.works_council)}</p>
            </Alert>
          ) : null}
          {preview.triggers.length > 0 ? (
            <div>
              <h4>{t("submit.triggers")}</h4>
              <ul>
                {preview.triggers.map((trigger) => (
                  <li key={trigger}>{tr.label("submit.trigger", trigger)}</li>
                ))}
              </ul>
            </div>
          ) : null}
        </section>
      ) : null}

      {step === "sheet" ? (
        <section aria-labelledby="publish-sheet" className="stack-sm">
          <h3 id="publish-sheet">{t("publish.dataSheet")}</h3>
          <DataSheetView sheet={preview.data_sheet} />
          <h4>{t("publish.questions")}</h4>
          <p className="meta">{t("submit.sheetWrites")}</p>
          <TextArea
            label={t("publish.purpose")}
            hint={t("publish.purposeHint")}
            value={purpose}
            onChange={setPurpose}
            required={preview.purpose_required}
            error={errors.purpose}
            rows={2}
            maxLength={500}
          />
          <TextField
            type="number"
            label={t("publish.retention")}
            hint={t("publish.retentionHint")}
            value={retention}
            onChange={setRetention}
            required={preview.retention_required}
            error={errors.retention}
            min={1}
            max={36500}
          />
          {preview.forbidden_purpose ? (
            <Alert tone="danger" title={t("publish.forbiddenTitle")} live="polite">
              <p>{t("publish.forbidden")}</p>
            </Alert>
          ) : null}
          {manifestError ? (
            <Alert tone="warning" live="polite">
              <p>{t("submit.manifestUneditable")}</p>
            </Alert>
          ) : null}
          {saveFile.isError ? <ErrorState error={saveFile.error} triggered /> : null}
        </section>
      ) : null}

      {step === "send" ? (
        <form id="publish-form" onSubmit={submit} noValidate className="stack-sm">
          <h3>{t("submit.sendTitle")}</h3>
          {refusal === undefined ? (
            <Alert tone={blocked ? "danger" : preview.review_required ? "info" : "success"} title={t(`submit.outcomeTitle.${preview.outcome}`)}>
              {blocked || preview.approval == null ? <p>{t(`submit.outcome.${preview.outcome}`)}</p> : <ApprovalSentence approval={preview.approval} />}
              {preview.check_report.blocked ? (
                <ul>
                  {problemsOf(tr, preview.check_report.findings)
                    .filter((p) => p.severity === "block")
                    .map((p) => (
                      <li key={p.text}>{p.text}</li>
                    ))}
                </ul>
              ) : null}
            </Alert>
          ) : (
            <RefusalNote refusal={refusal} appId={appId} onOpenSettings={onOpenSettings} />
          )}
          {preview.team_change === null || preview.team_change === undefined ? null : (
            <p className="meta">{t("share.teamChange", { team: teamName(labels, preview.team_change.after) })}</p>
          )}
          {preview.owners.required && preview.owners.may_choose_deputy && (refusal?.action === "deputy" || changingDeputy) ? (
            <section aria-labelledby="publish-deputy" className="share-deputy stack-sm">
              <h4 id="publish-deputy">{t("share.deputy.title")}</h4>
              <DeputyPicker
                appId={appId}
                onSignInNeeded={deputyAsksForSignIn}
                onChosen={() => {
                  setChangingDeputy(false);
                }}
              />
            </section>
          ) : null}
          {preview.owners.required && preview.owners.deputy !== null && !changingDeputy ? (
            <p className="meta">
              {t("share.deputy.current", { name: preview.owners.deputy })}{" "}
              {preview.owners.may_choose_deputy ? (
                <Button
                  variant="link"
                  size="sm"
                  onClick={() => {
                    setChangingDeputy(true);
                  }}
                >
                  {t("share.deputy.change")}
                </Button>
              ) : null}
            </p>
          ) : null}
          {preview.review_required ? (
            <Checkbox
              label={t("submit.promoteOnApproval")}
              description={t("submit.promoteOnApprovalHint")}
              checked={promote}
              onChange={setPromote}
            />
          ) : null}
          {simple ? null : <p className="meta">{t("submit.commitPinned", { commit: commit.slice(0, 8) })}</p>}
          {request.isError ? <ErrorState error={request.error} triggered /> : null}
        </form>
      ) : null}

      <div className="publish-nav">
        {index > 0 ? (
          <Button icon="chevron-left" onClick={back}>
            {t("submit.back")}
          </Button>
        ) : null}
        {step === "audience" ? (
          <Button
            variant="primary"
            iconEnd="chevron-right"
            busy={audienceBusy}
            onClick={() => {
              void confirmAudience();
            }}
          >
            {t("submit.next")}
          </Button>
        ) : null}
        {step === "checks" ? (
          <Button variant="primary" iconEnd="chevron-right" disabled={checksBlocked} onClick={next}>
            {t("submit.next")}
          </Button>
        ) : null}
        {step === "changes" ? (
          <Button variant="primary" iconEnd="chevron-right" onClick={next}>
            {t("submit.next")}
          </Button>
        ) : null}
        {step === "sheet" ? (
          <Button
            variant="primary"
            iconEnd="chevron-right"
            busy={saveFile.isPending}
            disabled={preview.forbidden_purpose}
            onClick={() => {
              confirmSheet().catch(() => undefined);
            }}
          >
            {t("submit.next")}
          </Button>
        ) : null}
        {step === "send" ? (
          <Button type="submit" form="publish-form" variant="primary" icon="send" busy={request.isPending} disabled={blocked}>
            {simple ? t("share.submitButton") : t("publish.submit")}
          </Button>
        ) : null}
      </div>
    </div>
  );
}

/** After sending: what happened, who will be able to use the app, and the way to it. */
function SuccessStep({ result, reach, appId, appSlug, simple }: { readonly result: PublishRequestResult; readonly reach: Reach; readonly appId: string; readonly appSlug: string | undefined; readonly simple: boolean }): ReactNode {
  const { t, label } = useI18n();
  const outcome = publishOutcomeOf(result);
  const live = outcome !== "in_review";
  const [copied, setCopied] = useState<"yes" | "no" | undefined>();
  const link = appSlug === undefined ? undefined : `${window.location.origin}/a/${encodeURIComponent(appSlug)}`;
  const audience = label("share.audience.who", reach);
  // Shares made by hand decide who may open the app, whatever audience the version names.
  const listDecides = useRead("shares", [appId]).data?.list_decides === true;
  const text = listDecides
    ? t(live ? "share.success.listDecidesLive" : "share.success.listDecidesWaiting")
    : simple
      ? t(live ? "share.success.liveText" : "share.success.waitingText", { audience })
      : label("publish.outcomeText", outcome);
  return (
    <Alert tone="success" title={simple ? t(`share.success.${live ? "live" : "waiting"}`) : label("publish.outcome", outcome)} live="polite">
      <p>{text}</p>
      <div className="btn-row">
        {live && appSlug !== undefined ? (
          <LinkButton to={`/a/${encodeURIComponent(appSlug)}`} size="sm" variant="primary" icon="play">
            {t("share.success.open")}
          </LinkButton>
        ) : null}
        {link === undefined ? null : (
          <Button
            size="sm"
            icon="copy"
            onClick={() => {
              navigator.clipboard.writeText(link).then(
                () => {
                  setCopied("yes");
                },
                () => {
                  setCopied("no");
                },
              );
            }}
          >
            {t("share.success.copy")}
          </Button>
        )}
        {listDecides ? (
          <LinkButton to={`/apps/${encodeURIComponent(appId)}?tab=sharing`} size="sm">
            {t("share.success.toSharing")}
          </LinkButton>
        ) : null}
        <LinkButton to={`/apps/${encodeURIComponent(appId)}?tab=releases`} size="sm">
          {t("submit.toReleases")}
        </LinkButton>
      </div>
      <p className="meta" role="status">
        {copied === "yes" ? t("share.success.copied") : copied === "no" ? t("share.success.copyFailed", { link: link ?? "" }) : ""}
      </p>
    </Alert>
  );
}

export function PublishDialog({ open, appId, draftId, headCommitId, onClose, onPublished, onOpenFile, onOpenSettings, simple = false, labels, appSlug, reach = "private", writeManifest, teamLabel = "" }: PublishDialogProps): ReactNode {
  const { t } = useI18n();
  const [result, setResult] = useState<{ readonly release: PublishRequestResult; readonly reach: Reach } | undefined>();
  const preview = useRead("publishPreview", [appId, draftId], { enabled: open });
  const asks = open && simple && writeManifest !== undefined;
  const manifest = useRead("readFile", [appId, draftId, MANIFEST_PATH], { enabled: asks });
  const screens = useRead("readFile", [appId, draftId, SCREENS_PATH], { enabled: asks });
  const reading = asks && (manifest.isPending || screens.isPending);
  const manifestText = manifest.data?.content ?? undefined;
  const texts = !asks || manifestText === undefined ? undefined : { manifest: manifestText, screens: screens.data?.content ?? null };

  const close = (): void => {
    setResult(undefined);
    onClose();
  };

  return (
    <Dialog open={open} onClose={close} title={simple ? t("share.title") : t("publish.title")} description={simple ? t("share.intro") : t("publish.intro")} size="lg" dismissible={false}>
      {result !== undefined ? (
        <SuccessStep result={result.release} reach={result.reach} appId={appId} appSlug={appSlug} simple={simple} />
      ) : preview.isPending || reading ? (
        <LoadingBlock lines={4} label={t("publish.loading")} />
      ) : preview.isError ? (
        <ErrorState error={preview.error} onRetry={() => void preview.refetch()} />
      ) : (
        <PublishFlow
          preview={preview.data}
          appId={appId}
          draftId={draftId}
          headCommitId={headCommitId}
          onOpenFile={onOpenFile}
          onOpenSettings={onOpenSettings}
          simple={simple}
          labels={labels}
          initialReach={reach}
          writeManifest={writeManifest}
          teamLabel={teamLabel}
          texts={texts}
          onDone={(r, chosen) => {
            setResult({ release: r, reach: chosen });
            onPublished?.(r);
          }}
        />
      )}
    </Dialog>
  );
}
