/**
 * Moves an open review to the approvers of the rule in force (ADR-0109).
 *
 * For administrators, when nobody can decide a review any more: the group is
 * gone or the person left. It decides nothing; the server records the reason
 * and drops the approvals given so far.
 */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";

import { useApi } from "../../api/context";
import { invalidate } from "../../api/queries";
import { Button } from "../../components/Button";
import { ErrorState } from "../../components/Feedback";
import { TextArea } from "../../components/Form";
import { useI18n } from "../../i18n";

/** Shortest reason the server accepts. */
const MIN_REASON = 3;

export function ReassignReview({ reviewId }: { readonly reviewId: string }): ReactNode {
  const { t } = useI18n();
  const api = useApi();
  const client = useQueryClient();
  const [reason, setReason] = useState("");
  const reassign = useMutation({
    mutationFn: () => api.reassignReview(reviewId, reason.trim()),
    onSuccess: async () => {
      setReason("");
      await invalidate(client, "reassignReview");
    },
  });
  return (
    <section aria-labelledby="review-reassign" className="card stack-sm">
      <h2 id="review-reassign">{t("approval.reassign.title")}</h2>
      <p className="meta">{t("approval.reassign.text")}</p>
      <TextArea label={t("approval.reassign.reason")} value={reason} onChange={setReason} rows={2} maxLength={2000} required />
      {reassign.isError ? <ErrorState error={reassign.error} triggered /> : null}
      <div className="btn-row">
        <Button
          busy={reassign.isPending}
          disabled={reason.trim().length < MIN_REASON}
          onClick={() => {
            reassign.mutate();
          }}
        >
          {t("approval.reassign.action")}
        </Button>
      </div>
    </section>
  );
}
