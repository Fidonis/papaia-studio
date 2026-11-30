/**
 * The shell's confirmation of a write into a connection (S-04 no. 3, STU-03-A3,
 * PLT-72; kit patterns 4 and 5).
 *
 * Shown by the shell outside the app frame: the app cannot draw, move or
 * press it. It names the connection, the function and the object; a delete
 * ("final") says that the object is deleted for good, a change that reaches
 * others names who. Focus starts on "Cancel", so Enter carries out nothing;
 * Escape, a click beside the dialog and "Cancel" all send nothing.
 */
import type { WriteConfirmRequest } from "@papaia-studio/sdk/bridge";
import { type ReactNode, useRef } from "react";

import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { useI18n } from "../../i18n";

export interface WriteConfirmDialogProps {
  /** The pending request, or `null` when no dialog is shown. */
  readonly request: WriteConfirmRequest | null;
  readonly appName: string;
  /** Called with `true` only when the person chose to carry out the change. */
  readonly onDone: (confirmed: boolean) => void;
}

export function WriteConfirmDialog({ request, appName, onDone }: WriteConfirmDialogProps): ReactNode {
  const { t, list } = useI18n();
  const cancel = useRef<HTMLButtonElement>(null);
  const final = request?.writeClass === "final";
  const object = request?.object ?? null;
  const title =
    request === null
      ? ""
      : final && object !== null
        ? t("runner.write.finalTitle", { object })
        : t("runner.write.title", { system: request.connection });

  return (
    <Dialog
      open={request !== null}
      title={title}
      description={t("runner.write.intro", { app: appName })}
      onClose={() => {
        onDone(false);
      }}
      closeLabel={null}
      initialFocus={cancel}
      footer={
        <>
          <Button
            ref={cancel}
            type="button"
            variant="secondary"
            onClick={() => {
              onDone(false);
            }}
          >
            {t("runner.write.cancel")}
          </Button>
          <Button
            type="button"
            variant={final ? "danger" : "primary"}
            onClick={() => {
              onDone(true);
            }}
          >
            {final ? t("runner.write.delete") : t("runner.write.execute")}
          </Button>
        </>
      }
    >
      {request === null ? null : (
        <>
          <dl className="dl write-confirm pk-confirm">
            <dt>{t("runner.write.connection")}</dt>
            <dd data-pk-confirm="integration">{request.connection}</dd>
            <dt>{t("runner.write.function")}</dt>
            <dd data-pk-confirm="function">{request.function}</dd>
            <dt>{t("runner.write.object")}</dt>
            <dd data-pk-confirm="object">{object ?? t("runner.write.noObject")}</dd>
          </dl>
          {final ? (
            <p className="write-confirm__final">
              {object === null ? t("runner.write.finalNoObject") : t("runner.write.finalText", { object })}
            </p>
          ) : null}
          {request.writeClass === "affects_others" ? (
            <p className="write-confirm__affects">
              {request.affects.length === 0
                ? t("runner.write.affectsUnnamed", { system: request.connection })
                : t("runner.write.affects", { affected: list(request.affects) })}
            </p>
          ) : null}
          {request.writeClass === "reversible" ? <p>{t("runner.write.reversible")}</p> : null}
        </>
      )}
    </Dialog>
  );
}
