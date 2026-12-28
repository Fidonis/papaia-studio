/** Button of the builder and the app page: QR code and address to open the app on one's own phone (ADR-0105). */
import { type ReactNode, useMemo, useState } from "react";

import { useRead } from "../../../api/queries";
import { Button } from "../../../components/Button";
import { useI18n } from "../../../i18n";
import { HomeScreenDialog } from "../../runner/HomeScreenDialog";
import { homeScreenOf } from "./HomeScreenSection";
import { manifestData, openManifest } from "./yamlDoc";

export interface PhoneButtonProps {
  readonly appId: string;
  readonly appSlug: string;
  readonly appName: string;
  /** Text of the draft's manifest: the look the author is choosing. */
  readonly manifest: string;
}

export function PhoneButton({ appId, appSlug, appName, manifest }: PhoneButtonProps): ReactNode {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const app = useRead("app", [appId]);
  const look = useMemo(() => {
    const opened = openManifest(manifest);
    return homeScreenOf(opened.problems.length > 0 ? undefined : manifestData(opened), appName);
  }, [manifest, appName]);
  return (
    <>
      <Button
        size="sm"
        icon="smartphone"
        onClick={() => {
          setOpen(true);
        }}
      >
        {t("manifestForm.homeScreen.phone")}
      </Button>
      <HomeScreenDialog
        open={open}
        app={{ slug: appSlug, home_screen: look }}
        unreleased={app.data?.current_release_id == null}
        onClose={() => {
          setOpen(false);
        }}
      />
    </>
  );
}
