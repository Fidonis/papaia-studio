/**
 * The frame bar (spec §3): the non-overlayable strip above every app. It is
 * rendered by the shell, outside the iframe, so app code cannot hide or fake
 * it. It tells the user which app and which version this is, who is
 * accountable, how far it has been reviewed, which data classes it uses and
 * whether some of its functions are unavailable to them, and offers "app
 * information" and "report problem".
 *
 * Apps with an `llm` permission (or the server's `llm_notice`) additionally
 * carry an always-visible notice that the user interacts with an automated
 * system (LLM-06, Art. 50(1) Regulation (EU) 2024/1689). It sits outside the
 * collapsible data summary so it can neither be overlooked nor removed by
 * the app.
 */
import { classes as kitClasses } from "@papaia/kit";
import { type ReactNode, useId, useState } from "react";
import { Link } from "react-router";

import { identityOf } from "../../api/contract02";
import type { AppLaunch } from "../../api/types";
import { Sheet } from "../../components/Dialog";
import { Icon } from "../../components/Icon";
import { AppStatusBadge, DataClassBadge, PlatformIdentityBadge, useDataClassLabel } from "../../components/Governance";
import { useI18n } from "../../i18n";
import { inFrame } from "../../lib/frame";
import { useMediaQuery } from "../../lib/hooks";
import { OfflineStatus } from "../offline/OfflineStatus";
import { summarizeDataAccess, usedClasses } from "./dataAccess";
import { useWayBack, wayBackLabel, wayBackPath } from "./wayBack";
import "./runner.css";

export interface FrameBarProps {
  readonly app: Pick<AppLaunch, "name" | "owner" | "team" | "status" | "data_access" | "frozen"> &
    Partial<Pick<AppLaunch, "release_number" | "llm_notice">>;
  /** Title the app set with `studio.ui.setTitle`; shown as a page subtitle only. */
  readonly pageTitle?: string | undefined;
  readonly onReportProblem: () => void;
  /** Opens the app information panel; the button is hidden without it. */
  readonly onOpenInfo?: () => void;
  /**
   * Kiosk session on a shared terminal (contract §5 S9): shows "Switch
   * person", which signs out and returns to the device's start page.
   */
  readonly onSwitchPerson?: () => void;
  /**
   * The person's star for this app (ADR-0063), rendered icon-only in the bar
   * or with its label in the phone sheet; absent: no star (kiosk).
   */
  readonly renderFavourite?: (withLabel: boolean) => ReactNode;
  /** How the app gets onto a home screen (ADR-0105); absent when it already runs from there, and on shared terminals. */
  readonly onHomeScreen?: () => void;
  /** Opens the display view (ADR-0089); absent where it makes no sense (kiosk, Flow task). */
  readonly onShowOnScreen?: () => void;
  /** Address of the app's security sheet ("Security & data protection"); absent on shared terminals. */
  readonly securityPath?: string;
}

/** Whether the frame bar must show the automated-system notice (LLM-06). */
export function needsLlmNotice(app: Pick<AppLaunch, "data_access"> & Partial<Pick<AppLaunch, "llm_notice">>): boolean {
  return app.llm_notice === true || app.data_access.some((item) => item.kind === "llm");
}

/** Whether any granted data access runs with the platform's rights instead of the person's (S5). */
export function usesPlatformIdentity(app: Pick<AppLaunch, "data_access">): boolean {
  return app.data_access.some((item) => item.granted && identityOf(item) === "platform");
}

/**
 * The screen title when it adds something to the app name; a block app's
 * single screen is often named like the app ("Defects · Defects").
 */
export function distinctPageTitle(appName: string, pageTitle: string | undefined): string | undefined {
  const title = pageTitle?.trim() ?? "";
  if (title === "") return undefined;
  const same = (a: string, b: string): boolean => a.localeCompare(b, undefined, { sensitivity: "base" }) === 0;
  return same(title, appName.trim()) ? undefined : title;
}

/** Width up to which the bar collapses into one line with a details button (phones, ADR-0063). */
export const COMPACT_QUERY = "(max-width: 40rem)";

