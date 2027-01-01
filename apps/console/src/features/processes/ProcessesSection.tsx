/**
 * The workflows of one app: every link with papaia Flow, derived from the release.
 *
 * Used in the app's settings (release in force) and on the review page (release
 * under review). Self-contained: its own query, texts and styles. Where Flow
 * decides which workflow uses the app, Flow's answer for the person names them
 * (ADR-0123); a Flow before 0.4 keeps the earlier words.
 */
import { type ReactNode, useState } from "react";
import { errorText } from "../../api/errors";
import type { FlowAppUses, FlowWorkflowRequest } from "../../api/gateway";
import { ApiError } from "../../api/http";
import { useRead, useWrite } from "../../api/queries";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { Alert, Badge, EmptyState } from "../../components/Feedback";
import { SelectField, TextArea, TextField } from "../../components/Form";
import { TableWrap } from "../../components/TableWrap";
import { useToast } from "../../components/Toasts";
import { useI18n } from "../../i18n";
import { ClassPill, QueryView } from "../admin/shared/ui";
import { useProcesses } from "../builder/processes/api";
import { classOf, fieldLine, type FlowLink, type FlowUsesView, libraryUrl, titlesOf, usesAsked, usesFor, wishText, workflowUrl } from "./links";
import "./processes.css";

export interface ProcessesSectionProps {
  readonly appId: string;
  /** The release under review; without it the release in force. */
  readonly releaseId?: string;
  /** Offer "Ablauf anfragen" (the app's settings, not the review). */
  readonly offerRequest?: boolean;
  readonly headingLevel?: 2 | 3;
}

/** The workflows Flow names for a link it decides, each as a link to Flow's page. */
function FlowUses({ view, console }: { readonly view: FlowUsesView & { readonly state: "ready" }; readonly console: string | null | undefined }): ReactNode {
  const { t } = useI18n();
  if (view.uses.length === 0) return <span className="meta">{t("processes.usesNone")}</span>;
  return (
    <ul className="processes__uses">
      {view.uses.map((use) => {
        const href = workflowUrl(console, use.workflow);
        // People read the title; the technical name stays reachable as a tooltip.
        const label = use.title.trim() === "" ? use.workflow : use.title;
        return (
          <li key={use.workflow}>
            {href === null ? (
              <span title={use.workflow}>{label}</span>
            ) : (
              <a href={href} target="_blank" rel="noopener noreferrer" title={use.workflow} aria-label={t("processes.openInFlowLabel", { name: label })}>
                {label}
              </a>
            )}
            {use.has_active ? null : <Badge tone="neutral">{t("processes.usesInactive")}</Badge>}
            {use.assigns === "run" ? <span className="meta">{t("processes.usesAtRun")}</span> : null}
          </li>
        );
      })}
      {view.truncated ? <li className="meta">{t("processes.usesMore")}</li> : null}
    </ul>
  );
}

