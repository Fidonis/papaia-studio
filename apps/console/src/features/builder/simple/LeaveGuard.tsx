/**
 * Guard against leaving the block workspace with changes that are not saved
 * yet. Navigation inside the console is held and the person chooses: save
 * and leave, leave without saving, or stay. Closing the tab is covered by
 * the `beforeunload` warning of `useBlockDraft`.
 */
import { type ReactNode, useEffect, useRef, useState } from "react";
import { useBlocker } from "react-router";

import { Button } from "../../../components/Button";
import { ConfirmDialog } from "../../../components/Dialog";
import { useI18n } from "../../../i18n";

export interface LeaveGuardProps {
  /** Whether there are changes that are not saved yet. */
  readonly unsaved: boolean;
  /** Saves now; rejects when saving fails. */
  readonly save: () => Promise<unknown>;
}

export function LeaveGuard({ unsaved, save }: LeaveGuardProps): ReactNode {
  const { t } = useI18n();
  // Read at navigation time: a save that just finished must not block.
  const unsavedRef = useRef(unsaved);
  useEffect(() => {
    unsavedRef.current = unsaved;
  }, [unsaved]);
  const blocker = useBlocker(({ currentLocation, nextLocation }) => unsavedRef.current && currentLocation.pathname !== nextLocation.pathname);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const open = blocker.state === "blocked";

  const stay = (): void => {
    setFailed(false);
    if (blocker.state === "blocked") blocker.reset();
  };

  return (
    <ConfirmDialog
      open={open}
      tone="primary"
      title={t("simple.leave.title")}
      description={t("simple.leave.text")}
      confirmLabel={t("simple.leave.save")}
      busy={busy}
      {...(failed ? { error: t("simple.leave.saveFailed") } : {})}
      onCancel={stay}
      onConfirm={() => {
        setBusy(true);
        setFailed(false);
        save()
          .then(() => {
            unsavedRef.current = false;
            if (blocker.state === "blocked") blocker.proceed();
          })
          .catch(() => {
            setFailed(true);
          })
          .finally(() => {
            setBusy(false);
          });
      }}
    >
      <Button
        variant="ghost"
        onClick={() => {
          unsavedRef.current = false;
          setFailed(false);
          if (blocker.state === "blocked") blocker.proceed();
        }}
      >
        {t("simple.leave.discard")}
      </Button>
    </ConfirmDialog>
  );
}
