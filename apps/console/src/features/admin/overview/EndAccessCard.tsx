/**
 * End all sessions, app grants and command-line sign-ins of a person at once
 * (`POST /admin/users/{sub}:revoke-access`), for a leaver or a stolen device.
 * It is here because the user page belongs to the platform's manager, which a
 * stand-alone installation does not have. The server asks for a recent sign-in
 * and records the reason.
 */
import { type ReactNode, useState } from "react";

import { useWrite } from "../../../api/queries";
import { Button } from "../../../components/Button";
import { Card } from "../../../components/Card";
import { ErrorState } from "../../../components/Feedback";
import { TextField } from "../../../components/Form";
import { useToast } from "../../../components/Toasts";
import { useI18n } from "../../../i18n";
import { PersonPicker } from "../shared/PersonPicker";

/** Shortest reason the control plane takes. */
const MIN_REASON = 10;

export function EndAccessCard(): ReactNode {
  const { t } = useI18n();
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [sub, setSub] = useState("");
  const [reason, setReason] = useState("");
  const [missing, setMissing] = useState(false);
  const revoke = useWrite("revokeUserAccess", {
    onSuccess: () => {
      toast.show(t("adminArea.users.revokeAccessDone", { name: sub.trim() }), "success");
      setOpen(false);
      setSub("");
      setReason("");
    },
  });
  return (
    <Card title={t("endAccess.title")} description={t("endAccess.intro")} icon="lock" level={2}>
      {open ? (
        <form
          className="stack"
          noValidate
          onSubmit={(event) => {
            event.preventDefault();
            const incomplete = sub.trim() === "" || reason.trim().length < MIN_REASON;
            setMissing(incomplete);
            if (!incomplete) revoke.mutate([sub.trim(), reason.trim()]);
          }}
        >
          <PersonPicker value={sub} onChange={setSub} />
          <TextField label={t("endAccess.reason")} hint={t("endAccess.reasonHint")} value={reason} onChange={setReason} required maxLength={500} {...(missing ? { error: t("endAccess.missing") } : {})} />
          <p className="meta">{t("adminArea.users.revokeAccessStepUp")}</p>
          {revoke.isError ? <ErrorState error={revoke.error} triggered /> : null}
          <div className="btn-row">
            <Button type="submit" variant="danger" busy={revoke.isPending}>
              {t("adminArea.users.revokeAccess")}
            </Button>
          </div>
        </form>
      ) : (
        <Button
          size="sm"
          onClick={() => {
            setOpen(true);
          }}
        >
          {t("endAccess.title")}
        </Button>
      )}
    </Card>
  );
}
