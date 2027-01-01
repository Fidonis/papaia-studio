/**
 * Platform-wide workflows: which apps use which workflows of papaia Flow and
 * in which direction, with filters. Helps to find what a change to a workflow
 * affects. Administrators, reviewers and compliance readers see every app; a
 * person with the build right sees their own apps. Where Flow decides which
 * workflow uses an app, one call asks Flow as the person (ADR-0123).
 */
import { type ReactNode, useMemo, useState } from "react";
import { Link } from "react-router";
import { useRead } from "../../api/queries";
import { EmptyState } from "../../components/Feedback";
import { SelectField, TextField } from "../../components/Form";
import { PageHeader } from "../../components/PageHeader";
import { TableWrap } from "../../components/TableWrap";
import { useI18n } from "../../i18n";
import { ClassPill, QueryView } from "../admin/shared/ui";
import { classOf, type FlowDirection, filterRows, MAX_ASKED_APPS, titlesOf, usesAsked, usesFor, workflowsOf } from "./links";
import { Button } from "../../components/Button";
import { DataCell, MyWorkflowRequests, RequestWorkflowDialog, WorkflowCell } from "./ProcessesSection";
import "./processes.css";

export function ProcessesPage(): ReactNode {
  const { t, locale } = useI18n();
  const query = useRead("flowLinks", []);
  const processes = useRead("flowProcesses", [], { retry: false });
  const console = processes.data?.console ?? null;
  const titles = useMemo(() => titlesOf(processes.data?.items, locale), [processes.data?.items, locale]);
  const [text, setText] = useState("");
  const [direction, setDirection] = useState<FlowDirection | "">("");
  const [workflow, setWorkflow] = useState("");
  const [asking, setAsking] = useState(false);
  const items = useMemo(() => query.data ?? [], [query.data]);
  // The apps whose links Flow decides, in the order of the list; more than one call takes are left to the earlier words.
  const asked = useMemo(() => items.flatMap((app) => usesAsked(app) ?? []).slice(0, MAX_ASKED_APPS), [items]);
  const uses = useRead("flowAppUses", [asked], { enabled: asked.length > 0, retry: false });
  const linkConsole = uses.data?.console ?? console;
  const rows = useMemo(() => filterRows(items, { query: text, direction, workflow }), [items, text, direction, workflow]);
  return (
    <div className="stack processes">
      <PageHeader
        title={t("processes.overview.title")}
        intro={t("processes.overview.intro")}
        actions={
          <Button variant="secondary" onClick={() => { setAsking(true); }}>
            {t("processes.wish.action")}
          </Button>
        }
      />
      {asking ? <RequestWorkflowDialog appName="" onClose={() => { setAsking(false); }} /> : null}
      <div className="processes__filters">
        <TextField label={t("processes.overview.search")} hint={t("processes.overview.searchHint")} type="search" value={text} onChange={setText} />
        <SelectField
          label={t("processes.direction")}
          value={direction}
          onChange={(value) => { setDirection(value === "app_starts" || value === "flow_uses" ? value : ""); }}
          emptyLabel={t("processes.overview.allDirections")}
          options={[
            { value: "app_starts", label: t("processes.directions.app_starts") },
            { value: "flow_uses", label: t("processes.directions.flow_uses") },
          ]}
        />
        <SelectField
          label={t("processes.workflow")}
          value={workflow}
          onChange={setWorkflow}
          emptyLabel={t("processes.overview.allWorkflows")}
          options={workflowsOf(items).map((name) => ({ value: name, label: titles.get(name) ?? name }))}
        />
      </div>
      <QueryView query={query}>
        {() =>
          rows.length === 0 ? (
            <EmptyState>{t("processes.overview.empty")}</EmptyState>
          ) : (
            <div className="stack-sm">
              <p className="meta" aria-live="polite">{t("processes.overview.count", { count: rows.length })}</p>
              <TableWrap label={t("processes.overview.title")}>
                <table className="table processes__table">
                  <thead>
                    <tr>
                      <th scope="col">{t("processes.app")}</th>
                      <th scope="col">{t("processes.workflow")}</th>
                      <th scope="col">{t("processes.direction")}</th>
                      <th scope="col">{t("processes.data")}</th>
                      <th scope="col">{t("processes.dataClass")}</th>
                      <th scope="col">{t("processes.runsAs")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map(({ app, link }, index) => (
                      <tr key={`${app.app_id}-${String(index)}`}>
                        <td><Link to={`/apps/${encodeURIComponent(app.app_id)}`}>{app.name}</Link></td>
                        <td><WorkflowCell link={link} console={linkConsole} uses={usesFor(link, app.app_id, uses.data)} titles={titles} /></td>
                        <td>{t(`processes.directions.${link.direction}`)}</td>
                        <td><DataCell link={link} /></td>
                        <td><ClassPill value={classOf(link)} /></td>
                        <td>{t(`processes.runsAsValues.${link.runs_as}`)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableWrap>
            </div>
          )
        }
      </QueryView>
      <MyWorkflowRequests />
    </div>
  );
}
