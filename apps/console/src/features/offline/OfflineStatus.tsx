/**
 * Visible state of the offline queue (contract C2): a compact button in the
 * header and the frame bar while the device is offline or entries wait, and
 * a dialog that says what is kept, what this protects against and what not.
 *
 * The count is announced politely (`role="status"`), so screen-reader users
 * learn that an entry was kept on the device instead of being sent.
 *
 * The dialog starts with what does not work offline (ADR-0063): apps cannot
 * be opened or reloaded, because app bundles are never cached. Without a
 * queue (kiosk, older gateway) a missing connection is still shown, as plain
 * text, so nobody wonders why an app does not open.
 */
import { type ReactNode, useState } from "react";

import { Button } from "../../components/Button";
import { ConfirmDialog, Dialog } from "../../components/Dialog";
import { Alert } from "../../components/Feedback";
import { Icon } from "../../components/Icon";
import { useI18n } from "../../i18n";
import { useOnline } from "../../lib/hooks";
import { useOffline } from "./OfflineProvider";

export function OfflineStatus({ className }: { readonly className?: string }): ReactNode {
  const { t, tp } = useI18n();
  const offline = useOffline();
  const online = useOnline();
  const [open, setOpen] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const visible = offline.pending > 0 || !offline.online;

  // Without a queue (kiosk, older gateway) only the missing connection is worth saying.
  if (!offline.available) {
    if (online) return null;
    return (
      <span role="status" className={className === undefined ? "offline-status" : `offline-status ${className}`}>
        <span className="offline-status__text">
          <Icon name="wifi-off" />
          <span>{t("device.offline.offline")}</span>
        </span>
      </span>
    );
  }

  let text = "";
  if (offline.sending) text = t("device.offline.sending");
  else if (offline.pending > 0) text = tp("device.offline.queued", offline.pending);
  else if (!offline.online) text = t("device.offline.offline");

  return (
    <>
      <span role="status" className={className === undefined ? "offline-status" : `offline-status ${className}`}>
        {visible ? (
          <Button
            small
            variant="ghost"
            icon={offline.sending ? "refresh-cw" : offline.online ? "upload" : "wifi-off"}
            onClick={() => {
              setOpen(true);
            }}
            aria-haspopup="dialog"
          >
            {offline.online ? text : `${t("device.offline.offline")}${offline.pending > 0 ? ` · ${text}` : ""}`}
          </Button>
        ) : null}
      </span>
      <Dialog
        open={open}
        title={t("device.offline.details")}
        onClose={() => {
          setOpen(false);
        }}
        footer={
          <>
            {offline.pending > 0 ? (
              <Button
                variant="danger"
                onClick={() => {
                  setConfirming(true);
                }}
              >
                {t("device.offline.discardAll")}
              </Button>
            ) : null}
            {offline.pending > 0 && offline.online ? (
              <Button
                variant="primary"
                icon="send"
                busy={offline.sending}
                onClick={() => {
                  void offline.flush();
                }}
              >
                {t("device.offline.sendNow")}
              </Button>
            ) : null}
          </>
        }
      >
        <p>{text === "" ? t("device.offline.sent") : text}</p>
        {offline.online ? null : (
          <Alert tone="warning" title={t("device.offline.whatWorksTitle")}>
            <p>{t("device.offline.appsNeedConnection")}</p>
          </Alert>
        )}
        <Alert tone="info">
          <p>{t("device.offline.explain")}</p>
          <p>{t("device.offline.limits")}</p>
        </Alert>
      </Dialog>
      <ConfirmDialog
        open={confirming}
        title={t("device.offline.discardAll")}
        description={tp("device.offline.discardConfirm", offline.pending)}
        confirmLabel={t("device.offline.discardAll")}
        onCancel={() => {
          setConfirming(false);
        }}
        onConfirm={() => {
          setConfirming(false);
          setOpen(false);
          void offline.discardAll("refused");
        }}
      />
    </>
  );
}
