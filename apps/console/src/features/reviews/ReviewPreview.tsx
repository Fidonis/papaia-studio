/**
 * The version under review on sample data (usability review): a decider sees
 * the app before reading code.
 *
 * Only block apps get it. Their screens are declarative; the console renders
 * them with the builder's canvas (its own vetted block runtime) on generated
 * sample rows, so no gateway is called, no real data is shown and nothing the
 * author wrote is executed. Entries made here stay on the page. A version with
 * its own code is not run outside the sandbox before approval; the page says
 * so and points to the code.
 *
 * In its own chunk, like the simple workspace: the block runtime loads only
 * when somebody opens the preview.
 */
import { type ReactNode, useState } from "react";

import { Button } from "../../components/Button";
import { useI18n } from "../../i18n";
import { Canvas, type Device } from "../builder/simple/Canvas";
import type { Screens } from "../builder/simple/model";

const DEVICES: readonly Device[] = ["desktop", "tablet", "phone"];

export function ReviewPreviewCanvas({ screens }: { readonly screens: Screens }): ReactNode {
  const { t } = useI18n();
  const [screenId, setScreenId] = useState(screens.screens[0]?.id ?? "");
  const [device, setDevice] = useState<Device>("desktop");
  return (
    <div className="stack-sm review-preview">
      <div className="btn-row" role="group" aria-label={t("review.previewDevice")}>
        {DEVICES.map((d) => (
          <Button key={d} size="sm" variant={d === device ? "primary" : "secondary"} aria-pressed={d === device} onClick={() => { setDevice(d); }}>
            {t(`review.previewDevices.${d}`)}
          </Button>
        ))}
      </div>
      <div className="review-preview__frame">
        <Canvas
          screens={screens}
          screenId={screenId}
          selected={undefined}
          device={device}
          interactive
          onSelect={() => undefined}
          onScreenChange={setScreenId}
        />
      </div>
    </div>
  );
}

export default ReviewPreviewCanvas;
