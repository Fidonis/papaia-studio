/**
 * "Report problem" (spec §3 frame bar). The report goes to the app owner and
 * the platform team with a support code. It carries the inner path but never
 * app data, so nothing the user saw leaves the app by this route.
 *
 * After sending, the dialog says what happens next (ADR-0063): who gets the
 * report (not the reporter's name), where its status can be followed ("My
 * reports") and what to do when it is urgent.
 */
import { useMutation } from "@tanstack/react-query";
import { type SubmitEvent, type ReactNode, useState } from "react";
import { Link } from "react-router";

import { useApi } from "../../api/context";
import type { ProblemReportInput } from "../../api/types";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { Alert, ErrorState } from "../../components/Feedback";
import { ChoiceGroup, TextArea } from "../../components/Form";
import { useI18n } from "../../i18n";

export type ProblemCategory = ProblemReportInput["category"];
const CATEGORIES: readonly ProblemCategory[] = ["not_working", "wrong_data", "suspicious", "access", "other"];
const MAX_MESSAGE = 2000;

export interface ReportProblemDialogProps {
  readonly open: boolean;
  readonly appId: string;
  readonly innerPath: string | null;
  readonly onClose: () => void;
  /** Preselected category ("access" when opened from "request access"). */
  readonly initialCategory?: ProblemCategory;
}

export function ReportProblemDialog({ open, appId, innerPath, onClose, initialCategory = "not_working" }: ReportProblemDialogProps): ReactNode {
  const { t } = useI18n();
  const api = useApi();
  const [category, setCategory] = useState<ProblemCategory>(initialCategory);
  const [message, setMessage] = useState("");
  const [error, setError] = useState<string | undefined>();
  const mutation = useMutation({
    mutationFn: (input: ProblemReportInput) => api.reportProblem(appId, input),
  });

  const close = (): void => {
    mutation.reset();
    setMessage("");
    setError(undefined);
    onClose();
  };

  const submit = (event: SubmitEvent): void => {
    event.preventDefault();
    if (message.trim() === "") {
      setError(t("report.messageRequired"));
      return;
    }
    setError(undefined);
    mutation.mutate({ category, message: message.trim(), inner_path: innerPath });
  };

  const formId = `report-${appId}`;
  return (
    <Dialog
      open={open}
      title={initialCategory === "access" ? t("frameUi.requestAccessTitle") : t("report.title")}
      description={initialCategory === "access" ? t("frameUi.requestAccessIntro") : t("report.intro")}
      onClose={close}
      footer={
        mutation.isSuccess ? null : (
          <Button type="submit" form={formId} variant="primary" busy={mutation.isPending}>
            {t("report.submit")}
          </Button>
        )
      }
    >
      {mutation.isSuccess ? (
        <div className="report-next">
          <Alert tone="success" title={t("report.thanks")} live="polite">
            <p>{t("errors.supportCode", { code: mutation.data.support_code })}</p>
          </Alert>
          <h3 className="report-next__title">{t("reportNext.title")}</h3>
          <ol className="report-next__steps">
            <li>{t("reportNext.owners")}</li>
            {category === "suspicious" ? <li>{t("reportNext.security")}</li> : null}
            {category === "access" ? <li>{t("reportNext.access")}</li> : null}
            <li>{t("reportNext.status")}</li>
            <li>{t("reportNext.urgent")}</li>
          </ol>
          <p>
            <Link to="/me/reports">{t("reportNext.myReports")}</Link>
          </p>
        </div>
      ) : (
        <form id={formId} onSubmit={submit} noValidate>
          <ChoiceGroup
            label={t("report.category")}
            multiple={false}
            options={CATEGORIES.map((c) => ({ value: c, label: t(`report.categories.${c}`) }))}
            selected={[category]}
            onChange={(v) => {
              const next = CATEGORIES.find((c) => c === v[0]);
              if (next !== undefined) setCategory(next);
            }}
          />
          <TextArea
            label={t("report.message")}
            hint={t("report.messageHint")}
            value={message}
            onChange={setMessage}
            maxLength={MAX_MESSAGE}
            required
            error={error}
          />
          {mutation.isError ? <ErrorState error={mutation.error} triggered /> : null}
        </form>
      )}
    </Dialog>
  );
}
