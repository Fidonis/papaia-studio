/**
 * Kiosk shell pages (contract §5 S9).
 *
 * `/kiosk` is the full-screen start page of a shared terminal. Signed out,
 * it shows the device's name and location (so people know which terminal
 * they stand at) and one large "Sign in" button: the gateway always asks the IdP for a
 * fresh sign-in on an enrolled device (badge, passkey or code), so the next
 * person never inherits the previous one. Signed in, it shows large tiles of
 * the apps this device may start (the server limits the catalogue) and
 * "Switch person". Signed in, the terminal also shows the tenant's branding
 * (name, tagline, logo and accent colour, ADR-0059); the gateway lets a kiosk
 * session read only the effective branding, never its administration.
 *
 * `/kiosk/enrol` binds a browser to a registered device with the one-time
 * code an administrator reads out; it works without a session.
 *
 * The signed-out views render above the router (the session gate has no
 * router), so they use plain links.
 */
import { useMutation } from "@tanstack/react-query";
import { type SubmitEvent, type ReactNode, useEffect, useState } from "react";

import { useApi, useSession } from "../../api/context";
import type { KioskDeviceInfo } from "../../api/contract02";
import { describeError } from "../../api/errors";
import { staleTimeOf } from "../../api/queries";
import { Button } from "../../components/Button";
import { BrandMark } from "../../components/BrandMark";
import { Alert, EmptyState, ErrorState, LoadingBlock } from "../../components/Feedback";
import { TextField } from "../../components/Form";
import { Icon } from "../../components/Icon";
import { LoadMore } from "../../components/LoadMore";
import { useI18n } from "../../i18n";
import { BrandingProvider, useBranding } from "../../lib/branding";
import { useFrameTitle } from "../../lib/frameHeader";
import { usePagedQuery } from "../../lib/pagedQuery";
import { runnerPath } from "../catalog/AppCard";
import { KIOSK_HOME, KioskIdleGuard, useKiosk, useSwitchPerson } from "./KioskIdle";
import "./kiosk.css";

/** Enrolment codes as issued: two groups of four letters or digits. */
export const ENROLMENT_CODE = /^[A-Z0-9]{4}-[A-Z0-9]{4}$/u;

/** Example of an enrolment code in the hint and the error text, shown verbatim. */
export const ENROLMENT_CODE_EXAMPLE = "ABCD-1234";

/** Normalises what a person types (spaces, lower case, missing dash). */
export function normaliseCode(input: string): string {
  const compact = input.toUpperCase().replace(/[^A-Z0-9]/gu, "");
  return compact.length === 8 ? `${compact.slice(0, 4)}-${compact.slice(4)}` : compact;
}

/** The tenant's name and logo above a signed-in kiosk page (not a link: there is no shell). */
export function KioskBrand(): ReactNode {
  const brand = useBranding();
  return (
    <div className="brand kiosk__brand" data-testid="kiosk-brand">
      {brand.logoUrl === null ? <BrandMark /> : <img className="brand__logo" src={brand.logoUrl} alt="" width={32} height={32} />}
      <span className="brand__text">
        <span className="brand__name">{brand.name}</span>
        {brand.tagline === "" ? null : <span className="brand__byline">{brand.tagline}</span>}
      </span>
    </div>
  );
}

function KioskFrame({ title, brand = false, children }: { readonly title: string; readonly brand?: boolean; readonly children: ReactNode }): ReactNode {
  // Inside the kit frame the frame's heading carries the title (UXB-P11).
  const framed = useFrameTitle(title);
  return (
    <div id="main" className="kiosk" tabIndex={-1}>
      <div className="kiosk__inner">
        {brand ? <KioskBrand /> : null}
        {framed ? null : <h1 className="kiosk__title">{title}</h1>}
        {children}
      </div>
    </div>
  );
}

export function KioskEnrolPage(): ReactNode {
  const tr = useI18n();
  const { t } = tr;
  const api = useApi();
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | undefined>();
  const enrol = useMutation({ mutationFn: (value: string) => api.enrolKiosk(value) });
  const submit = (e: SubmitEvent): void => {
    e.preventDefault();
    const value = normaliseCode(code);
    if (!ENROLMENT_CODE.test(value)) {
      setError(t("kiosk.codeInvalid", { example: ENROLMENT_CODE_EXAMPLE }));
      return;
    }
    setError(undefined);
    enrol.mutate(value);
  };
  return (
    <KioskFrame title={t("kiosk.enrolTitle")}>
      {enrol.isSuccess ? (
        <div className="stack">
          <Alert tone="success" live="polite">
            <p>{t("kiosk.enrolled")}</p>
          </Alert>
          <a className="btn btn--primary btn--kiosk" href={KIOSK_HOME}>
            {t("kiosk.toStart")}
          </a>
        </div>
      ) : (
        <form className="stack" onSubmit={submit} noValidate>
          <p>{t("kiosk.enrolIntro")}</p>
          <TextField label={t("kiosk.code")} hint={t("kiosk.codeHint", { example: ENROLMENT_CODE_EXAMPLE })} value={code} onChange={setCode} required maxLength={12} {...(error === undefined ? {} : { error })} />
          {enrol.isError ? (
            <Alert tone="danger" live="assertive">
              <p>{describeError(tr, enrol.error).text}</p>
            </Alert>
          ) : null}
          <Button type="submit" variant="primary" size="kiosk" busy={enrol.isPending}>
            {t("kiosk.enrol")}
          </Button>
        </form>
      )}
    </KioskFrame>
  );
}

