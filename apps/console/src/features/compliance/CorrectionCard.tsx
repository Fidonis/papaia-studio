/**
 * A correction request (Art. 16) on the privacy page: whose entry, what is
 * wrong, until when to answer, and the two ways to close it. It offers no
 * search, no export and no erasure.
 */
import { Fragment, type ReactNode, useEffect, useId, useRef, useState } from "react";

import { useRead, useWrite } from "../../api/queries";
import type { SubjectRequest } from "../../api/types";
import { Button } from "../../components/Button";
import { Badge, ErrorState, Loading } from "../../components/Feedback";
import { TextArea } from "../../components/Form";
import { useI18n } from "../../i18n";
import { useCan } from "../admin/permissions";
import { DueLine } from "./DueLine";

export function CorrectionCard({ request }: { readonly request: SubjectRequest }): ReactNode {
  const { t, dateTime, label } = useI18n();
  // Only privacy coordinators may read the description and close the request.
  const writer = useCan()("subjectsWrite");
  const state: string = request.state;
  const open = state === "open";
  const detail = useRead("subjectRequest", [request.id], { enabled: writer });
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const [missing, setMissing] = useState(false);
  const close = useWrite("closeCorrection");
  // The two button groups are different elements, so the focus is moved by hand:
  // to the reason when it is asked for, back to the button that asked on cancel.
  const reasonId = useId();
  const rejectButton = useRef<HTMLButtonElement>(null);
  const wasRejecting = useRef(false);
  useEffect(() => {
    if (rejecting) document.getElementById(reasonId)?.focus();
    else if (wasRejecting.current) rejectButton.current?.focus();
    wasRejecting.current = rejecting;
  }, [rejecting, reasonId]);
  const note = detail.data?.note ?? "";
  const name = detail.data?.person_name ?? "";
  return (
    <article className="card">
      <h4>
        {t("corrections.kind")} <Badge tone={open ? "warning" : "neutral"}>{open ? t("corrections.open") : label("privacy.states", state)}</Badge>
      </h4>
      <p className="meta">{t("privacy.referenceLine", { reference: request.reference, date: dateTime(request.created_at) })}</p>
      {open ? <DueLine request={request} /> : null}
      {writer && detail.isPending ? <Loading /> : null}
      {detail.isError ? <p className="meta">{t("corrections.loadError")}</p> : null}
      {detail.isSuccess ? (
        <>
          <p>{name === "" ? t("corrections.personUnknown") : t("corrections.person", { name })}</p>
          {note === "" ? <p className="meta">{t("corrections.noNote")}</p> : <blockquote style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{note}</blockquote>}
        </>
      ) : null}
      {open && request.is_own ? <p className="meta">{t("fourEyes.ownHint")}</p> : null}
      {open && writer ? (
        <>
          <p className="meta">{t("corrections.hint")}</p>
          {rejecting ? (
            <TextArea
              id={reasonId}
              label={t("corrections.reason")}
              hint={t("corrections.reasonHint")}
              value={reason}
              onChange={setReason}
              required
              rows={2}
              maxLength={2000}
              error={missing && reason.trim().length < 3 ? t("corrections.reasonRequired") : undefined}
            />
          ) : null}
          <div className="btn-row">
            {rejecting ? (
              <Fragment key="rejecting">
                <Button
                  variant="primary"
                  busy={close.isPending}
                  onClick={() => {
                    setMissing(true);
                    if (reason.trim().length >= 3) close.mutate([request.id, { outcome: "rejected", reason: reason.trim() }]);
                  }}
                >
                  {t("corrections.confirmReject")}
                </Button>
                <Button
                  onClick={() => {
                    setRejecting(false);
                    setMissing(false);
                  }}
                >
                  {t("corrections.cancel")}
                </Button>
              </Fragment>
            ) : (
              <Fragment key="choosing">
                <Button
                  variant="primary"
                  disabled={request.is_own}
                  busy={close.isPending}
                  onClick={() => {
                    close.mutate([request.id, { outcome: "done" }]);
                  }}
                >
                  {t("corrections.done")}
                </Button>
                <Button
                  ref={rejectButton}
                  disabled={request.is_own}
                  onClick={() => {
                    setRejecting(true);
                  }}
                >
                  {t("corrections.reject")}
                </Button>
              </Fragment>
            )}
          </div>
        </>
      ) : null}
      {close.isError ? <ErrorState error={close.error} triggered /> : null}
    </article>
  );
}