/** The link to Flow's page of the workflow, or the reason why there is none. */
export function WorkflowCell({ link, console, uses, titles }: { readonly link: FlowLink; readonly console: string | null | undefined; readonly uses?: FlowUsesView | undefined; readonly titles?: ReadonlyMap<string, string> | undefined }): ReactNode {
  const { t } = useI18n();
  const name = link.workflow ?? link.target;
  if (name === null) {
    return uses?.state === "ready" ? <FlowUses view={uses} console={console} /> : <span className="meta">{t("processes.setInFlow")}</span>;
  }
  const href = workflowUrl(console, link.workflow);
  // The title the person knows from Flow; the technical name only where none is known.
  const title = titles?.get(link.workflow ?? "") ?? titles?.get(link.target ?? "");
  const shown = title === undefined ? <code>{name}</code> : <span title={name}>{title}</span>;
  return (
    <span className="processes__workflow">
      {href === null ? (
        shown
      ) : (
        <a href={href} target="_blank" rel="noopener noreferrer" aria-label={t("processes.openInFlowLabel", { name: title ?? name })}>
          {shown}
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

export function LinksTable({ links, console, label, appId, uses, titles }: { readonly links: readonly FlowLink[]; readonly console: string | null | undefined; readonly label: string; readonly appId: string; readonly uses: FlowAppUses | undefined; readonly titles?: ReadonlyMap<string, string> | undefined }): ReactNode {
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
            <tr key={`${link.kind}-${link.target ?? ""}-${link.table ?? ""}-${String(index)}`}>
              <td><WorkflowCell link={link} console={uses?.console ?? console} uses={usesFor(link, appId, uses)} titles={titles} /></td>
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
  const { t, locale } = useI18n();
  const query = useRead("appFlowLinks", [appId, releaseId]);
  const processes = useRead("flowProcesses", [], { retry: false });
  const console = processes.data?.console ?? null;
  const titles = titlesOf(processes.data?.items, locale);
  const asked = query.data === undefined ? null : usesAsked(query.data);
  const uses = useRead("flowAppUses", [asked === null ? [] : [asked]], { enabled: asked !== null, retry: false });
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
            <LinksTable links={data.links} console={console} label={t("processes.title")} appId={appId} uses={uses.data} titles={titles} />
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
      {asking ? (
        <RequestWorkflowDialog
          appName={query.data?.name ?? ""}
          app={query.data === undefined ? undefined : { id: query.data.app_id, slug: query.data.slug, name: query.data.name }}
          onClose={() => { setAsking(false); }}
        />
      ) : null}
    </section>
  );
}

const STATE_TONES = { open: "neutral", accepted: "info", declined: "warning", done: "success" } as const;

/** The person's own requests for workflows and what became of them (ADR-0123). */
export function WorkflowRequestsList({ items, console }: { readonly items: readonly FlowWorkflowRequest[]; readonly console: string | null }): ReactNode {
  const { t, date } = useI18n();
  // The app a request came from, by name; Flow keeps only its id. Apps of others stay unnamed.
  const mine = useRead("myApps", [], { enabled: items.some((item) => item.app_id !== null) });
  const appNames = new Map((mine.data?.items ?? []).map((app) => [app.id, app.name] as const));
  if (items.length === 0) return <p className="meta">{t("processes.requests.none")}</p>;
  return (
    <ul className="processes__requests">
      {items.map((item) => {
        const href = item.workflow === null ? null : workflowUrl(console, item.workflow.name);
        const appName = item.app_id === null ? undefined : appNames.get(item.app_id);
        return (
          <li key={item.id} className="stack-xs">
            <span className="processes__request-head">
              <strong>{item.title}</strong> <Badge tone={STATE_TONES[item.state]}>{t(`processes.requests.states.${item.state}`)}</Badge>
            </span>
            {appName === undefined ? null : <span className="meta">{t("processes.requests.forApp", { app: appName })}</span>}
            {item.created_at === null ? null : <span className="meta">{t("processes.requests.sentOn", { date: date(item.created_at) })}</span>}
            {item.reason === null ? null : (
              <span className="processes__reason">{t(item.state === "declined" ? "processes.requests.reason" : "processes.requests.note", { reason: item.reason })}</span>
            )}
            {item.state !== "done" ? null : item.workflow === null ? (
              <span className="meta">{t("processes.requests.doneHidden")}</span>
            ) : (
              <span className="meta">
                {t("processes.requests.doneWith")}{" "}
                {href === null ? item.workflow.title : <a href={href} target="_blank" rel="noopener noreferrer">{item.workflow.title}</a>}
              </span>
            )}
          </li>
        );
      })}
    </ul>
  );
}

/** "Meine Anfragen": shown where Flow takes requests; nothing while it does not. */
export function MyWorkflowRequests({ headingLevel = 2 }: { readonly headingLevel?: 2 | 3 }): ReactNode {
  const { t } = useI18n();
  const mine = useRead("flowWorkflowRequests", [], { retry: false });
  const data = mine.data;
  if (data?.state !== "ready" || data.items.length === 0) return null;
  const Heading = headingLevel === 2 ? "h2" : "h3";
  return (
    <section className="card stack-sm" aria-labelledby="flow-requests-mine">
      <Heading id="flow-requests-mine">{t("processes.requests.title")}</Heading>
      <WorkflowRequestsList items={data.items} console={data.console} />
    </section>
  );
}

function unsupportedAnswer(error: unknown): boolean {
  return error instanceof ApiError && error.reasonCodes.includes("flow_requests_unsupported");
}

/**
 * "Ablauf anfragen": an existing workflow is asked for with the enabling request
 * of ADR-0092 (a task for platform administrators); a missing one goes to papaia
 * Flow as a request of the person (ADR-0123), where the people who build
 * workflows decide. A Flow before 0.4 takes no request: the text is copied then.
 */
export function RequestWorkflowDialog({ appName, app, onClose }: { readonly appName: string; readonly app?: { readonly id: string; readonly slug: string; readonly name: string } | undefined; readonly onClose: () => void }): ReactNode {
  const tr = useI18n();
  const { t, locale } = tr;
  const toast = useToast();
  const processes = useProcesses();
  const list = useRead("flowProcesses", [], { retry: false });
  const mine = useRead("flowWorkflowRequests", [], { retry: false });
  const request = useWrite("requestFlowEnabling");
  const submit = useWrite("submitWorkflowRequest");
  const open = processes.items.filter((p) => p.target === null && !p.requested);
  const [workflow, setWorkflow] = useState("");
  const [title, setTitle] = useState("");
  const [inputs, setInputs] = useState("");
  const [outputs, setOutputs] = useState("");
  const [note, setNote] = useState("");
  const [key, setKey] = useState(() => crypto.randomUUID());
  const [unsupported, setUnsupported] = useState(false);
  const library = libraryUrl(list.data?.console);
  const text = wishText({ app: appName, inputs, outputs, note }, { app: t("processes.app"), inputs: t("processes.wish.inputs"), outputs: t("processes.wish.outputs"), note: t("processes.wish.note") });
  const sending = mine.data?.state === "ready" && !unsupported;
  const send = (): void => {
    submit.mutate([{ title: title.trim(), description: text, key, ...(app === undefined ? {} : { app }) }], {
      onSuccess: () => {
        toast.show(t("processes.wish.sent"), "success");
        setTitle("");
        setInputs("");
        setOutputs("");
        setNote("");
        setKey(crypto.randomUUID());
      },
      onError: (error) => {
        if (unsupportedAnswer(error)) setUnsupported(true);
      },
    });
  };
  return (
    <Dialog open title={t("processes.wish.title")} description={t("processes.wish.intro")} onClose={onClose} size="md">
      <div className="stack">
        <h3>{t("processes.wish.existingTitle")}</h3>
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
        <p className="meta">{sending ? t("processes.wish.sendIntro") : t("processes.wish.missingIntro")}</p>
        {sending ? <TextField label={t("processes.wish.requestTitle")} hint={t("processes.wish.requestTitleHint")} value={title} onChange={setTitle} required maxLength={200} /> : null}
        <TextArea label={t("processes.wish.inputs")} hint={t("processes.wish.inputsHint")} value={inputs} onChange={setInputs} rows={2} maxLength={1000} />
        <TextArea label={t("processes.wish.outputs")} hint={t("processes.wish.outputsHint")} value={outputs} onChange={setOutputs} rows={2} maxLength={1000} />
        <TextArea label={t("processes.wish.note")} value={note} onChange={setNote} rows={3} maxLength={1800} />
        {submit.isError && !unsupportedAnswer(submit.error) ? <Alert tone="danger">{errorText(tr, submit.error)}</Alert> : null}
        {unsupported ? <Alert tone="info">{t("processes.wish.notTaken")}</Alert> : null}
        <div className="processes__actions">
          {sending ? (
            <Button disabled={title.trim() === "" || submit.isPending} onClick={send}>
              {t("processes.wish.send")}
            </Button>
          ) : (
            <Button
              variant="secondary"
              onClick={() => {
                void navigator.clipboard.writeText(text).then(() => { toast.show(t("processes.wish.copied"), "success"); });
              }}
            >
              {t("processes.wish.copy")}
            </Button>
          )}
          {library === null ? null : (
            <a className="btn btn--secondary" href={library} target="_blank" rel="noopener noreferrer">
              {t("processes.wish.library")}
            </a>
          )}
        </div>
        {sending && mine.data !== undefined ? (
          // No landmark of its own: the page behind the dialog may list the same requests.
          <div className="stack-sm">
            <h3>{t("processes.requests.title")}</h3>
            <WorkflowRequestsList items={mine.data.items} console={mine.data.console} />
          </div>
        ) : null}
      </div>
    </Dialog>
  );
}
