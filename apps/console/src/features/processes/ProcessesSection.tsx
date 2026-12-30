/**
 * "Prozesse" of one app: every link with papaia Flow, derived from the release.
 *
 * Used in the app's settings (release in force) and on the review page (release
 * under review). Self-contained: its own query, texts and styles.
 */
import { type ReactNode, useState } from "react";
import { useRead, useWrite } from "../../api/queries";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { Alert, Badge, EmptyState } from "../../components/Feedback";
import { SelectField, TextArea } from "../../components/Form";
import { TableWrap } from "../../components/TableWrap";
import { useToast } from "../../components/Toasts";
import { useI18n } from "../../i18n";
import { ClassPill, QueryView } from "../admin/shared/ui";
import { useProcesses } from "../builder/processes/api";
import { classOf, fieldLine, type FlowLink, libraryUrl, wishText, workflowUrl } from "./links";
import "./processes.css";

export interface ProcessesSectionProps {
  readonly appId: string;
  /** The release under review; without it the release in force. */
  readonly releaseId?: string;
  /** Offer "Ablauf anfragen" (the app's settings, not the review). */
  readonly offerRequest?: boolean;
  readonly headingLevel?: 2 | 3;
}

/** The link to Flow's page of the workflow, or the reason why there is none. */
export function WorkflowCell({ link, console }: { readonly link: FlowLink; readonly console: string | null | undefined }): ReactNode {
  const { t } = useI18n();
  const name = link.workflow ?? link.target;
  if (name === null) return <span className="meta">{t("processes.setInFlow")}</span>;
  const href = workflowUrl(console, link.workflow);
  return (
    <span className="processes__workflow">
      {href === null ? (
        <code>{name}</code>
      ) : (
        <a href={href} target="_blank" rel="noopener noreferrer" aria-label={t("processes.openInFlowLabel", { workflow: name })}>
          <code>{name}</code>
        </a>
      )}
      {link.enabled || link.direction === "flow_uses" ? null : (
        <Badge tone="warning">{t("processes.notEnabled")}</Badge>
      )}
    </span>
  );
}

/** Which data goes over, in the words of the section. */
export function DataCell({ link }: { readonly link: FlowLink }): ReactNode {
  const { t } = useI18n();
  const line = fieldLine(link, { typed: t("processes.typed"), link: t("processes.entryLink"), person: t("processes.person") });
  return (
    <span className="stack-xs">
      <span>{t(`processes.kinds.${link.kind}`)}</span>
      {link.table === null ? null : <span className="meta">{t("processes.table", { table: link.table })}</span>}
      {line === "" ? null : <span className="meta processes__fields">{line}</span>}
      {link.reads_runs ? <span className="meta">{t("processes.readsRuns")}</span> : null}
    </span>
  );
}

