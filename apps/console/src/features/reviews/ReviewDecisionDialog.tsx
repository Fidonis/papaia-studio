/**
 * Approve or reject a review. Both decisions need a written reason of at
 * least {@link MIN_REASON} characters: a rejection tells the requester what
 * to change, an approval records *why* the reviewer found purpose, data
 * access and display acceptable. Both go into the governance trail, so an
 * audit can follow every decision without asking the reviewer.
 *
 * Separation of duties is enforced by the server; a 409/403 answer with
 * `policy.separation_of_duties` is shown in plain language. Decisions on
 * high tiers can require a fresh sign-in (step-up); the error view then
 * offers the step-up link and the decision can be repeated afterwards.
 */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type SubmitEvent, type ReactNode, useState } from "react";

import { useApi } from "../../api/context";
import type { EntryKey } from "../../api/types";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { ErrorState } from "../../components/Feedback";
import { TextArea } from "../../components/Form";
import { useToast } from "../../components/Toasts";
import { useI18n } from "../../i18n";

/** `changes` sends a review before release back to the author with a comment (ADR-0065). */
export type Decision = "approve" | "reject" | "changes";

export interface ReviewDecisionDialogProps {
  readonly reviewId: string;
  readonly appName: string;
  /** The approver role the decision is recorded under (separation of duties is per role). */
  readonly approverRole: EntryKey;
  readonly decision: Decision | undefined;
  /** The version runs, so the reviewer could open the app and judge how it looks. */
  readonly live?: boolean;
  readonly onClose: () => void;
}

const MAX_REASON = 2000;
/** Short enough not to annoy, long enough to rule out "ok". */
export const MIN_REASON = 10;

export function ReviewDecisionDialog({ reviewId, appName, approverRole: role, decision, live = false, onClose }: ReviewDecisionDialogProps): ReactNode {
  const { t } = useI18n();
  const api = useApi();
  const client = useQueryClient();
  const toast = useToast();
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | undefined>();

  const mutation = useMutation({
    mutationFn: (d: Decision) =>
      d === "approve"
        ? api.approveReview(reviewId, { role, comment: reason.trim() })
        : d === "changes"
          ? api.requestReviewChanges(reviewId, { role, comment: reason.trim() })
          : api.rejectReview(reviewId, { role, reason: reason.trim() }),
    onSuccess: async (review, d) => {
      toast.show(d === "approve" ? t(review.waits_for_owner === true ? "review.approvedWaits" : "review.approved") : d === "changes" ? t("review.changesSaved") : t("review.rejected"), "success");
      setReason("");
      onClose();
      await client.invalidateQueries({ queryKey: ["reviews"] });
      await client.invalidateQueries({ queryKey: ["review", reviewId] });
    },
  });

  const close = (): void => {
    mutation.reset();
    setError(undefined);
    onClose();
  };

  const submit = (event: SubmitEvent): void => {
    event.preventDefault();
    if (decision === undefined) return;
    if (reason.trim().length < MIN_REASON) {
      setError(decision === "reject" ? t("review.reasonRequired") : decision === "changes" ? t("review.changesRequired") : t("desk.approveReasonRequired", { min: MIN_REASON }));
      return;
    }
    setError(undefined);
    mutation.mutate(decision);
  };

  const TEXT: Readonly<Record<Decision, { title: (app: string) => string; intro: string; button: string; hint: string }>> = {
    approve: { title: (app) => t("review.approveTitle", { app }), intro: t(live ? "review.approveIntroLive" : "review.approveIntro"), button: t("review.approve"), hint: t(live ? "desk.approveReasonHint" : "review.approveReasonHint") },
    reject: { title: (app) => t("review.rejectTitle", { app }), intro: t("review.rejectIntro"), button: t("review.reject"), hint: t("review.reasonHint") },
    changes: { title: (app) => t("review.changesTitle", { app }), intro: t("review.changesIntro"), button: t("review.requestChanges"), hint: t("review.changesHint") },
  };
  const formId = `decision-${reviewId}`;
  return (
    <Dialog
      open={decision !== undefined}
      onClose={close}
      title={TEXT[decision ?? "approve"].title(appName)}
      description={TEXT[decision ?? "approve"].intro}
      footer={
        <Button type="submit" form={formId} variant={decision === "reject" ? "danger" : decision === "changes" ? "secondary" : "primary"} busy={mutation.isPending}>
          {TEXT[decision ?? "approve"].button}
        </Button>
      }
    >
      <form id={formId} onSubmit={submit} noValidate>
        <TextArea
          label={t("review.reason")}
          hint={TEXT[decision ?? "approve"].hint}
          value={reason}
          onChange={setReason}
          required
          error={error}
          maxLength={MAX_REASON}
        />
        <p className="meta">{t("desk.trailNote")}</p>
        {mutation.isError ? <ErrorState error={mutation.error} triggered /> : null}
      </form>
    </Dialog>
  );
}
