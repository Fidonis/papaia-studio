/**
 * The shell's bar in the display view (ADR-0089). It replaces the frame bar
 * and, like it, sits outside the iframe: app code can neither hide nor cover
 * it. It is always visible, so the way out never depends on a gesture or a key
 * somebody has to know. Whoever runs an app with a language model still sees
 * the notice about the automated system (LLM-06).
 */
import type { ReactNode } from "react";

import { useRead } from "../../api/queries";
import type { AppLaunch } from "../../api/types";
import { Icon } from "../../components/Icon";
import { useI18n } from "../../i18n";
import { useOnline } from "../../lib/hooks";
import { useDisplayDocument, useFullscreen, useWakeLock } from "./displayView";
import { distinctPageTitle, needsLlmNotice } from "./FrameBar";
import "./runner.css";

export interface DisplayViewBarProps {
  readonly app: Pick<AppLaunch, "name" | "data_access"> & Partial<Pick<AppLaunch, "llm_notice">>;
  readonly pageTitle?: string | undefined;
  readonly onExit: () => void;
}

export function DisplayViewBar({ app, pageTitle, onExit }: DisplayViewBarProps): ReactNode {
  const { t } = useI18n();
  useDisplayDocument(true);
  const awake = useWakeLock();
  const fullscreen = useFullscreen();
  const online = useOnline();
  // The halt notice around the runner asks this every 10 seconds; the bar only
  // reads the outcome. Once the session has ended the same call answers 401,
  // which moves the console to the sign-in screen: the figures disappear
  // without waiting for the app's next read.
  const platform = useRead("platformHalt", []);
  const subtitle = distinctPageTitle(app.name, pageTitle);
  const stale = !online ? t("device.display.offline") : platform.isError ? t("device.display.unreachable") : null;

  return (
    <section className="frame-bar frame-bar--display" aria-label={t("device.display.label")}>
      <h1 className="frame-bar__title">
        {app.name}
        {subtitle === undefined ? null : <span className="frame-bar__meta"> · {subtitle}</span>}
      </h1>
      {needsLlmNotice(app) ? (
        <p className="frame-bar__notice" role="note">
          <Icon name="info" />
          <span>{t("runner.automatedNotice")}</span>
        </p>
      ) : null}
      {/* Always in the document, so a change is announced. */}
      <div role="status" className="frame-bar__connection">
        {stale === null ? null : (
          <p className="frame-bar__stale">
            <Icon name="wifi-off" />
            <span>{stale}</span>
          </p>
        )}
      </div>
      {awake ? null : <p className="frame-bar__meta">{t("device.display.mayTurnOff")}</p>}
      <div className="frame-bar__actions">
        {fullscreen.supported ? (
          <button type="button" className="btn btn--small" onClick={fullscreen.toggle}>
            <Icon name="monitor" />
            <span>{fullscreen.active ? t("device.display.leaveFullscreen") : t("device.display.fullscreen")}</span>
          </button>
        ) : null}
        <button type="button" className="btn btn--small" onClick={onExit}>
          <Icon name="x" />
          <span>{t("device.display.exit")}</span>
        </button>
      </div>
    </section>
  );
}