/**
 * Name and location of this browser's enrolled device, or `null` when it is
 * not enrolled (the gateway answers 404) or cannot be asked.
 *
 * Kept in component state, not in the query cache: the signed-out page is
 * shown after the session check answered 401, and the shell clears the whole
 * cache on every 401 so a former person's answers cannot linger. The device's
 * name is not personal data and must survive that.
 */
function useDeviceInfo(): KioskDeviceInfo | null {
  const api = useApi();
  const [info, setInfo] = useState<KioskDeviceInfo | null>(null);
  useEffect(() => {
    let live = true;
    api.kioskDeviceInfo().then(
      (value) => {
        if (live) setInfo(value);
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [api]);
  return info;
}

/** "Hall 3 · Shipping" or just the name when no location is set. */
export function deviceLine(info: KioskDeviceInfo): string {
  const location = info.location.trim();
  return location === "" ? info.device_name : `${info.device_name} · ${location}`;
}

/** Signed-out start page of a kiosk device. */
export function KioskSignedOut({ href }: { readonly href: string }): ReactNode {
  const { t } = useI18n();
  const device = useDeviceInfo();
  return (
    <KioskFrame title={t("kiosk.welcome")}>
      {device === null ? null : (
        <p className="kiosk__device" data-testid="kiosk-device">
          <Icon name="monitor" />
          <span>{t("kiosk.deviceAt", { device: deviceLine(device) })}</span>
        </p>
      )}
      <p className="kiosk__lead">{t("kiosk.signInIntro")}</p>
      <a className="btn btn--primary btn--kiosk kiosk__signin" href={href}>
        <Icon name="key-round" />
        <span>{t("kiosk.signIn")}</span>
      </a>
    </KioskFrame>
  );
}

/** Signed-in start page: the device's apps as large tiles, in the tenant's branding. */
export function KioskHomePage(): ReactNode {
  return (
    <BrandingProvider>
      <KioskHome />
    </BrandingProvider>
  );
}

function KioskHome(): ReactNode {
  const { t, tp } = useI18n();
  const api = useApi();
  const session = useSession();
  const kiosk = useKiosk();
  const switchPerson = useSwitchPerson();
  // Every page of the device's apps: the catalog answers one page at a time.
  const apps = usePagedQuery(["catalog", { kiosk: true }], (pageToken) => api.catalog(pageToken === undefined ? {} : { page_token: pageToken }), { staleTime: staleTimeOf("catalog") });
  return (
    <KioskFrame brand title={kiosk === null ? t("kiosk.notKiosk") : kiosk.device_name}>
      <div className="row row--between kiosk__who">
        <p className="kiosk__lead">{t("kiosk.signedInAs", { name: session.user.display_name })}</p>
        <Button size="kiosk" icon="log-out" onClick={switchPerson}>
          {t("kiosk.switchPerson")}
        </Button>
      </div>
      {kiosk === null ? (
        <Alert tone="info">
          <p>{t("kiosk.notKioskText")}</p>
        </Alert>
      ) : null}
      {apps.isPending ? <LoadingBlock lines={3} /> : null}
      {apps.isError ? <ErrorState error={apps.error} onRetry={() => void apps.refetch()} /> : null}
      {apps.isSuccess ? (
        apps.items.length === 0 ? (
          <EmptyState>{(kiosk?.assigned_apps ?? 0) > 0 ? tp("kiosk.noAppsForYou", kiosk?.assigned_apps ?? 0) : t("kiosk.noApps")}</EmptyState>
        ) : (
          <>
            <ul className="kiosk__tiles">
              {apps.items.map((app) => (
                <li key={app.id}>
                  <a className="kiosk__tile" href={runnerPath(app.slug)}>
                    <Icon name="app-window" size={32} />
                    <span>{app.name}</span>
                  </a>
                </li>
              ))}
            </ul>
            <LoadMore query={apps} />
          </>
        )
      ) : null}
      <KioskIdleGuard />
    </KioskFrame>
  );
}

/**
 * The view the session gate shows on kiosk paths when nobody is signed in,
 * or `null` for every other path (they get the normal sign-in screen).
 */
export function kioskPublicView(pathname: string | undefined, loginHref: string): ReactNode {
  // Test doubles and some embedded browsers omit `pathname`; then nothing is public.
  if (pathname === undefined) return null;
  const path = pathname.replace(/\/+$/u, "");
  if (path === `${KIOSK_HOME}/enrol`) return <KioskEnrolPage />;
  if (path === KIOSK_HOME) return <KioskSignedOut href={loginHref} />;
  return null;
}