export function FrameBar({ app, pageTitle, onReportProblem, onOpenInfo, onSwitchPerson, renderFavourite, onShowOnScreen, onHomeScreen, securityPath }: FrameBarProps): ReactNode {
  const tr = useI18n();
  const { t, tp } = tr;
  const wayBack = useWayBack();
  const [sheetOpen, setSheetOpen] = useState(false);
  const classLabel = useDataClassLabel();
  const id = useId();
  const compact = useMediaQuery(COMPACT_QUERY);
  const summary = summarizeDataAccess(app.data_access, t("runner.access.unnamed"));
  const classes = usedClasses(app.data_access);
  const denied = app.data_access.filter((item) => !item.granted).length;
  const subtitle = distinctPageTitle(app.name, pageTitle);

  const backContent = (
    <>
      <Icon name="chevron-left" />
      <span className={compact ? kitClasses.srOnly : undefined}>{wayBackLabel(tr, wayBack)}</span>
    </>
  );
  const back =
    wayBack.kind === "module" ? (
      <a href={wayBack.url} className="frame-bar__back">
        {backContent}
      </a>
    ) : (
      <Link to={wayBackPath(wayBack)} className="frame-bar__back">
        {backContent}
      </Link>
    );
  // Inside the kit frame the frame owns the page's one h1 (UXB-P11); the bar names the app without a heading.
  // On phones the frame's header makes room for the app (ADR-0105), so the heading is the bar's.
  const Title = inFrame() && !compact ? "p" : "h1";
  const title = (
    <Title className="frame-bar__title" id={`${id}-name`}>
      {app.name}
      {subtitle === undefined ? null : <span className="frame-bar__meta"> · {pageTitle}</span>}
    </Title>
  );
  const owner = (
    <p className="frame-bar__meta">
      {app.owner === null
        ? app.team
        : app.team === null
          ? t("runner.owner", { owner: app.owner.display_name })
          : t("runner.ownerTeam", { owner: app.owner.display_name, team: app.team })}
    </p>
  );
  const status = (
    <p className="frame-bar__meta frame-bar__status">
      <span className={kitClasses.srOnly}>{t("runner.statusLabel")} </span>
      <AppStatusBadge status={app.status} version={app.release_number} />
      {app.frozen ? <span> {t("runner.frozen")}</span> : null}
    </p>
  );
  // Never collapsed (LLM-06): visible without expanding anything, also on phones.
  const notice = needsLlmNotice(app) ? (
    <p className="frame-bar__notice" role="note">
      <Icon name="info" />
      <span>{t("runner.automatedNotice")}</span>
    </p>
  ) : null;
  const classList =
    classes.length === 0 ? null : (
      <div className="frame-bar__classes-wrap">
        <span className="frame-bar__meta" id={`${id}-classes`}>
          {t("frameUi.classesInUseShort")}
        </span>
        <ul className="frame-bar__classes" aria-labelledby={`${id}-classes`}>
          {classes.map((cls) => (
            <li key={cls}>
              <DataClassBadge value={cls} />
            </li>
          ))}
        </ul>
      </div>
    );
  const access = (
    <div className="frame-bar__access">
      {summary.highest === null ? (
        <p className="frame-bar__meta">{t("runner.access.none")}</p>
      ) : (
        <details>
          <summary>
            {tp("runner.access.summary", summary.lines.length, { highest: classLabel(summary.highest) })}
            {usesPlatformIdentity(app) ? (
              <>
                {" "}
                <PlatformIdentityBadge />
                <span className={kitClasses.srOnly}> {t("runner.dataAccess.platformIdentity")}</span>
              </>
            ) : null}
          </summary>
          <ul>
            {summary.lines.map((line, index) => (
              <li key={`${line.key}-${String(index)}`}>
                {t(line.key, line.params)} ({classLabel(line.dataClass)})
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
  const info =
    onOpenInfo === undefined ? null : (
      <button type="button" className="btn btn--small" onClick={onOpenInfo}>
        <Icon name={denied > 0 ? "triangle-alert" : "info"} />
        <span>{denied > 0 ? t("frameUi.infoWithLimits", { count: denied }) : t("frameUi.info")}</span>
      </button>
    );
  const report = (
    <button type="button" className="btn btn--small" onClick={onReportProblem}>
      <Icon name="flag" />
      <span>{t("runner.reportProblem")}</span>
    </button>
  );
  const showOnScreen =
    onShowOnScreen === undefined ? null : (
      <button type="button" className={compact ? "btn" : "btn btn--small"} onClick={onShowOnScreen}>
        <Icon name="monitor" />
        <span>{t("device.display.show")}</span>
      </button>
    );
  const homeScreen = (after?: () => void): ReactNode =>
    onHomeScreen === undefined ? null : (
      <button
        type="button"
        className={compact ? "btn" : "btn btn--small"}
        onClick={() => {
          after?.();
          onHomeScreen();
        }}
      >
        <Icon name="smartphone" />
        <span>{t(compact ? "device.homeScreen.add" : "device.homeScreen.action")}</span>
      </button>
    );
  const security =
    securityPath === undefined ? null : (
      <Link to={securityPath} className={compact ? "btn" : "btn btn--small"}>
        <Icon name="shield-check" />
        <span>{t("securitySheet.menu")}</span>
      </Link>
    );
  const switchPerson =
    onSwitchPerson === undefined ? null : (
      <button type="button" className="btn btn--kiosk btn--primary" onClick={onSwitchPerson}>
        <Icon name="log-out" />
        <span>{t("kiosk.switchPerson")}</span>
      </button>
    );

  if (compact) {
    // Phones (ADR-0063): a single line of about 48 px with the app name. The
    // offline state, the kiosk switch and the automated-system notice stay on
    // that line (the notice in short form, its full text for screen readers);
    // accountability, approval, data access and the actions open in a bottom
    // sheet, a native modal dialog that returns focus to the button.
    const close = (): void => {
      setSheetOpen(false);
    };
    const llm = needsLlmNotice(app);
    return (
      <section className="frame-bar frame-bar--compact" aria-labelledby={`${id}-name`}>
        <div className="frame-bar__line">
          {back}
          {title}
          {llm ? (
            <p className="frame-bar__notice frame-bar__notice--short" role="note">
              <Icon name="info" />
              <span aria-hidden="true">{t("frameUi.automatedShort")}</span>
              <span className={kitClasses.srOnly}>{t("runner.automatedNotice")}</span>
            </p>
          ) : null}
          <OfflineStatus />
          {switchPerson}
          <button
            type="button"
            className="btn btn--ghost btn--icon frame-bar__details-button"
            aria-haspopup="dialog"
            aria-expanded={sheetOpen}
            onClick={() => {
              setSheetOpen(true);
            }}
          >
            <Icon name={denied > 0 ? "triangle-alert" : "info"} />
            {denied > 0 ? (
              <span className="frame-bar__details-count" aria-hidden="true">
                {denied}
              </span>
            ) : null}
            <span className={kitClasses.srOnly}>
              {denied > 0 ? t("frameUi.detailsWithLimits", { count: denied }) : t("frameUi.details")} {t("frameUi.detailsAbout", { app: app.name })}
            </span>
          </button>
        </div>
        <Sheet open={sheetOpen} title={app.name} onClose={close} closeLabel={null}>
          <div className="frame-bar__sheet">
            {owner}
            {status}
            {llm ? (
              <p className="frame-bar__notice">
                <Icon name="info" />
                <span>{t("runner.automatedNotice")}</span>
              </p>
            ) : null}
            {classList}
            {access}
            <div className="frame-bar__actions">
              {homeScreen(close)}
              {renderFavourite?.(true)}
              {showOnScreen}
              {info === null ? null : (
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    close();
                    onOpenInfo?.();
                  }}
                >
                  <Icon name={denied > 0 ? "triangle-alert" : "info"} />
                  <span>{denied > 0 ? t("frameUi.infoWithLimits", { count: denied }) : t("frameUi.info")}</span>
                </button>
              )}
              {security}
              <button
                type="button"
                className="btn"
                onClick={() => {
                  close();
                  onReportProblem();
                }}
              >
                <Icon name="flag" />
                <span>{t("runner.reportProblem")}</span>
              </button>
            </div>
          </div>
        </Sheet>
      </section>
    );
  }

  return (
    <section className="frame-bar" aria-labelledby={`${id}-name`}>
      {back}
      <div className="frame-bar__identity">
        {title}
        {owner}
      </div>
      {status}
      {notice}
      {classList}
      {access}
      <div className="frame-bar__actions">
        <OfflineStatus />
        {renderFavourite?.(false)}
        {showOnScreen}
        {homeScreen()}
        {info}
        {security}
        {report}
        {switchPerson}
      </div>
    </section>
  );
}
