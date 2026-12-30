/**
 * Fixed notices about the whole platform: the emergency halt (spec S-06 no. 3,
 * PLT-61) and a running update (ADR-0100).
 *
 * While the platform's host command holds the halt, the gateway refuses every
 * write, send, delete, model call and flow start; reading stays possible. While
 * the platform is updated it refuses what changes or sends something, for a few
 * minutes. Every console surface shows the same notice: the shell pages
 * (`AppLayout`) and the full-screen surfaces outside it, the app runner, the
 * Flow task page and the kiosk pages (`HaltSurface`). The text is the gateway's
 * fixed message (`gateway.platform_halt`, `gateway.platform_update`), so the
 * console says exactly what a refused call says. The flags are asked about every
 * 10 seconds, well within the 60 seconds the platform allows for the notice. The
 * notice is a hint only: the gateway decides on every call, whatever this page
 * shows.
 *
 * The halt is urgent (red, announced at once); an update is routine (a quiet
 * line, announced politely) and gives way to the halt.
 */
import type { ReactNode } from "react";
import { Outlet } from "react-router";

import { serverMessage } from "../api/errors";
import { useRead } from "../api/queries";
import { Alert } from "../components/Feedback";
import { useI18n } from "../i18n";
import { cx } from "../lib/cx";

/**
 * How often the console asks whether halt or update is on: 9 to 11 seconds,
 * drawn once per page, so that pages opened or reconnected together drift apart.
 */
export const HALT_POLL_MS = 9_000 + Math.floor(Math.random() * 2_000);
/** An open app asks for itself and passes the answer on (`appStop.ts`); this notice then only stands in. */
const STAND_IN_MS = 1.5 * HALT_POLL_MS;

interface PlatformStop {
  readonly kind: "halt" | "update";
  readonly messageKey: string | undefined;
}

/** What stops the platform right now, as far as the gateway answers. */
function usePlatformStop(): PlatformStop | null {
  const { data } = useRead("platformHalt", [], {
    refetchInterval: (query) => (query.state.data?.app_stopped === undefined ? HALT_POLL_MS : STAND_IN_MS),
  });
  if (data?.active === true) return { kind: "halt", messageKey: data.message_key };
  if (data?.update === true) return { kind: "update", messageKey: data.update_message_key };
  return null;
}

function StopNotice({ stop, className }: { readonly stop: PlatformStop; readonly className?: string }): ReactNode {
  const tr = useI18n();
  const text = stop.messageKey === undefined ? null : serverMessage(tr, stop.messageKey);
  if (stop.kind === "update") {
    return (
      <Alert key="update" tone="info" live="polite" className={cx("platform-halt", "platform-update", className)}>
        <p>{text ?? tr.t("platformUpdate.text")}</p>
      </Alert>
    );
  }
  return (
    <Alert key="halt" tone="danger" title={tr.t("platformHalt.title")} live="assertive" className={cx("platform-halt", className)}>
      <p>{text ?? tr.t("platformHalt.fallback")}</p>
    </Alert>
  );
}

/** The notice inside the shell's content column; nothing while the platform works. */
export function PlatformHaltNotice(): ReactNode {
  const stop = usePlatformStop();
  return stop === null ? null : <StopNotice stop={stop} />;
}

/**
 * Layout route for the full-screen surfaces outside the shell (runner, Flow
 * task, kiosk). While something stops the platform the notice sits above the
 * surface and stays in view; the surface keeps the rest of the screen. The
 * wrapper and the outlet keep their place in the tree in every state, so a
 * running app's frame is not reloaded when a halt or an update starts or ends.
 */
export function HaltSurface(): ReactNode {
  const stop = usePlatformStop();
  return (
    <div className={cx("halt-surface", stop !== null && "halt-surface--active")}>
      {stop === null ? null : <StopNotice stop={stop} className="platform-halt--surface" />}
      <Outlet />
    </div>
  );
}
