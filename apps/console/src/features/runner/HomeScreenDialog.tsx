/**
 * "On the phone" (ADR-0105): how this app gets onto a home screen.
 *
 * On a phone: the browser's own installation where it offers one, else the
 * steps in the browser's menu. On a computer: a QR code and the address. It
 * says what does not work as plainly as what does: apps need a connection, and
 * a browser window inside another app cannot add anything.
 */
import { type ReactNode, useState } from "react";

import { useConfig } from "../../api/context";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { Alert } from "../../components/Feedback";
import { QrCode } from "../../components/QrCode";
import { useI18n } from "../../i18n";
import { appAddress, type HomeScreenApp, homeScreenIconUrl, homeScreenWay, type InstallOffer } from "./homeScreen";
import "./homeScreen.css";

export interface HomeScreenDialogProps {
  readonly open: boolean;
  readonly onClose: () => void;
  readonly app: Pick<HomeScreenApp, "slug" | "home_screen">;
  readonly offer?: InstallOffer;
  /** The app has no released version yet, so its address opens nothing (builder). */
  readonly unreleased?: boolean;
}

export function HomeScreenDialog({ open, onClose, app, offer, unreleased = false }: HomeScreenDialogProps): ReactNode {
  const { t } = useI18n();
  const { gatewayBase } = useConfig();
  const [copied, setCopied] = useState<"yes" | "no" | undefined>();
  const [declined, setDeclined] = useState(false);
  const { name, icon, color } = app.home_screen;
  const address = appAddress(app.slug);
  const way = homeScreenWay(navigator.userAgent, navigator.maxTouchPoints);
  const install = offer?.install;

  const copy = (
    <Button
      icon="copy"
      onClick={() => {
        navigator.clipboard.writeText(address).then(
          () => {
            setCopied("yes");
          },
          () => {
            setCopied("no");
          },
        );
      }}
    >
      {t("device.homeScreen.copy")}
    </Button>
  );
  const copyResult = (
    <p role="status" className="meta">
      {copied === undefined ? "" : t(copied === "yes" ? "device.homeScreen.copied" : "device.homeScreen.copyFailed")}
    </p>
  );

  let body: ReactNode;
  if (unreleased) {
    body = (
      <Alert tone="info">
        <p>{t("device.homeScreen.unreleased")}</p>
      </Alert>
    );
  } else if (offer?.installed === true) {
    body = (
      <Alert tone="success" live="polite">
        <p>{t("device.homeScreen.installed", { name })}</p>
      </Alert>
    );
  } else if (way === "desktop") {
    body = (
      <>
        <p>{t("device.homeScreen.scan")}</p>
        <QrCode text={address} label={t("device.homeScreen.qrLabel", { address })} />
        <p className="home-screen__address">{address}</p>
        <div className="btn-row">
          {copy}
          {install === undefined ? null : (
            <Button icon="monitor" onClick={() => void install()}>
              {t("device.homeScreen.installHere")}
            </Button>
          )}
        </div>
        {copyResult}
      </>
    );
  } else if (install !== undefined) {
    body = (
      <>
        <p>{t("device.homeScreen.offer")}</p>
        <Button
          variant="primary"
          icon="smartphone"
          onClick={() => {
            void install().then((accepted) => {
              setDeclined(!accepted);
            });
          }}
        >
          {t("device.homeScreen.install")}
        </Button>
      </>
    );
  } else if (way === "embedded") {
    body = (
      <>
        <Alert tone="warning">
          <p>{t("device.homeScreen.embedded")}</p>
        </Alert>
        {copy}
        {copyResult}
      </>
    );
  } else {
    body = (
      <>
        {declined ? <p role="status">{t("device.homeScreen.declined")}</p> : null}
        <ol className="home-screen__steps">
          {([1, 2, 3] as const).map((step) => (
            <li key={step}>{t(`device.homeScreen.${way}.step${String(step) as "1" | "2" | "3"}`, { name })}</li>
          ))}
        </ol>
        <p className="meta">{t(`device.homeScreen.${way}.note`)}</p>
        {copy}
        {copyResult}
      </>
    );
  }

  return (
    <Dialog open={open} title={t("device.homeScreen.title")} onClose={onClose}>
      <div className="home-screen">
        <div className="home-screen__look">
          <img className="home-screen__icon" src={homeScreenIconUrl(gatewayBase, icon, color, 192)} alt="" width={64} height={64} />
          <p className="home-screen__name">{name}</p>
        </div>
        {body}
        <p className="meta">{t("device.homeScreen.limits")}</p>
      </div>
    </Dialog>
  );
}
