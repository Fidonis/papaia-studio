/**
 * The shell's recording dialog (ADR-0090).
 *
 * An app asks with `studio.media.listen()`; the bridge calls the runner's
 * `listen` host hook, which opens this dialog. The app frame never gets the
 * microphone (its `allow` attribute and the app host's Permissions-Policy
 * deny it); only the shell origin may use it.
 *
 * Nothing is recorded before the person presses "Start recording". An app may
 * ask at any moment, also while somebody types in it: the dialog opens with the
 * focus on its title, and the button takes a press only after a short time and
 * never from a key that is held down, so that a key meant for the app does not
 * open the microphone. The same button stops; the recording also ends at `maxSeconds`. Cancelling, a hidden
 * page, a closed dialog and unmounting discard it. The audio lives in memory
 * until the platform has answered and is never offered again: after a failure
 * the person records anew.
 *
 * A person who speaks touches nothing, so at a shared terminal an open
 * recording and its recognition count as activity (`onActive`, ADR-0115):
 * otherwise the idle warning would cover the dialog after ten seconds and the
 * session could end before the recording arrives. It is bounded, because a
 * recording stops at `maxSeconds` and each one needs a press.
 */
import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";

import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { Alert } from "../../components/Feedback";
import { useI18n } from "../../i18n";
import { RECORDING_ACTIVITY_MS } from "../kiosk/idle";
import { browserRecorder, type RecorderDeps, RecordError, type RecordFailure, type Recording, startRecording } from "./recorder";

export interface ListenDialogProps {
  /** Open while a request is pending. */
  readonly request: { readonly maxSeconds: number } | null;
  readonly appName: string;
  /**
   * Has the recording turned into text. Resolves `true` when the request is
   * answered, `false` when nothing was understood; rejects when the person may
   * try again. `signal` aborts when the person cancels.
   */
  readonly onRecorded: (audio: Blob, signal: AbortSignal) => Promise<boolean>;
  readonly onCancel: () => void;
  /** Called while a recording or its recognition is under way (kiosk idle timer). */
  readonly onActive?: (() => void) | undefined;
  /** Microphone access; tests inject a fake. */
  readonly deps?: RecorderDeps | undefined;
}

type Phase = "ready" | "starting" | "recording" | "recognising";
type Notice = RecordFailure | "nothing" | "hidden" | "recognition";

/** A press right after the dialog appeared was meant for what was there before. */
const ARM_MS = 500;

const LEVEL_STEPS = [0.05, 0.15, 0.25, 0.35, 0.45, 0.55, 0.65, 0.75, 0.85, 0.95];

