/**
 * "Who may do what with the entries?": one question per own table of the app,
 * right below the audience it depends on (ADR-0093). The four answers are
 * plain sentences; what is written into the manifest is in
 * `manifest/shareRights.ts`.
 *
 * Nothing is widened without the author seeing it: a form shows the narrow
 * answer as a marked suggestion, checklists and lists wait for a choice, and
 * showing personal data to the others needs a separate confirmation.
 */
import { type ReactNode, useId } from "react";

import { Checkbox } from "../../components/Form";
import { Alert } from "../../components/Feedback";
import { useI18n } from "../../i18n";
import { type GrantFacts, needsPersonalConsent, type OwnTable, RIGHTS, type RightsChoice } from "./manifest/shareRights";
import { type PlainLabels, rightsWords, teamName } from "./shareText";

export interface TableQuestion {
  readonly table: OwnTable;
  readonly choice: RightsChoice | undefined;
  /** What the dialog selected on its own: marked as a suggestion while it is untouched. */
  readonly suggested: boolean;
  /** The table has rights written by hand, which can be kept. */
  readonly written: boolean;
  readonly consent: boolean;
}

/** Rights written by hand, one line per person or group. */
function WrittenRights({ grants, labels }: { readonly grants: readonly GrantFacts[]; readonly labels: PlainLabels | undefined }): ReactNode {
  const tr = useI18n();
  return (
    <ul className="meta">
      {grants.map((grant) => {
        const who = grant.who === "group" ? tr.t("share.rights.who.team", { team: grant.label ?? teamName(labels, grant.group ?? "") }) : tr.t(`share.rights.who.${grant.who}`);
        return (
          <li key={`${grant.who}-${grant.group ?? ""}`}>
            {who}: {rightsWords(tr, grant.operations, grant.rows, grant.assign)}
          </li>
        );
      })}
    </ul>
  );
}

function Question({ question, labels, missing, onChoose, onConsent }: {
  readonly question: TableQuestion;
  readonly labels: PlainLabels | undefined;
  /** The author wanted to go on without the answers this question needs. */
  readonly missing: boolean;
  readonly onChoose: (choice: RightsChoice) => void;
  readonly onConsent: (given: boolean) => void;
}): ReactNode {
  const { t } = useI18n();
  const id = useId();
  const { table, choice, suggested, consent } = question;
  const offered: readonly RightsChoice[] = question.written ? ["keep", ...RIGHTS] : RIGHTS;
  const unanswered = missing && choice === undefined;
  const asks = needsPersonalConsent(table, choice);
  return (
    <fieldset className="share-audience" aria-describedby={unanswered ? `${id}-missing` : undefined}>
      <legend className="share-audience__title">{t("share.rights.table", { table: labels?.tables?.[table.name] ?? table.name })}</legend>
      <div className="stack-sm">
        {offered.map((value) => (
          <div key={value} className="choice">
            <input
              id={`${id}-${value}`}
              type="radio"
              name={`share-rights-${table.name}`}
              value={value}
              checked={choice === value}
              aria-describedby={value === "keep" ? `${id}-written` : undefined}
              onChange={() => {
                onChoose(value);
              }}
            />
            <label htmlFor={`${id}-${value}`}>
              {t(value === "own" && table.assigned === true ? "share.rights.choice.involved" : `share.rights.choice.${value}`)}
              {suggested && choice === value ? (
                <>
                  {" "}
                  <span className="meta">{t("share.rights.suggested")}</span>
                </>
              ) : null}
            </label>
          </div>
        ))}
        {offered.includes("keep") ? (
          <div id={`${id}-written`}>
            <WrittenRights grants={table.grants} labels={labels} />
          </div>
        ) : null}
        {unanswered ? (
          <p id={`${id}-missing`} className="field__error">
            {t("share.rights.required")}
          </p>
        ) : null}
        {asks ? (
          <Checkbox
            label={t("share.rights.personal")}
            description={t("share.rights.personalHint")}
            checked={consent}
            onChange={onConsent}
            {...(missing && !consent ? { error: t("share.rights.personalRequired") } : {})}
          />
        ) : null}
      </div>
    </fieldset>
  );
}

export function ShareRights({ questions, labels, missing, onChoose, onConsent }: {
  readonly questions: readonly TableQuestion[];
  readonly labels: PlainLabels | undefined;
  readonly missing: boolean;
  readonly onChoose: (table: string, choice: RightsChoice) => void;
  readonly onConsent: (table: string, given: boolean) => void;
}): ReactNode {
  const { t } = useI18n();
  const id = useId();
  if (questions.length === 0) return null;
  return (
    <section aria-labelledby={id} className="stack-sm">
      <h3 id={id}>{t("share.rights.title")}</h3>
      <p className="meta">{t("share.rights.intro")}</p>
      {questions.map((question) => (
        <Question
          key={question.table.name}
          question={question}
          labels={labels}
          missing={missing}
          onChoose={(choice) => {
            onChoose(question.table.name, choice);
          }}
          onConsent={(given) => {
            onConsent(question.table.name, given);
          }}
        />
      ))}
      {missing ? (
        <Alert tone="danger" live="assertive">
          <p>{t("share.rights.incomplete")}</p>
        </Alert>
      ) : null}
    </section>
  );
}
