/**
 * Fixed notice of the platform-wide emergency halt (spec S-06 no. 3, PLT-61).
 *
 * While the platform's host command holds the halt, the gateway refuses every
 * write, send, delete, model call and flow start; reading stays possible. Every
 * console surface shows the same notice: the shell pages (`AppLayout`) and the
 * full-screen surfaces outside it, the app runner, the Flow task page and the
 * kiosk pages (`HaltSurface`). The text is the gateway's fixed message
 * (`gateway.platform_halt`), so the console says exactly what a refused call
 * says. The flag is asked every 10 seconds, well within the 60 seconds the
 * platform allows for the notice. The notice is a hint only: the gateway
 * enforces the halt on every call, whatever this page shows.
 */
import type { ReactNode } from "react";
import { Outlet } from "react-router";

import { serverMessage } from "../api/errors";
import { useRead } from "../api/queries";
import { Alert } from "../components/Feedback";
import { useI18n } from "../i18n";
import { cx } from "../lib/cx";

/** How often the console asks whether the halt is active. */
export const HALT_POLL_MS = 10_000;

/** Whether the platform halt is active, as far as the gateway answers. */
function usePlatformHalt(): { readonly active: boolean; readonly messageKey: string | undefined } {
  const halt = useRead("platformHalt", [], { refetchInterval: HALT_POLL_MS });
  return { active: halt.data?.active === true, messageKey: halt.data?.message_key };
}

function HaltAlert({ messageKey, className }: { readonly messageKey: string | undefined; readonly className?: string }): ReactNode {
  const tr = useI18n();
  const text = (messageKey === undefined ? null : serverMessage(tr, messageKey)) ?? tr.t("platformHalt.fallback");
  return (
    <Alert tone="danger" title={tr.t("platformHalt.title")} live="assertive" className={cx("platform-halt", className)}>
      <p>{text}</p>
    </Alert>
  );
}

/** The notice inside the shell's content column; nothing without a halt. */
export function PlatformHaltNotice(): ReactNode {
  const halt = usePlatformHalt();
  return halt.active ? <HaltAlert messageKey={halt.messageKey} /> : null;
}

/**
 * Layout route for the full-screen surfaces outside the shell (runner, Flow
 * task, kiosk). During a halt the notice sits above the surface and stays in
 * view; the surface keeps the rest of the screen. The wrapper and the outlet
 * keep their place in the tree whether or not a halt is active, so a running
 * app's frame is not reloaded when the halt starts or ends.
 */
export function HaltSurface(): ReactNode {
  const halt = usePlatformHalt();
  return (
    <div className={cx("halt-surface", halt.active && "halt-surface--active")}>
      {halt.active ? <HaltAlert messageKey={halt.messageKey} className="platform-halt--surface" /> : null}
      <Outlet />
    </div>
  );
}