export function LinksTable({ links, console, label }: { readonly links: readonly FlowLink[]; readonly console: string | null | undefined; readonly label: string }): ReactNode {
  const { t } = useI18n();
  return (
    <TableWrap label={label}>
      <table className="table processes__table">
        <thead>
          <tr>
            <th scope="col">{t("processes.workflow")}</th>
            <th scope="col">{t("processes.direction")}</th>
            <th scope="col">{t("processes.data")}</th>
            <th scope="col">{t("processes.dataClass")}</th>
            <th scope="col">{t("processes.runsAs")}</th>
          </tr>
        </thead>
        <tbody>
          {links.map((link, index) => (
            // Links have no id of their own; the order is the release's and stable.
            // eslint-disable-next-line react/no-array-index-key
            <tr key={`${link.kind}-${link.target ?? ""}-${link.table ?? ""}-${String(index)}`}>
              <td><WorkflowCell link={link} console={console} /></td>
              <td>{t(`processes.directions.${link.direction}`)}</td>
              <td><DataCell link={link} /></td>
              <td><ClassPill value={classOf(link)} /></td>
              <td>{t(`processes.runsAsValues.${link.runs_as}`)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableWrap>
  );
}

export function ProcessesSection({ appId, releaseId, offerRequest = false, headingLevel = 2 }: ProcessesSectionProps): ReactNode {
  const { t } = useI18n();
  const query = useRead("appFlowLinks", [appId, releaseId]);
  const processes = useRead("flowProcesses", [], { retry: false });
  const console = processes.data?.console ?? null;
  const Heading = headingLevel === 2 ? "h2" : "h3";
  const [asking, setAsking] = useState(false);
  return (
    <section aria-labelledby={`processes-${appId}`} className="card stack-sm processes">
      <Heading id={`processes-${appId}`}>{t("processes.title")}</Heading>
      <p className="meta">{releaseId === undefined ? t("processes.intro") : t("processes.introReview")}</p>
      <QueryView query={query} isEmpty={(data) => data.links.length === 0} empty={<EmptyState>{t("processes.none")}</EmptyState>}>
        {(data) => (
          <div className="stack-sm">
            {data.manifest_only ? <Alert tone="info">{t("processes.manifestOnly")}</Alert> : null}
            <LinksTable links={data.links} console={console} label={t("processes.title")} />
          </div>
        )}
      </QueryView>
      {offerRequest ? (
        <p className="processes__wish">
          <span>{t("processes.wish.question")}</span>{" "}
          <Button variant="secondary" size="sm" onClick={() => { setAsking(true); }}>
            {t("processes.wish.action")}
          </Button>
        </p>
      ) : null}
      {asking ? <RequestWorkflowDialog appName={query.data?.name ?? ""} onClose={() => { setAsking(false); }} /> : null}
    </section>
  );
}

/**
 * "Ablauf anfragen": an existing workflow is asked for with the enabling request
 * of ADR-0092 (a task for platform administrators); a missing one is described
 * for the administration of papaia Flow, which sets up workflows.
 */
export function RequestWorkflowDialog({ appName, onClose }: { readonly appName: string; readonly onClose: () => void }): ReactNode {
  const { t, locale } = useI18n();
  const toast = useToast();
  const processes = useProcesses();
  const list = useRead("flowProcesses", [], { retry: false });
  const request = useWrite("requestFlowEnabling");
  const open = processes.items.filter((p) => p.target === null && !p.requested);
  const [workflow, setWorkflow] = useState("");
  const [inputs, setInputs] = useState("");
  const [outputs, setOutputs] = useState("");
  const [note, setNote] = useState("");
  const library = libraryUrl(list.data?.console);
  const text = wishText({ app: appName, inputs, outputs, note }, { app: t("processes.app"), inputs: t("processes.wish.inputs"), outputs: t("processes.wish.outputs"), note: t("processes.wish.note") });
  return (
    <Dialog open title={t("processes.wish.title")} description={t("processes.wish.intro")} onClose={onClose} size="md">
      <div className="stack">
        {processes.state === "ready" || processes.state === "loading" ? (
          open.length === 0 ? (
            processes.state === "ready" ? <p className="meta">{t("processes.wish.noneToEnable")}</p> : null
          ) : (
            <div className="stack-sm">
              <SelectField
                label={t("processes.wish.existing")}
                value={workflow}
                onChange={setWorkflow}
                emptyLabel={t("processes.wish.existingEmpty")}
                options={open.map((p) => ({ value: p.workflow, label: p.title[locale].trim() || p.workflow }))}
              />
              <div>
                <Button
                  disabled={workflow === "" || request.isPending}
                  onClick={() => {
                    request.mutate([workflow], { onSuccess: () => { toast.show(t("processes.wish.requested"), "success"); setWorkflow(""); } });
                  }}
                >
                  {t("processes.wish.request")}
                </Button>
              </div>
            </div>
          )
        ) : (
          <Alert tone="info">{t("processes.wish.flowAbsent")}</Alert>
        )}
        <h3>{t("processes.wish.missingTitle")}</h3>
        <p className="meta">{t("processes.wish.missingIntro")}</p>
        <TextArea label={t("processes.wish.inputs")} hint={t("processes.wish.inputsHint")} value={inputs} onChange={setInputs} rows={2} maxLength={1000} />
        <TextArea label={t("processes.wish.outputs")} hint={t("processes.wish.outputsHint")} value={outputs} onChange={setOutputs} rows={2} maxLength={1000} />
        <TextArea label={t("processes.wish.note")} value={note} onChange={setNote} rows={3} maxLength={2000} />
        <div className="processes__actions">
          <Button
            variant="secondary"
            onClick={() => {
              void navigator.clipboard?.writeText(text).then(() => { toast.show(t("processes.wish.copied"), "success"); });
            }}
          >
            {t("processes.wish.copy")}
          </Button>
          {library === null ? null : (
            <a className="btn btn--secondary" href={library} target="_blank" rel="noopener noreferrer">
              {t("processes.wish.library")}
            </a>
          )}
        </div>
      </div>
    </Dialog>
  );
}
