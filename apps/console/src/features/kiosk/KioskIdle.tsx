/**
 * Kiosk session chrome (contract §5 S9): the idle warning as an alert
 * dialog with "Continue", and "Switch person", which signs out at the
 * gateway (ending the IdP session too) and returns to the device's start page.
 */
import { type ReactNode, useCallback, useMemo } from "react";

import { useApi, useSession } from "../../api/context";
import { kioskOf } from "../../api/contract02";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { useI18n } from "../../i18n";
import { clearDeviceData } from "../../lib/deviceData";
import { type ActivitySignal, keepAliveInterval, SESSION_ENDING, throttled, useIdleCountdown } from "./idle";

/** Start page of a kiosk device. */
export const KIOSK_HOME = "/kiosk";

/** Signs out and returns to the kiosk start page, whatever the logout answer. */
export function useSwitchPerson(): () => void {
  const api = useApi();
  return useCallback(() => {
    // First the shell lets go of what it holds for the person (recording, speech).
    window.dispatchEvent(new Event(SESSION_ENDING));
    void Promise.all([api.logout().catch(() => undefined), clearDeviceData()]).finally(() => {
      window.location.assign(KIOSK_HOME);
    });
  }, [api]);
}

/** Kiosk settings of the current session, or `null` outside kiosk mode. */
export function useKiosk(): ReturnType<typeof kioskOf> {
  return kioskOf(useSession());
}

/**
 * The idle warning of a kiosk session. `activity` carries input from inside
 * the app frame (the runner's bridge), which never reaches this document.
 */
export function KioskIdleGuard({ activity }: { readonly activity?: ActivitySignal } = {}): ReactNode {
  const { t } = useI18n();
  const kiosk = useKiosk();
  const switchPerson = useSwitchPerson();
  const api = useApi();
  const idleSeconds = kiosk?.idle_seconds ?? null;
  // Activity the gateway does not see (input on the shell or in the app frame)
  // also refreshes the server session, which would otherwise end on its own idle timer.
  const keepAlive = useMemo(
    () => (idleSeconds === null ? undefined : throttled(() => void api.session().catch(() => undefined), keepAliveInterval(idleSeconds))),
    [api, idleSeconds],
  );
  const { secondsLeft, touch } = useIdleCountdown(idleSeconds, switchPerson, Date.now, activity, keepAlive);
  if (kiosk === null || secondsLeft === null) return null;
  return (
    <Dialog
      open
      role="alertdialog"
      title={t("kiosk.idleTitle")}
      description={t("kiosk.idleText", { seconds: secondsLeft })}
      onClose={touch}
      footer={
        <>
          <Button size="kiosk" onClick={switchPerson}>
            {t("kiosk.switchPerson")}
          </Button>
          <Button size="kiosk" variant="primary" onClick={touch}>
            {t("kiosk.continue")}
          </Button>
        </>
      }
    >
      <p className="kiosk-countdown" aria-hidden="true">
        {secondsLeft}
      </p>
    </Dialog>
  );
}
