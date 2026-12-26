/**
 * "Review every change" (contract §5 S11).
 *
 * Under IFS, ISO 9001 or an internal audit some apps must be reviewed on
 * every change, even a changed label. Owners set this in the manifest
 * (`metadata.audit_relevant`, edited in the builder, so it travels with the
 * app's history); the platform administration or information security can
 * additionally force it. Lifting a forced flag needs a second person while
 * the platform four-eyes setting is on, which the server enforces
 * (`four_eyes_required`, Fidonis/papaia#808). The console shows both sources
 * so an owner understands why a text change suddenly needs a review.
 */
import { type ReactNode, useState } from "react";

import { useSession } from "../../api/context";
import { auditRelevanceOf } from "../../api/contract02";
import { useWrite } from "../../api/queries";
import { ROLES } from "../../api/types";
import { Button, LinkButton } from "../../components/Button";
import { Card } from "../../components/Card";
import { Dialog } from "../../components/Dialog";
import { Badge, ErrorState } from "../../components/Feedback";
import { Switch, TextArea } from "../../components/Form";
import { useToast } from "../../components/Toasts";
import { useI18n } from "../../i18n";

/** Roles that may force the flag (contract §5 S11). */
export const FORCE_ROLES: readonly string[] = [ROLES.admin, "iso"];

function ForceDialog({ appId, value, onClose }: { readonly appId: string; readonly value: boolean; readonly onClose: () => void }): ReactNode {
  const { t } = useI18n();
  const toast = useToast();
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | undefined>();
  const write = useWrite("setAuditRelevant", {
    onSuccess: () => {
      toast.show(t("myApps.auditRelevant.saved"), "success");
      onClose();
    },
  });
  const submit = (): void => {
    if (reason.trim().length < 3) {
      setError(t("adminArea.common.reasonRequired"));
      return;
    }
    setError(undefined);
    write.mutate([appId, value, reason.trim()]);
  };
  return (
    <Dialog
      open
      title={t(value ? "myApps.auditRelevant.forceTitle" : "myApps.auditRelevant.liftTitle")}
      description={t(value ? "myApps.auditRelevant.forceIntro" : "myApps.auditRelevant.liftIntro")}
      onClose={onClose}
      dismissible={false}
      footer={
        <Button variant="primary" busy={write.isPending} onClick={submit}>
          {t("myApps.auditRelevant.confirm")}
        </Button>
      }
    >
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <TextArea label={t("adminArea.common.reason")} value={reason} onChange={setReason} required error={error} rows={3} maxLength={500} />
        {write.isError ? <ErrorState error={write.error} triggered /> : null}
      </form>
    </Dialog>
  );
}

export function AuditRelevantCard({ app, builderHref }: { readonly app: { readonly id: string }; readonly builderHref: string }): ReactNode {
  const { t } = useI18n();
  const roles = useSession().user.roles;
  const { relevant, forced } = auditRelevanceOf(app);
  const [pending, setPending] = useState<boolean | null>(null);
  const mayForce = FORCE_ROLES.some((r) => roles.includes(r));
  return (
    <Card title={t("myApps.auditRelevant.title")} description={t("myApps.auditRelevant.intro")} level={2}>
      <div className="stack">
        <div className="row">
          {relevant ? <Badge tone="info" icon="clipboard-check">{t("myApps.auditRelevant.on")}</Badge> : <Badge tone="neutral">{t("myApps.auditRelevant.off")}</Badge>}
          {forced ? <Badge tone="warning" icon="shield">{t("myApps.auditRelevant.forcedBadge")}</Badge> : null}
        </div>
        <p className="meta">{t("myApps.auditRelevant.manifestHint")}</p>
        <div className="btn-row">
          <LinkButton to={builderHref} icon="pencil" small>
            {t("myApps.auditRelevant.edit")}
          </LinkButton>
        </div>
        {mayForce ? (
          <Switch
            label={t("myApps.auditRelevant.force")}
            description={t("myApps.auditRelevant.forceHint")}
            checked={forced}
            onChange={(next) => { setPending(next); }}
          />
        ) : null}
      </div>
      {pending === null ? null : <ForceDialog appId={app.id} value={pending} onClose={() => { setPending(null); }} />}
    </Card>
  );
}
