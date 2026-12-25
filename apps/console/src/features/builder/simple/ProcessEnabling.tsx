/** Asking the administration to enable a process for apps, and its last answer (ADR-0092). */
import type { ReactNode } from "react";

import { useWrite } from "../../../api/queries";
import { Button } from "../../../components/Button";
import { Alert } from "../../../components/Feedback";
import { useI18n } from "../../../i18n";
import type { FlowProcess } from "../processes/api";

export function Enabling({ process, text }: { readonly process: FlowProcess; readonly text?: string }): ReactNode {
  const { t, date } = useI18n();
  const request = useWrite("requestFlowEnabling");
  const requested = process.requested || request.isSuccess;
  // The answer to the last request, so nobody asks again without knowing it.
  const answer = process.declined ?? null;
  return (
    <Alert
      tone="info"
      live="polite"
      actions={
        requested ? undefined : (
          <Button
            size="sm"
            busy={request.isPending}
            onClick={() => {
              request.mutate([process.workflow]);
            }}
          >
            {t("simple.process.enable")}
          </Button>
        )
      }
    >
      <p>{text ?? t("simple.process.enableText")}</p>
      {answer === null || requested ? null : (
        <p>
          {t(answer.expired ? "simple.process.expired" : "simple.process.declined", { date: date(answer.at) })}
          {answer.reason === null ? null : ` ${t("simple.process.declinedReason", { reason: answer.reason })}`}
        </p>
      )}
      {requested ? <p>{t("simple.process.requested")}</p> : null}
      {request.isError ? <p>{t("simple.process.enableFailed")}</p> : null}
    </Alert>
  );
}
