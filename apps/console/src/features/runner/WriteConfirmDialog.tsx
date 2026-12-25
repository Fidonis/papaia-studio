/**
 * The shell's confirmation of a write into a connection (S-04 no. 3, STU-03-A3,
 * PLT-72; kit patterns 4 and 5).
 *
 * Shown by the shell outside the app frame: the app cannot draw, move or
 * press it. It names the connection, the function and the object; a delete
 * ("final") says that the object is deleted for good, a change that reaches
 * others names who. Focus starts on "Cancel", so Enter carries out nothing;
 * Escape, a click beside the dialog and "Cancel" all send nothing.
 *
 * The same dialog asks before every other effect once a model answer is in the
 * frame (ADR-0104): it names the target and shows what is written or sent,
 * both from the call, because either may come from that answer.
 */
import type { WriteConfirmRequest } from "@papaia-studio/sdk/bridge";
import { Fragment, type ReactNode, useRef } from "react";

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

const ACTIONS: Readonly<Record<string, "mail" | "webhook" | "flow" | "task" | "update" | "delete" | "assign">> = {
  "egress.mail": "mail",
  "egress.workflow": "webhook",
  "egress.flow": "flow",
  "flow.submit": "flow",
  "task.complete": "task",
  "store.update": "update",
  "store.delete": "delete",
  "store.assign": "assign",
};

/** Text key of an effect of the platform; `store.update/<table>` counts without its table. */
export function actionOf(operation: string): `runner.write.actions.${"mail" | "webhook" | "flow" | "task" | "update" | "delete" | "assign" | "other"}` {
  const [name = ""] = operation.split("/");
  return `runner.write.actions.${(Object.hasOwn(ACTIONS, name) ? ACTIONS[name] : undefined) ?? "other"}`;
}

export function WriteConfirmDialog({ request, appName, onDone }: WriteConfirmDialogProps): ReactNode {
  const { t, tp, list } = useI18n();
  const cancel = useRef<HTMLButtonElement>(null);
  const final = request?.writeClass === "final";
  const object = request?.object ?? null;
  const action = request?.operation === undefined ? undefined : t(actionOf(request.operation));
  const title =
    request === null
      ? ""
      : action !== undefined
        ? t("runner.write.modelTitle", { action })
        : final && object !== null
        ? t("runner.write.finalTitle", { object })
        : t("runner.write.title", { system: request.connection });

  return (
    <Dialog
      open={request !== null}
      title={title}
      description={t(action === undefined ? "runner.write.intro" : "runner.write.model", { app: appName })}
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
            <dt>{t(action === undefined ? "runner.write.connection" : "runner.write.target")}</dt>
            <dd data-pk-confirm="integration">
              {request.connection}
              {(request.connectionMore ?? 0) > 0 ? <strong className="write-confirm__more"> {tp("runner.write.recipientsMore", request.connectionMore ?? 0)}</strong> : null}
            </dd>
            <dt>{t(action === undefined ? "runner.write.function" : "runner.write.action")}</dt>
            <dd data-pk-confirm="function">{action ?? request.function}</dd>
            <dt>{t("runner.write.object")}</dt>
            <dd data-pk-confirm="object">
              {object ?? t("runner.write.noObject")}
              {(request.objectMore ?? 0) > 0 ? <strong className="write-confirm__more"> {tp("runner.write.conditionsMore", request.objectMore ?? 0)}</strong> : null}
            </dd>
          </dl>
          {request.details === undefined || request.details.length === 0 ? null : (
            <section className="write-confirm__content" aria-label={t("runner.write.content")}>
              <h3 className="eyebrow">{t("runner.write.content")}</h3>
              <dl className="dl">
                {request.details.map((detail) => (
                  <Fragment key={detail.name}>
                    <dt>{detail.name}</dt>
                    <dd>{detail.value}</dd>
                  </Fragment>
                ))}
              </dl>
              {(request.detailsMore ?? 0) > 0 ? <p className="meta">{tp("runner.write.contentMore", request.detailsMore ?? 0)}</p> : null}
            </section>
          )}
          {final ? (
            <p className="write-confirm__final">
              {object === null ? t("runner.write.finalNoObject") : t("runner.write.finalText", { object })}
            </p>
          ) : null}
          {request.writeClass === "affects_others" && action === undefined ? (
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
