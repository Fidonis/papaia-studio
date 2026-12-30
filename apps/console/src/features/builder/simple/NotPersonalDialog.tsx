/**
 * The confirmation before a column or table goes below "personal" (ADR-0061,
 * amendment of 2026-12-30). Nothing lowers the class without it: the author
 * states why the data is not about people, and the reason goes into the
 * manifest as `not_personal`, where the data sheet of the review and the
 * audit log show it.
 */
import { type ReactNode, useState } from "react";

import { ConfirmDialog } from "../../../components/Dialog";
import { TextArea } from "../../../components/Form";
import { useI18n } from "../../../i18n";

/** Shortest and longest reason (the manifest takes up to 500 characters). */
export const MIN_NOT_PERSONAL = 10;
export const MAX_NOT_PERSONAL = 500;

export interface NotPersonalDialogProps {
  readonly open: boolean;
  /** A column (its label) or the whole table. */
  readonly subject: { readonly column: string } | { readonly table: string };
  /** The class the data counts with afterwards, already as text. */
  readonly classText: string;
  readonly onConfirm: (reason: string) => void;
  readonly onCancel: () => void;
}

export function NotPersonalDialog({ open, subject, classText, onConfirm, onCancel }: NotPersonalDialogProps): ReactNode {
  const { t } = useI18n();
  const [reason, setReason] = useState("");
  const [missing, setMissing] = useState(false);
  const text = reason.trim().slice(0, MAX_NOT_PERSONAL);
  const column = "column" in subject;
  const close = (): void => {
    setReason("");
    setMissing(false);
    onCancel();
  };
  return (
    <ConfirmDialog
      open={open}
      tone="primary"
      title={column ? t("simple.data.notPersonal.columnTitle", { column: subject.column }) : t("simple.data.notPersonal.tableTitle", { table: subject.table })}
      confirmLabel={t(column ? "simple.data.notPersonal.confirm" : "simple.data.notPersonal.confirmTable")}
      onCancel={close}
      onConfirm={() => {
        setMissing(true);
        if (text.length < MIN_NOT_PERSONAL) return;
        setReason("");
        setMissing(false);
        onConfirm(text);
      }}
    >
      <p>{t(column ? "simple.data.notPersonal.columnIntro" : "simple.data.notPersonal.tableIntro", { class: classText })}</p>
      <TextArea
        label={t("simple.data.notPersonal.reason")}
        hint={t("simple.data.notPersonal.reasonHint")}
        value={reason}
        onChange={setReason}
        required
        rows={3}
        maxLength={MAX_NOT_PERSONAL}
        error={missing && text.length < MIN_NOT_PERSONAL ? t("simple.data.notPersonal.reasonRequired", { min: MIN_NOT_PERSONAL }) : undefined}
      />
    </ConfirmDialog>
  );
}
