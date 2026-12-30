/**
 * The decision buttons of a request: the caller's own button beside "Reject with
 * a reason". Rejecting asks for the reason first, because the person who asked
 * reads it under "My data" (ADR-0100); the hint says so before it is written.
 */
import { Fragment, type ReactNode, useEffect, useId, useRef, useState } from "react";

import { Button } from "../../components/Button";
import { TextArea } from "../../components/Form";
import { useI18n } from "../../i18n";

/** Shortest and longest reason the control plane takes. */
const MIN_REASON = 3;
const MAX_REASON = 2000;

export interface RejectWithReasonProps {
  /** The other decision (approve, close as done); hidden while the reason is written. */
  readonly children: ReactNode;
  readonly disabled: boolean;
  readonly busy: boolean;
  readonly onReject: (reason: string) => void;
}

export function RejectWithReason({ children, disabled, busy, onReject }: RejectWithReasonProps): ReactNode {
  const { t } = useI18n();
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const [missing, setMissing] = useState(false);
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
  const text = reason.trim();
  return (
    <>
      {rejecting ? (
        <TextArea
          id={reasonId}
          label={t("corrections.reason")}
          hint={t("corrections.reasonHint")}
          value={reason}
          onChange={setReason}
          required
          rows={2}
          maxLength={MAX_REASON}
          error={missing && text.length < MIN_REASON ? t("corrections.reasonRequired") : undefined}
        />
      ) : null}
      <div className="btn-row">
        {rejecting ? (
          <Fragment key="rejecting">
            <Button
              variant="primary"
              busy={busy}
              onClick={() => {
                setMissing(true);
                if (text.length >= MIN_REASON) onReject(text);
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
            {children}
            <Button
              ref={rejectButton}
              disabled={disabled}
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
  );
}
