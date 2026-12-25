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
import type { WriteConfirmRequest, WriteDetail } from "@papaia-studio/sdk/bridge";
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

type Words = Pick<ReturnType<typeof useI18n>, "t" | "date" | "dateTime">;

/** Name of a detail: the shell's own word, the label of the app's screens, else the technical name. */
function nameOf(detail: WriteDetail, t: Words["t"]): string {
  if (detail.kind === "assignee" || detail.kind === "unassigned") return t("runner.write.assignee");
  if (detail.kind === "link") return t("runner.write.link");
  return detail.label ?? detail.name;
}

/** Value of a detail as people read it, and the stored value beside it where the words could mislead. */
function valueOf(detail: WriteDetail, { t, date, dateTime }: Words): { readonly text: string; readonly raw?: string } {
  switch (detail.kind) {
    case "unassigned":
      return { text: t("runner.write.nobody") };
    case "yes":
    case "no":
      return { text: t(`runner.write.${detail.kind}`) };
    case "date":
      return { text: date(`${detail.value}T00:00:00`) || detail.value };
    case "datetime":
      return { text: dateTime(detail.value) || detail.value };
    case "photo":
      return { text: t("runner.write.photo"), raw: detail.value };
    default:
      return detail.text === undefined ? { text: detail.value } : { text: detail.text, raw: detail.value };
  }
}

export function WriteConfirmDialog({ request, appName, onDone }: WriteConfirmDialogProps): ReactNode {
  const { t, tp, list, date, dateTime } = useI18n();
  const cancel = useRef<HTMLButtonElement>(null);
  const final = request?.writeClass === "final";
  const object = request?.object ?? null;
  const entryTitle = request?.objectTitle;
  // The table an effect of the platform writes into; its label stands above.
  const table = request?.operation?.startsWith("store.") === true ? request.operation.split("/")[1] : undefined;
  const action = request?.operation === undefined ? undefined : t(actionOf(request.operation));
  const title =
    request === null
      ? ""
      : action !== undefined
        ? t("runner.write.modelTitle", { action })
        : final && object !== null
        ? t("runner.write.finalTitle", { object: entryTitle ?? object })
        : t("runner.write.title", { system: request.connection });

  return (
    <Dialog
      open={request !== null}
      title={title}
      description={t(action === undefined ? "runner.write.intro" : request?.reason === "changed" ? "runner.write.changed" : "runner.write.model", { app: appName })}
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
              {table === undefined || table === request.connection ? request.connection : (
                <>
                  <bdi>{request.connection}</bdi>
                  <span className="write-confirm__name">{table}</span>
                </>
              )}
              {(request.connectionMore ?? 0) > 0 ? <strong className="write-confirm__more"> {tp("runner.write.recipientsMore", request.connectionMore ?? 0)}</strong> : null}
            </dd>
            <dt>{t(action === undefined ? "runner.write.function" : "runner.write.action")}</dt>
            <dd data-pk-confirm="function">{action ?? request.function}</dd>
            <dt>{t("runner.write.object")}</dt>
            <dd data-pk-confirm="object">
              {entryTitle === undefined ? (object ?? t("runner.write.noObject")) : (
                <>
                  <bdi>{entryTitle}</bdi>
                  {object === null ? null : <span className="write-confirm__name">{object}</span>}
                </>
              )}
              {(request.objectMore ?? 0) > 0 ? <strong className="write-confirm__more"> {tp("runner.write.conditionsMore", request.objectMore ?? 0)}</strong> : null}
            </dd>
          </dl>
          {request.details === undefined || request.details.length === 0 ? null : (
            <section className="write-confirm__content" aria-label={t("runner.write.content")}>
              <h3 className="eyebrow">{t("runner.write.content")}</h3>
              <dl className="dl">
                {request.details.map((detail, index) => {
                  const value = valueOf(detail, { t, date, dateTime });
                  const name = nameOf(detail, t);
                  return (
                    <Fragment key={index}>
                      <dt>
                        <bdi>{name}</bdi>
                        {/* The name stays: a label alone could hide where a value lands. Whom an entry goes to is no column. */}
                        {name !== detail.name && detail.kind !== "assignee" && detail.kind !== "unassigned" ? <span className="write-confirm__name">{detail.name}</span> : null}
                      </dt>
                      <dd>
                        <bdi>{value.text}</bdi>
                        {value.raw === undefined ? null : <span className="write-confirm__name">{value.raw}</span>}
                        {detail.more === undefined ? null : <strong className="write-confirm__more"> {tp("runner.write.valueMore", detail.more)}</strong>}
                      </dd>
                    </Fragment>
                  );
                })}
              </dl>
              {(request.detailsMore ?? 0) > 0 ? <p className="meta">{tp("runner.write.contentMore", request.detailsMore ?? 0)}</p> : null}
            </section>
          )}
          {final ? (
            <p className="write-confirm__final">
              {object === null ? t("runner.write.finalNoObject") : t("runner.write.finalText", { object: entryTitle ?? object })}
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