export function ListenDialog({ request, appName, onRecorded, onCancel, onActive, deps }: ListenDialogProps): ReactNode {
  const { t } = useI18n();
  const open = request !== null;
  const maxSeconds = request?.maxSeconds ?? 15;
  const microphone = deps ?? browserRecorder();
  const recording = useRef<Recording | null>(null);
  /** Aborted when the attempt is over: a late microphone or answer then changes nothing. */
  const attempt = useRef<AbortController | null>(null);
  const [phase, setPhase] = useState<Phase>("ready");
  const [notice, setNotice] = useState<Notice | null>(null);
  const [level, setLevel] = useState(0);
  const [armed, setArmed] = useState(false);
  const [secondsLeft, setSecondsLeft] = useState(maxSeconds);

  const release = useCallback(() => {
    attempt.current?.abort();
    attempt.current = null;
    recording.current?.discard();
    recording.current = null;
  }, []);

  // Another request, or none, starts from the beginning (state derived during render) ...
  const [current, setCurrent] = useState(request);
  if (current !== request) {
    setCurrent(request);
    setArmed(false);
    setPhase("ready");
    setNotice(null);
    setLevel(0);
  }
  // ... and the microphone never stays on behind it.
  useEffect(() => release, [request, release]);
  useEffect(() => {
    if (request === null) return undefined;
    const timer = setTimeout(() => {
      setArmed(true);
    }, ARM_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [request]);

  // Nobody sees the recording state of a hidden page, so nothing is recorded there.
  useEffect(() => {
    if (!open) return undefined;
    const onHide = (): void => {
      if (document.visibilityState !== "hidden" || attempt.current === null) return;
      // The text of a finished recording may still arrive; only the microphone matters here.
      if (recording.current === null && phase === "recognising") return;
      release();
      setPhase("ready");
      setLevel(0);
      setNotice("hidden");
    };
    document.addEventListener("visibilitychange", onHide);
    return () => {
      document.removeEventListener("visibilitychange", onHide);
    };
  }, [open, phase, release]);

  // Speaking is working: the kiosk idle timer must not run out meanwhile.
  const active = useRef(onActive);
  useEffect(() => {
    active.current = onActive;
  }, [onActive]);
  const busy = open && phase !== "ready";
  useEffect(() => {
    if (!busy) return undefined;
    active.current?.();
    const timer = setInterval(() => active.current?.(), RECORDING_ACTIVITY_MS);
    return () => {
      clearInterval(timer);
    };
  }, [busy]);

  useEffect(() => {
    if (phase !== "recording") return undefined;
    const end = Date.now() + maxSeconds * 1000;
    const timer = setInterval(() => {
      setSecondsLeft(Math.max(0, Math.ceil((end - Date.now()) / 1000)));
    }, 250);
    return () => {
      clearInterval(timer);
    };
  }, [phase, maxSeconds]);

  const record = async (): Promise<void> => {
    if (microphone === undefined) {
      setNotice("missing");
      return;
    }
    release();
    const mine = new AbortController();
    const { signal } = mine;
    attempt.current = mine;
    setNotice(null);
    setLevel(0);
    setSecondsLeft(maxSeconds);
    setPhase("starting");
    let failure: Notice = "failed";
    try {
      const started = await startRecording(microphone, { maxSeconds, signal, onLevel: setLevel });
      if (started === null) return;
      recording.current = started;
      setPhase("recording");
      const audio = await started.result;
      if (audio === null || signal.aborted) return;
      recording.current = null;
      setLevel(0);
      setPhase("recognising");
      failure = "recognition";
      if (audio.size > 0 && (await onRecorded(audio, signal))) return;
      failure = "nothing";
    } catch (error) {
      if (error instanceof RecordError) failure = error.reason;
    }
    // Aborted while waiting: the dialog is closed or already shows the next attempt.
    if (signal.aborted) return;
    recording.current = null;
    attempt.current = null;
    setPhase("ready");
    setNotice(failure);
  };

  const cancel = (): void => {
    release();
    onCancel();
  };

  const live = phase === "recording";
  return (
    <Dialog
      open={open}
      title={t("device.listen.title", { app: appName })}
      description={t("device.listen.intro", { app: appName })}
      onClose={cancel}
      dismissible={false}
      closeLabel={t("device.listen.cancel")}
      size="sm"
    >
      {notice === null ? null : (
        <Alert tone="warning" live="assertive">
          <p>{t(`device.listen.errors.${notice}`)}</p>
        </Alert>
      )}
      <div className="listen" data-phase={phase}>
        {/* One button for start and stop, so the focus stays where it is. */}
        <Button
          size="lg"
          variant={live ? "danger" : "primary"}
          icon={live ? "circle" : "circle-dot"}
          busy={phase === "starting" || phase === "recognising"}
          aria-disabled={armed ? undefined : true}
          onKeyDown={(event) => {
            if (event.repeat) event.preventDefault();
          }}
          onClick={() => {
            if (!armed) return;
            if (live) recording.current?.stop();
            else if (phase === "ready") void record();
          }}
        >
          {live ? t("device.listen.stop") : t("device.listen.start")}
        </Button>
        <p role="status" className="listen__state">
          {live ? <span className="listen__dot" aria-hidden="true" /> : null}
          {phase === "ready" ? t("device.listen.ready", { seconds: maxSeconds }) : t(`device.listen.${phase}`)}
        </p>
        {live ? (
          <div className="listen__meter" aria-hidden="true">
            <span className="listen__level" data-testid="listen-level">
              {LEVEL_STEPS.map((step) => (
                <span key={step} className={level >= step ? "listen__bar listen__bar--on" : "listen__bar"} />
              ))}
            </span>
            <span>{t("device.listen.secondsLeft", { seconds: secondsLeft })}</span>
          </div>
        ) : null}
      </div>
    </Dialog>
  );
}
