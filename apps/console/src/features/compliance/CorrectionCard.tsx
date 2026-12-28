/**
 * A correction request (Art. 16) on the privacy page: whose entry, what is
 * wrong, until when to answer, and the two ways to close it. It offers no
 * search, no export and no erasure.
 */
import type { ReactNode } from "react";

import { useFourEyesOn } from "../../api/fourEyes";
import { useRead, useWrite } from "../../api/queries";
import type { SubjectRequest } from "../../api/types";
import { Button } from "../../components/Button";
import { Badge, ErrorState, Loading } from "../../components/Feedback";
import { useI18n } from "../../i18n";
import { useCan } from "../admin/permissions";
import { DueLine } from "./DueLine";
import { RejectWithReason } from "./RejectWithReason";

export function CorrectionCard({ request }: { readonly request: SubjectRequest }): ReactNode {
  const { t, dateTime, label } = useI18n();
  // Only privacy coordinators may read the description and close the request.
  const writer = useCan()("subjectsWrite");
  const state: string = request.state;
  const open = state === "open";
  // The person who asked closes it herself only while four eyes are off (Fidonis/papaia#808).
  const fourEyes = useFourEyesOn();
  const locked = request.is_own && fourEyes;
  const detail = useRead("subjectRequest", [request.id], { enabled: writer });
  const close = useWrite("closeCorrection");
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
      {open && locked ? <p className="meta">{t("fourEyes.ownHint")}</p> : null}
      {open && writer ? (
        <>
          <p className="meta">{t("corrections.hint")}</p>
          <RejectWithReason
            disabled={locked}
            busy={close.isPending}
            onReject={(reason) => {
              close.mutate([request.id, { outcome: "rejected", reason }]);
            }}
          >
            <Button
              variant="primary"
              disabled={locked}
              busy={close.isPending}
              onClick={() => {
                close.mutate([request.id, { outcome: "done" }]);
              }}
            >
              {t("corrections.done")}
            </Button>
          </RejectWithReason>
        </>
      ) : null}
      {close.isError ? <ErrorState error={close.error} triggered /> : null}
    </article>
  );
}
