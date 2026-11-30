/**
 * Permanent notice in single-domain mode (modul-studio S-08 Nr. 7, E-20).
 *
 * Without a second domain the app host lies below the console's base domain:
 * apps share the site with the platform. Every page of the console then shows
 * this notice at the top, with risk and remedy. It has role `status` and no
 * control that closes or hides it; with a second domain it is not rendered.
 * The same wording is the `warn` of `doctor studio_app_domain`.
 *
 * The notice informs; it is not a control. The protections of this mode
 * (host-bound cookies, an app host without cookies, writes from app hosts
 * refused by the gateway) are enforced on the server.
 */
import { classes } from "@papaia/kit";
import { type ReactNode, useId } from "react";


import { useConfig } from "../api/context";
import { Icon } from "../components/Icon";
import { useI18n } from "../i18n";
import { cx } from "../lib/cx";

/** Operations handbook section on the app domain (`HANDBOOK_URL` in `papaia_studio_core.app_domain`). */
export const APP_DOMAIN_HANDBOOK_URL = "https://github.com/Fidonis/papaia-studio/blob/main/docs/operations/app-domain.md";

/** Example of a second domain in the remedy; the wording of S-08 Nr. 7 shows it verbatim. */
export const APP_DOMAIN_EXAMPLE = "<name>-apps.<tld>";

export function AppDomainNotice(): ReactNode {
  const { t } = useI18n();
  const config = useConfig();
  const titleId = useId();
  if (config.appDomainMode !== "single-domain") return null;
  return (
    <section className="app-domain-notice" aria-labelledby={titleId}>
      <div className={cx(classes.alert, "alert", "alert--warning")} data-pk-tone="warning" role="status" aria-labelledby={titleId}>
        <Icon name="triangle-alert" className={cx(classes.icon, "alert__icon")} />
        <div className="alert__body">
          <p className="alert__title" id={titleId}>
            {t("appDomain.title")}
          </p>
          <p>{t("appDomain.risk")}</p>
          <p>
            {t("appDomain.remedy", { example: APP_DOMAIN_EXAMPLE })}{" "}
            <a href={APP_DOMAIN_HANDBOOK_URL} rel="noreferrer">
              {t("appDomain.handbook")}
            </a>
          </p>
        </div>
      </div>
    </section>
  );
}
