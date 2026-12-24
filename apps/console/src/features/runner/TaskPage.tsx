/**
 * A Flow task served by a Studio app: `/tasks/:taskId` (target `studio:task`, S-18).
 *
 * The gateway asks Flow, with the person's token, whether the person is an
 * assignee and which app serves the step. Only then the app starts, with a
 * frame bound to this one task; the app reads the task context itself. A
 * person who is not assigned sees a refusal and none of the step's data.
 *
 * A deputy reaches the page with `?deputy=1` (the task list of the person they
 * stand in for). Flow does not let a deputy decide in an app yet, so a refusal
 * says exactly that instead of "not assigned to you".
 */
import { type ReactNode, useEffect, useRef } from "react";
import { useParams, useSearchParams } from "react-router";

import type { FlowTaskRef } from "../../api/types";
import { ApiError } from "../../api/http";
import { useRead } from "../../api/queries";
import { LinkButton } from "../../components/Button";
import { ErrorState, Loading } from "../../components/Feedback";
import { Illustration } from "../../components/Illustration";
import { useI18n } from "../../i18n";
import { focusFrameHeading, useFrameTitle } from "../../lib/frameHeader";
import { LaunchFailure } from "./LaunchFailure";
import { RunnerView } from "./RunnerPage";
import { WayBackProvider } from "./wayBack";

/** Flow's task ids (integers). */
const TASK_ID = /^[0-9]{1,18}$/u;

/** The refusal or failure of opening a task, in plain language. */
export function TaskRefusal({ error, deputy = false, onRetry }: { readonly error: unknown; readonly deputy?: boolean; readonly onRetry?: () => void }): ReactNode {
  const tr = useI18n();
  const heading = useRef<HTMLHeadingElement>(null);
  const forbidden = error instanceof ApiError && (error.status === 403 || error.status === 404 || error.status === 400);
  const done = error instanceof ApiError && error.reasonCodes.includes("flow_task_done");

  // Inside the kit frame the frame's heading carries the title (UXB-P11).
  const framed = useFrameTitle(tr.t("runner.task.unavailable"));
  useEffect(() => {
    if (framed) {
      focusFrameHeading();
      return;
    }
    document.title = `${tr.t("runner.task.unavailable")} – ${tr.t("app.name")}`;
    heading.current?.focus();
  }, [framed, tr]);

  // Any other failure is Flow's or the way to it: pattern 8 names Flow.
  let text: ReactNode = <ErrorState error={error} target="flow" {...(onRetry === undefined ? {} : { onRetry })} />;
  if (done) {
    text = <p>{tr.core("gateway.flow_task_done")}</p>;
  } else if (forbidden) {
    text = <p>{deputy ? tr.t("frameUi.taskDeputy") : tr.core("gateway.flow_task_not_assigned")}</p>;
  }
  return (
    <div id="main" className="runner__notice launch-failure">
      <Illustration name={forbidden ? "locked" : "error"} />
      {framed ? null : (
        <h1 ref={heading} tabIndex={-1}>
          {tr.t("runner.task.unavailable")}
        </h1>
      )}
      {text}
      <div className="btn-row">
        <LinkButton to="/tasks" variant="primary" icon="list-checks">
          {tr.t("runner.task.backToTasks")}
        </LinkButton>
      </div>
    </div>
  );
}

/** Starts the app that serves the task, once Flow confirmed the assignment. */
function TaskApp({ taskId, appRef }: { readonly taskId: string; readonly appRef: string }): ReactNode {
  const tr = useI18n();
  const launch = useRead("launch", [appRef]);
  if (launch.isPending) {
    return (
      <div id="main" className="runner__notice">
        <Loading label={tr.t("runner.loading")} />
      </div>
    );
  }
  if (launch.isError) {
    return <LaunchFailure error={launch.error} onRetry={() => void launch.refetch()} />;
  }
  return <RunnerView key={`${launch.data.app_id}@${launch.data.release_id}#${taskId}`} launch={launch.data} taskId={taskId} />;
}

/** Route component. Whoever opens a task without another origin goes back to the task list. */
export function TaskPage(): ReactNode {
  const { taskId = "" } = useParams();
  return (
    <WayBackProvider key={taskId} fallback="tasks">
      <OpenedTask taskId={taskId} />
    </WayBackProvider>
  );
}

function OpenedTask({ taskId }: { readonly taskId: string }): ReactNode {
  const [query] = useSearchParams();
  const deputy = query.get("deputy") === "1";
  const tr = useI18n();
  const valid = TASK_ID.test(taskId);
  const task = useRead("flowTask", [taskId], { enabled: valid, retry: false });

  const framed = useFrameTitle(tr.t("runner.task.loading"));
  useEffect(() => {
    if (!framed) document.title = `${tr.t("runner.task.loading")} – ${tr.t("app.name")}`;
  }, [framed, tr]);

  if (!valid) {
    return <TaskRefusal error={new ApiError(404, { code: "not_found" })} />;
  }
  if (task.isPending) {
    return (
      <div id="main" className="runner__notice">
        <Loading label={tr.t("runner.task.loading")} />
      </div>
    );
  }
  if (task.isError) {
    return <TaskRefusal error={task.error} deputy={deputy} onRetry={() => void task.refetch()} />;
  }
  if (task.data.state !== "open") {
    return <TaskRefusal error={new ApiError(409, { code: "conflict", reason_codes: ["flow_task_done"] })} />;
  }
  const served = task.data as FlowTaskRef;
  const app = served.app_ref ?? served.app_slug;
  // Flow names no app of this Studio: nothing here can serve the step.
  if (app === null || app === "") return <TaskRefusal error={new ApiError(404, { code: "not_found" })} />;
  return <TaskApp taskId={task.data.task_id} appRef={app} />;
}
