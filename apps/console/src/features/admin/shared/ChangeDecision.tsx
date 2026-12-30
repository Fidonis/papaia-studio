/**
 * Approving or rejecting one waiting configuration change (four eyes): the
 * diff, the warnings for new addresses and changeable names, and a reason,
 * required when rejecting. Used by Policies -> Pending changes and by the
 * pages that list the changes of their own collection (clearances).
 */
import { type ReactNode, useState } from "react";

import { useWrite } from "../../../api/queries";
import type { ConfigChange } from "../../../api/types";
import { CodeBlock } from "../../../components/CodeBlock";
import { ConfirmDialog } from "../../../components/Dialog";
import { TextArea } from "../../../components/Form";
import { useToast } from "../../../components/Toasts";
import { useI18n } from "../../../i18n";
import { MutableClaimWarning, NewEndpointWarning } from "./pending";

export function ChangeDecision({ change, mode, onClose }: { readonly change: ConfigChange; readonly mode: "approve" | "reject"; readonly onClose: () => void }): ReactNode {
  const tr = useI18n();
  const { t } = tr;
  const toast = useToast();
  const [reason, setReason] = useState("");
  const approve = useWrite("approveConfigChange", { onSuccess: () => { toast.show(t("adminArea.policies.changeApproved"), "success"); onClose(); } });
  const reject = useWrite("rejectConfigChange", { onSuccess: () => { toast.show(t("adminArea.policies.changeRejected"), "success"); onClose(); } });
  const write = mode === "approve" ? approve : reject;
  return (
    <ConfirmDialog
      open
      title={t(mode === "approve" ? "adminArea.policies.approveTitle" : "adminArea.policies.rejectTitle", { name: `${change.collection}/${change.name}` })}
      description={t(mode === "approve" ? "adminArea.policies.approveText" : "adminArea.policies.rejectText")}
      confirmLabel={t(mode === "approve" ? "adminArea.policies.approve" : "adminArea.policies.reject")}
      tone={mode === "approve" ? "primary" : "danger"}
      busy={write.isPending}
      {...(write.isError ? { failure: write.error } : {})}
      onCancel={onClose}
      onConfirm={() => {
        if (mode === "reject" && reason.trim().length < 3) return;
        const r = reason.trim() === "" ? undefined : reason.trim();
        if (mode === "approve") approve.mutate([change.id, r]);
        else reject.mutate([change.id, r]);
      }}
    >
      <NewEndpointWarning diff={change.diff} />
      {mode === "approve" ? <MutableClaimWarning diff={change.diff} /> : null}
      <CodeBlock code={change.diff} title={t("adminArea.config.diff")} maxHeight="16rem" />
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
