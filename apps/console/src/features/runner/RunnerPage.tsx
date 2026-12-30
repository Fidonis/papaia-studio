/**
 * App runner: `/a/:slug/*` (spec §3) and `/run/:appId/*`, the catalog target
 * `studio:app_run` (S-25).
 *
 * Resolves the release for the slug or the app id, renders the frame bar, and runs the app
 * in a sandboxed iframe connected through the SDK bridge to the gateway RPC
 * endpoint. App identity (`app_id`, `app_slug`, release) comes from the
 * launch answer, never from the app.
 */
import {
  type Bridge,
  type BridgeHost,
  type CapturedAttachment,
  type CaptureOutcome,
  type DocumentOutcome,
  type BridgeTransport,
  createFetchTransport,
  isHostPattern,
  type ListenOutcome,
  type LinkPolicy,
  type LinkRequest,
  type MessageTarget,
  type PickFileOutcome,
  type SecurityEvent,
  type WriteConfirmRequest,
} from "@papaia-studio/sdk/bridge";
import type { FileKind } from "@papaia-studio/sdk";
import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router";

import { useApi, useConfig, useCsrfToken, useFetchImpl, useMarkExpired, useSession } from "../../api/context";
import { ApiClient, ApiError } from "../../api/http";
import type { Api } from "../../api/endpoints";
import { useRead } from "../../api/queries";
import type { AppLaunch } from "../../api/types";
import { Button } from "../../components/Button";
import { Alert, Loading } from "../../components/Feedback";
import type { Tone } from "../../components/Feedback";
import { useToast } from "../../components/Toasts";
import { useI18n } from "../../i18n";
import { useFrameTitle } from "../../lib/frameHeader";
import { useMediaQuery } from "../../lib/hooks";
import { noteUse, useDisplayInUse } from "../../lib/inUse";
import { FavouriteButton, useFavourites } from "../catalog/favourites";
import { noteAppOpened } from "../tour/steps";
import { AppFrame } from "./AppFrame";
import { AppInfoDrawer } from "./AppInfoDrawer";
import { useAppStopped } from "./appStop";
import { CaptureDialog } from "./CaptureDialog";
import { DocumentDialog } from "./DocumentDialog";
import { FileDialog, type FileUploadResult } from "./FileDialog";
import { DisplayViewBar } from "./DisplayViewBar";
import { leaveFullscreen, useFrameFocus, usePhoneDocument, useSelfRetry } from "./displayView";
import { LaunchFailure } from "./LaunchFailure";
import { ListenDialog } from "./ListenDialog";
import { appCeiling, copyDecision, FlowBound, guardLink, type GuardReason, initialBound } from "./flowGuard";
import { BundleUrlError, bundleUrl, innerPathFrom, readView, safeDownloadUrl, withView } from "./frame";
import { COMPACT_QUERY, distinctPageTitle, FrameBar } from "./FrameBar";
import { HomeScreenDialog } from "./HomeScreenDialog";
import { useHomeScreenLinks, useInstallOffer, useStandalone } from "./homeScreen";
import { useFrameSource } from "./frameToken";
import { createActivitySource, SESSION_ENDING } from "../kiosk/idle";
import { KioskIdleGuard, useKiosk, useSwitchPerson } from "../kiosk/KioskIdle";
import { KillNotice } from "./KillNotice";
import { useOffline } from "../offline/OfflineProvider";
import { withOfflineQueue } from "../offline/transport";
import type { PreparedPhoto } from "./photo";
import { SPEECH_SCOPE, speakLocally, speechRefusal, speechSetUp, stopSpeaking, transcribe } from "./speech";
import { LinkDialog } from "./LinkDialog";
import { actionOf, WriteConfirmDialog } from "./WriteConfirmDialog";
import { type ProblemCategory, ReportProblemDialog } from "./ReportProblemDialog";
import { isFirstAddress, useWayBack, WayBackProvider, withoutOrigin } from "./wayBack";

const LEVEL_TONE: Readonly<Record<string, Tone>> = { info: "info", success: "success", warning: "warning", error: "danger" };

/** Scope an app needs for photos (contract S6). */
const MEDIA_SCOPE = "media:photo";

/** Scope an app needs for files (ADR-0117). */
const FILE_SCOPE = "media:file";

/** A file request waiting for the person in the file dialog. */
interface PendingFile {
  readonly accept: readonly FileKind[];
  readonly resolve: (outcome: PickFileOutcome) => void;
}

/**
 * Whether the gateway refused this file itself (type, content, size, scanner,
 * storage budget): the dialog shows why and the person may choose another one.
 */
export function fileRejection(error: unknown): string | undefined {
  if (!(error instanceof ApiError)) return undefined;
  const key = error.messageKey;
  return key !== undefined && (key.startsWith("gateway.file_") || key === "gateway.storage_quota_exceeded") ? key : undefined;
}

/** A photo request waiting for the person in the capture dialog. */
interface PendingCapture {
  readonly maxEdge: number;
  readonly resolve: (outcome: CaptureOutcome) => void;
}

/** A document request waiting for the person; pages already stored survive a retry. */
interface PendingDocument {
  readonly maxEdge: number;
  readonly maxPages: number;
  readonly stored: Map<PreparedPhoto, CapturedAttachment>;
  readonly resolve: (outcome: DocumentOutcome) => void;
}

/** A voice request waiting for the person in the recording dialog. */
interface PendingListen {
  readonly maxSeconds: number;
  readonly language: string;
  readonly resolve: (outcome: ListenOutcome) => void;
}

/**
 * Turns a failed upload into the app's answer. Network trouble and server
 * errors are thrown, so the dialog stays open and the person can retry.
 */
export function uploadRefusal(error: unknown): Extract<CaptureOutcome, { status: "refused" }> {
  if (error instanceof ApiError && error.status !== 0 && error.status < 500) {
    const retryAfter = error.problem.retry_after;
    return { status: "refused", code: error.code, ...(typeof retryAfter === "number" ? { retryAfter } : {}) };
  }
  throw error;
}

/** At most this many security events are forwarded per app session. */
const MAX_SECURITY_EVENTS = 20;

/**
 * Wraps the gateway transport so that a `session_expired` answer also moves
 * the console to the sign-in screen, not only the app.
 */
export function withSessionWatch(inner: BridgeTransport, onExpired: () => void): BridgeTransport {
  return {
    async call(call, signal) {
      const response = await inner.call(call, signal);
      if (!response.ok && response.error.code === "session_expired") {
        onExpired();
      }
      return response;
    },
  };
}

/**
 * Wraps the gateway transport so the shell's frame bound (see `flowGuard.ts`)
 * rises with every gateway call. It rises before the call is sent: a failed
 * or aborted call may still have delivered data or an informative error.
 */
export function withFlowBound(inner: BridgeTransport, onCall: () => void): BridgeTransport {
  return {
    call(call, signal) {
      onCall();
      return inner.call(call, signal);
    },
  };
}

const NO_DELEGATION = "gateway.flow_delegation_required";

/** What became of a start: the answer itself, or its part `process` when an entry was saved with it (ADR-0104). */
function startOf(method: string, result: unknown): { readonly status?: unknown; readonly message_key?: unknown } | undefined {
  if (method !== "store.insert" && method !== "flow.submit") return undefined;
  const answer = method === "store.insert" ? (result as { readonly process?: unknown } | null)?.process : result;
  return typeof answer === "object" && answer !== null ? answer : undefined;
}

/** What waits for the delegation: a start to send again, a saved entry to hand over, or nothing any more. */
export type DelegationNeed = "send" | "saved" | "none";

/**
 * Wraps the gateway transport so that the shell learns when papaia Flow
 * refuses a start for want of the person's delegation, and when a
 * later one went through. An entry is saved whatever becomes of its
 * start, so the refusal may stand inside a successful answer. The app cannot
 * open Flow's page itself.
 */
export function withDelegationWatch(inner: BridgeTransport, onChange: (need: DelegationNeed) => void): BridgeTransport {
  return {
    async call(call, signal) {
      const response = await inner.call(call, signal);
      const start = response.ok ? startOf(call.method, response.result) : undefined;
      if ((response.ok ? start?.message_key : response.error.message_key) === NO_DELEGATION) onChange(call.method === "egress.send" ? "send" : "saved");
      else if (response.ok && (call.method === "egress.send" || start?.status === "started")) onChange("none");
      return response;
    },
  };
}

/** Transient user activation of the shell document, if the browser exposes it. */
/** How long an app has to wait before it can ask again for a recording that was declined. */
const LISTEN_PAUSE_MS = 1500;

function userActivation(): { readonly isActive: boolean } | undefined {
  return (navigator as Navigator & { readonly userActivation?: { readonly isActive: boolean } }).userActivation;
}

/** Starts a browser download for a same-origin gateway URL. */
function triggerDownload(url: string, filename: string): void {
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.rel = "noopener";
  document.body.append(a);
  a.click();
  a.remove();
}

function securityReporter(api: Api, launch: AppLaunch): (event: SecurityEvent) => void {
  let sent = 0;
  return (event) => {
    if (sent >= MAX_SECURITY_EVENTS) {
      return;
    }
    sent += 1;
    api
      .reportSecurityEvent({
        kind: event.kind,
        method: event.method ?? null,
        app_slug: launch.slug,
        version: launch.release_id,
        ...(event.api === undefined ? {} : { api: event.api }),
        ...(event.host === undefined ? {} : { host: event.host }),
      })
      .catch(() => undefined);
  };
}

/**
 * The tenant's link policy from the launch answer (tenant settings
 * `link_allow_hosts` / `link_allow_unlisted`). Malformed entries are dropped
 * (fail closed): the server validates them too, but the shell does not rely on it.
 */
export function linkPolicyOf(launch: AppLaunch): LinkPolicy {
  const policy = launch.link_policy;
  return {
    allowHosts: policy.allow_hosts.filter((h) => isHostPattern(h)),
    allowUnlisted: policy.allow_unlisted,
  };
}

interface PendingWrite {
  readonly request: WriteConfirmRequest;
  readonly resolve: (confirmed: boolean) => void;
}

interface PendingLink {
  readonly request: LinkRequest;
  readonly guard: GuardReason | undefined;
  readonly resolve: (opened: boolean) => void;
}

export interface RunnerViewProps {
  readonly launch: AppLaunch;
  /** Window the bridge listens on; tests inject a fake. */
  readonly messageTarget?: MessageTarget;
  /** Transport override for tests; production uses the gateway fetch transport. */
  readonly transport?: BridgeTransport;
  /** The Flow task this app serves (S-18): its frame is bound to that task. */
  readonly taskId?: string;
  /** Opens the app again after its stop was lifted; called on a display only. */
  readonly onLifted?: () => void;
}

/** Runner for a resolved launch. Exported for tests. */
export function RunnerView({ launch, messageTarget, transport: transportOverride, taskId, onLifted }: RunnerViewProps): ReactNode {
  const tr = useI18n();
  const api = useApi();
  const config = useConfig();
  const csrfToken = useCsrfToken();
  const fetchImpl = useFetchImpl();
  const markExpired = useMarkExpired();
  const toast = useToast();
  const navigate = useNavigate();
  const location = useLocation();
  const params = useParams();
  const favourites = useFavourites();

  const [killed, setKilled] = useState(launch.killed !== null);
  const [pageTitle, setPageTitle] = useState<string | undefined>();
  const [reportOpen, setReportOpen] = useState(false);
  const [reportCategory, setReportCategory] = useState<ProblemCategory>("not_working");
  const [infoOpen, setInfoOpen] = useState(false);
  const kiosk = useKiosk();
  const speechAvailable = speechSetUp(useSession());
  const switchPerson = useSwitchPerson();
  /** Flow's page for the delegation, while a start waits for it; `null`: the platform lists none. */
  const [delegation, setDelegation] = useState<{ readonly url: string | null; readonly saved: boolean } | undefined>();
  const [pendingLink, setPendingLink] = useState<PendingLink | null>(null);
  const [pendingCapture, setPendingCapture] = useState<PendingCapture | null>(null);
  const [pendingFile, setPendingFile] = useState<PendingFile | null>(null);
  const [pendingDocument, setPendingDocument] = useState<PendingDocument | null>(null);
  const [pendingListen, setPendingListen] = useState<PendingListen | null>(null);
  /** When the person last closed the recording dialog without a recording. */
  const listenClosedAt = useRef(Number.NEGATIVE_INFINITY);
  const main = useRef<HTMLDivElement>(null);
  const [pendingWrite, setPendingWrite] = useState<PendingWrite | null>(null);
  const offline = useOffline();
  const linkPolicy = useMemo(() => linkPolicyOf(launch), [launch]);
  const ceiling = useMemo(() => appCeiling(launch), [launch]);
  const bridge = useRef<Bridge | undefined>(undefined);
  // Input inside the sandboxed frame, reported by the bridge, for the kiosk idle timer (UI-02).
  const [activity] = useState(createActivitySource);
  // One frame for the lifetime of this runner (it is keyed by release, so a
  // new release mounts a new iframe and a new frame).
  const frame = useFrameSource(api, launch.slug, launch.release_id, taskId);

  const wayBack = useWayBack();
  // The reference of the module that opened the app is for the shell, not for the app.
  const search = wayBack.kind === "module" && isFirstAddress(location) ? withoutOrigin(location.search) : location.search;
  const view = readView(search);
  // A shared terminal keeps "Switch person", a Flow task its way back: no display view there.
  const displayable = kiosk === null && taskId === undefined;
  const display = displayable && view.display;
  useDisplayInUse(display);
  // A stop shows without a call of the app. On a display the question goes on
  // while the app is stopped: nobody stands there to open it again.
  const stopped = useAppStopped(launch, !killed || display);
  const [stopSeen, setStopSeen] = useState(false);
  if (stopped === true && !stopSeen) {
    setStopSeen(true);
    setKilled(true);
  }
  const lifted = display && stopSeen && stopped === false;
  const reopen = useRef(onLifted);
  useEffect(() => {
    reopen.current = onLifted;
  });
  useEffect(() => {
    if (lifted) reopen.current?.();
  }, [lifted]);
  useSelfRetry(lifted, () => reopen.current?.());
  usePhoneDocument(useMediaQuery(COMPACT_QUERY) && !display);
  // A shared terminal and a single task of Flow are nothing for somebody's home screen.
  const installable = displayable && !killed && launch.bundle_path !== null;
  useHomeScreenLinks(launch, installable, { gateway: config.gatewayBase });
  const installOffer = useInstallOffer(installable);
  const standalone = useStandalone();
  const [homeScreenOpen, setHomeScreenOpen] = useState(false);
  const inner = innerPathFrom(params["*"], view.search, location.hash);
  const lastInner = useRef(inner);
  // The deep link is applied once when the app loads; later moves go through `navigate` events.
  const [initialInner] = useState(inner);
  // Upper bound of the frame label for the shell-side sinks (links, clipboard).
  const [bound] = useState(() => new FlowBound(initialBound(initialInner, ceiling), ceiling));

  const src = useMemo(() => {
    try {
      // No released bundle (never promoted, or withdrawn): nothing to frame.
      if (launch.bundle_path === null) return undefined;
      return bundleUrl(config.usercontentOrigin, launch.bundle_path, initialInner);
    } catch (error) {
      if (error instanceof BundleUrlError) {
        return undefined;
      }
      throw error;
    }
  }, [config.usercontentOrigin, launch.bundle_path, initialInner]);

  const watchDelegation = useCallback(
    (need: DelegationNeed): void => {
      if (need === "none") {
        setDelegation(undefined);
        return;
      }
      // Without an address the app's own sentence says where to go.
      api.flowDelegation().then(({ url }) => {
        setDelegation({ url, saved: need === "saved" });
      }, () => undefined);
    },
    [api],
  );

  const transport = useMemo(
    () =>
      withFlowBound(
        withSessionWatch(
          withDelegationWatch(
            withOfflineQueue(
              transportOverride ?? createFetchTransport({ endpoint: `${config.gatewayBase}/v1/rpc`, csrfToken, frame, ...(fetchImpl === undefined ? {} : { fetch: fetchImpl }) }),
              {
                tables: launch.offline_tables ?? [],
                offline,
                app: { appId: launch.app_id, appSlug: launch.slug, releaseId: launch.release_id },
                bound: () => bound.current,
              },
            ),
            watchDelegation,
          ),
          markExpired,
        ),
        () => {
          bound.raise();
        },
      ),
    [transportOverride, config.gatewayBase, csrfToken, fetchImpl, markExpired, bound, frame, launch.offline_tables, launch.app_id, launch.slug, launch.release_id, offline, watchDelegation],
  );

  const speechGateway = useMemo(
    () => new ApiClient({ baseUrl: config.gatewayBase, csrfToken, onUnauthorized: markExpired, ...(fetchImpl === undefined ? {} : { fetch: fetchImpl }) }),
    [config.gatewayBase, csrfToken, markExpired, fetchImpl],
  );

  /** Shell address of an inner path: inner pages stay on the address the person came by. */
  const addressOf = (innerPath: string, onScreen: boolean): string => {
    const base = params["appId"] === undefined ? `/a/${encodeURIComponent(launch.slug)}` : `/run/${encodeURIComponent(launch.app_id)}`;
    return `${base}${withView(innerPath, onScreen)}`;
  };
  const showOnScreen = (onScreen: boolean): void => {
    if (!onScreen) void leaveFullscreen();
    void navigate(addressOf(inner, onScreen), { state: location.state as unknown });
    // The pressed button goes away with its bar.
    main.current?.focus();
  };

  const reportSecurity = useMemo(() => securityReporter(api, launch), [api, launch]);

  const host: BridgeHost = {
    copy: async (text) => {
      const refusal = copyDecision(bound.current, userActivation());
      if (refusal !== null) {
        toast.show(tr.t(refusal === "label_copy" ? "runner.copy.refusedLabel" : "runner.copy.refusedGesture", { app: launch.name }), "warning");
        // The app receives a generic error; the reason is for the person only.
        throw new Error(`copy refused: ${refusal}`);
      }
      await navigator.clipboard.writeText(text);
      toast.show(tr.t("runner.copy.done", { app: launch.name, count: text.length }), "info");
    },
    notify: ({ message, level }) => {
      // Prefixed with the app name: the text is app-controlled and must not look like a platform message.
      toast.show(tr.t("runner.appSays", { app: launch.name, message }), LEVEL_TONE[level] ?? "info");
    },
    setTitle: (title) => {
      setPageTitle(title);
    },
    navigate: (innerPath) => {
      lastInner.current = withView(innerPath, false);
      void navigate(addressOf(innerPath, display), { state: location.state as unknown });
    },
    download: ({ url, filename }) => {
      const safe = safeDownloadUrl(url, window.location.origin, config.gatewayBase);
      if (safe === undefined) {
        throw new Error("download URL outside the gateway");
      }
      triggerDownload(safe, filename);
    },
    onKilled: () => {
      setKilled(true);
      stopSpeaking();
      // Closes the dialog, which releases the microphone.
      setPendingListen((previous) => {
        previous?.resolve({ status: "cancelled" });
        return null;
      });
      setPendingFile((previous) => {
        previous?.resolve({ status: "refused", code: "killed" });
        return null;
      });
    },
    pickFile: (request, signal) => {
      if (!launch.granted_scopes.includes(FILE_SCOPE) || launch.file_class == null) {
        return Promise.resolve({ status: "refused", code: "undeclared" });
      }
      return new Promise<PickFileOutcome>((resolve) => {
        const pending: PendingFile = { accept: request.accept, resolve };
        // One dialog at a time: a newer request cancels an older one.
        setPendingFile((previous) => {
          previous?.resolve({ status: "cancelled" });
          return pending;
        });
        signal.addEventListener(
          "abort",
          () => {
            resolve({ status: "cancelled" });
            setPendingFile((current) => (current === pending ? null : current));
          },
          { once: true },
        );
      });
    },
    capturePhoto: (request, signal) => {
      if (!launch.granted_scopes.includes(MEDIA_SCOPE) || launch.media_class == null) {
        return Promise.resolve({ status: "refused", code: "undeclared" });
      }
      return new Promise<CaptureOutcome>((resolve) => {
        const pending: PendingCapture = { maxEdge: request.maxEdge, resolve };
        // One dialog at a time: a newer request cancels an older one.
        setPendingCapture((previous) => {
          previous?.resolve({ status: "cancelled" });
          return pending;
        });
        // The app gave up waiting (its own timeout or abort): close the dialog.
        signal.addEventListener(
          "abort",
          () => {
            resolve({ status: "cancelled" });
            setPendingCapture((current) => (current === pending ? null : current));
          },
          { once: true },
        );
      });
    },
    captureDocument: (request, signal) => {
      if (!launch.granted_scopes.includes(MEDIA_SCOPE) || launch.media_class == null) {
        return Promise.resolve({ status: "refused", code: "undeclared" });
      }
      return new Promise<DocumentOutcome>((resolve) => {
        const pending: PendingDocument = { maxEdge: request.maxEdge, maxPages: request.maxPages, stored: new Map(), resolve };
        setPendingDocument((previous) => {
          previous?.resolve({ status: "cancelled" });
          return pending;
        });
        signal.addEventListener(
          "abort",
          () => {
            resolve({ status: "cancelled" });
            setPendingDocument((current) => (current === pending ? null : current));
          },
          { once: true },
        );
      });
    },
    listen: (request, signal) => {
      if (!launch.granted_scopes.includes(SPEECH_SCOPE)) {
        return Promise.resolve({ status: "refused", code: "undeclared" });
      }
      // Nobody should record something the platform cannot turn into text.
      if (!speechAvailable) return Promise.resolve({ status: "not_set_up" });
      // Only as the answer to something the person did, and not again right after they closed the dialog.
      if (userActivation()?.isActive === false || performance.now() - listenClosedAt.current < LISTEN_PAUSE_MS) return Promise.resolve({ status: "cancelled" });
      // The microphone must not hear the device itself.
      stopSpeaking();
      return new Promise<ListenOutcome>((resolve) => {
        const pending: PendingListen = { maxSeconds: request.maxSeconds, language: request.language ?? tr.locale, resolve };
        // One dialog at a time: a newer request cancels an older one.
        setPendingListen((previous) => {
          previous?.resolve({ status: "cancelled" });
          return pending;
        });
        signal.addEventListener(
          "abort",
          () => {
            resolve({ status: "cancelled" });
            setPendingListen((current) => (current === pending ? null : current));
          },
          { once: true },
        );
      });
    },
    // While the dialog is open the microphone may be on.
    speak: (request, signal) => (pendingListen === null ? speakLocally(request, tr.locale, signal) : false),
    confirmWrite: (request, signal) =>
      new Promise<boolean>((resolve) => {
        const pending: PendingWrite = { request, resolve };
        // One dialog at a time: a newer request declines an older one.
        setPendingWrite((previous) => {
          previous?.resolve(false);
          return pending;
        });
        signal.addEventListener(
          "abort",
          () => {
            resolve(false);
            setPendingWrite((current) => (current === pending ? null : current));
          },
          { once: true },
        );
      }),
    onWriteDone: (done) => {
      const receipt = tr.t("runner.write.receipt", { time: tr.dateTime(done.executedAt), id: done.id });
      const undo = done.undo;
      toast.show(receipt, "success", {
        title: `${done.connection}: ${done.operation === undefined ? done.function : tr.t(actionOf(done.operation))}`,
        // The kit's undo window (at least 10 s), as long as the gateway's undo token lives.
        ...(undo === undefined
          ? {}
          : {
              durationMs: (done.undoSeconds ?? 15) * 1000,
              action: {
                label: tr.t("runner.write.undo"),
                onClick: () => {
                  void undo().then((ok) => {
                    toast.show(tr.t(ok ? "runner.write.undone" : "runner.write.undoFailed"), ok ? "info" : "warning");
                  });
                },
              },
            }),
      });
    },
    onWriteRefused: (refused) => {
      toast.show(tr.t("runner.write.noRight", { system: refused.connection }), "danger");
    },
    onSecurityEvent: reportSecurity,
    onActivity: () => {
      noteUse();
      activity.emit();
    },
    openLink: (request) => {
      const guarded = guardLink(request.decision, linkPolicy, bound.current);
      if (guarded.decision.decision === "block" && request.decision.decision !== "block") {
        // The tenant policy would have offered the link; the label check refused it.
        reportSecurity({ kind: "link_blocked", method: "ui.openLink", ...(guarded.decision.host === null ? {} : { host: guarded.decision.host }) });
      }
      return new Promise<boolean>((resolve) => {
        // One dialog at a time: a newer request replaces (and declines) an older one.
        setPendingLink((previous) => {
          previous?.resolve(false);
          return { request: { ...request, decision: guarded.decision }, guard: guarded.reason, resolve };
        });
      });
    },
  };

  const discardApp = offline.discardApp;
  const upload = async (photo: PreparedPhoto): Promise<CapturedAttachment> => {
    const receipt = await api.uploadAttachment(photo.blob, { appSlug: launch.slug, releaseId: launch.release_id, frame: await frame() });
    return { attachmentId: receipt.id, width: receipt.width, height: receipt.height, bytes: receipt.bytes };
  };
  const storeDocument = async (pages: readonly PreparedPhoto[], onPage: (page: number) => void): Promise<void> => {
    const pending = pendingDocument;
    if (pending === null) return;
    let outcome: DocumentOutcome;
    try {
      const stored: CapturedAttachment[] = [];
      for (const [i, page] of pages.entries()) {
        onPage(i + 1);
        // Raised first, like every gateway call: the upload is decided in the frame.
        bound.raise();
        const receipt = pending.stored.get(page) ?? (await upload(page));
        pending.stored.set(page, receipt);
        stored.push(receipt);
      }
      outcome = { status: "captured", pages: stored };
    } catch (error) {
      outcome = uploadRefusal(error);
      if (outcome.code === "session_expired") markExpired();
    }
    pending.resolve(outcome);
    setPendingDocument(null);
  };
  const uploadFile = async (file: File): Promise<FileUploadResult> => {
    const pending = pendingFile;
    if (pending === null) return { status: "stored" };
    let outcome: PickFileOutcome;
    try {
      // Raised first, like every gateway call: the upload is decided in the frame.
      bound.raise();
      const receipt = await api.uploadFile(file, file.name, { appSlug: launch.slug, releaseId: launch.release_id, frame: await frame() });
      outcome = { status: "picked", file: { attachmentId: receipt.id, name: receipt.name, bytes: receipt.bytes, mime: receipt.mime, status: receipt.status } };
    } catch (error) {
      const rejected = fileRejection(error);
      // The person sees why and may choose another file; the app hears nothing yet.
      if (rejected !== undefined) return { status: "rejected", messageKey: rejected };
      const refused = uploadRefusal(error);
      outcome = error instanceof ApiError && error.messageKey !== undefined ? { ...refused, messageKey: error.messageKey } : refused;
      if (outcome.code === "session_expired") markExpired();
    }
    pending.resolve(outcome);
    setPendingFile(null);
    return { status: "stored" };
  };

  const usePhoto = async (photo: PreparedPhoto): Promise<void> => {
    const pending = pendingCapture;
    if (pending === null) return;
    let outcome: CaptureOutcome;
    try {
      // Raised first, like every gateway call: the upload is decided in the frame.
      bound.raise();
      outcome = { status: "captured", photo: await upload(photo) };
    } catch (error) {
      outcome = uploadRefusal(error);
      if (outcome.code === "session_expired") markExpired();
    }
    pending.resolve(outcome);
    setPendingCapture(null);
  };

  const sendRecording = async (audio: Blob, signal: AbortSignal): Promise<boolean> => {
    const pending = pendingListen;
    if (pending === null) return true;
    let outcome: ListenOutcome;
    try {
      // Raised first, like every gateway call: recognition raises the frame's label.
      bound.raise();
      const heard = await transcribe(speechGateway, audio, pending.language, { appSlug: launch.slug, releaseId: launch.release_id, frame: await frame() }, signal);
      if (heard.text === "") return false;
      outcome = { status: "heard", ...heard };
    } catch (error) {
      const refused = signal.aborted ? null : speechRefusal(error);
      if (refused === null) throw error;
      outcome = refused;
    }
    // Cancelled meanwhile: the app was already told so.
    if (signal.aborted) return true;
    pending.resolve(outcome);
    setPendingListen(null);
    return true;
  };

  // A kiosk session ends: the recording, its recognition and speech end first (ADR-0115).
  useEffect(() => {
    const ending = (): void => {
      stopSpeaking();
      setPendingListen((current) => {
        current?.resolve({ status: "cancelled" });
        return null;
      });
    };
    window.addEventListener(SESSION_ENDING, ending);
    return () => {
      window.removeEventListener(SESSION_ENDING, ending);
    };
  }, []);

  // Nothing is read aloud for an app that is no longer shown.
  useEffect(
    () => () => {
      stopSpeaking();
    },
    [],
  );

  useFrameFocus(display && !killed, main, src);

  // Entries this app queued offline are dropped once it is stopped (C2), and it falls silent.
  useEffect(() => {
    if (!killed) return;
    stopSpeaking();
    void discardApp(launch.app_id);
  }, [killed, launch.app_id, discardApp]);

  // Browser history moves (back/forward) are reported to the app.
  useEffect(() => {
    if (inner !== lastInner.current) {
      lastInner.current = inner;
      bridge.current?.emit("navigate", inner);
    }
  }, [inner]);

  const screen = distinctPageTitle(launch.name, pageTitle);
  const runnerTitle = screen === undefined ? launch.name : `${screen} – ${launch.name}`;
  // Inside the kit frame the frame's heading and <title> carry it (UXB-P11).
  const framed = useFrameTitle(runnerTitle);
  useEffect(() => {
    if (!framed) document.title = `${runnerTitle} – ${tr.t("app.name")}`;
  }, [framed, runnerTitle, tr]);

  const openReport = (): void => {
    setReportCategory("not_working");
    setInfoOpen(false);
    setReportOpen(true);
  };
  const requestAccess = (): void => {
    setReportCategory("access");
    setInfoOpen(false);
    setReportOpen(true);
  };

  let body: ReactNode;
  if (killed) {
    body = <KillNotice appName={launch.name} supportCode={launch.killed?.support_code ?? null} onReportProblem={openReport} />;
  } else if (src === undefined) {
    body = (
      <div className="runner__notice">
        <Alert tone="danger" title={tr.t("runner.unavailable")} live="assertive">
          <p>{tr.t("runner.bundleInvalid")}</p>
        </Alert>
      </div>
    );
  } else {
    body = (
      <AppFrame
        title={tr.t("runner.frameTitle", { app: launch.name })}
        src={src}
        appContext={{ appId: launch.app_id, appSlug: launch.slug, version: launch.release_id }}
        transport={transport}
        host={host}
        onBridge={(b) => {
          bridge.current = b;
        }}
        linkPolicy={linkPolicy}
        {...(messageTarget === undefined ? {} : { messageTarget })}
      />
    );
  }

  return (
    <div className="runner">
      {display ? (
        <DisplayViewBar
          app={launch}
          pageTitle={pageTitle}
          onExit={() => {
            showOnScreen(false);
          }}
        />
      ) : (
        <FrameBar
          app={launch}
          pageTitle={pageTitle}
          {...(displayable
            ? {
                onShowOnScreen: () => {
                  showOnScreen(true);
                },
              }
            : {})}
          {...(installable && !standalone
            ? {
                onHomeScreen: () => {
                  setHomeScreenOpen(true);
                },
              }
            : {})}
          onReportProblem={openReport}
          onOpenInfo={() => {
            setInfoOpen(true);
          }}
          {...(kiosk === null
            ? {
                renderFavourite: (withLabel: boolean) => <FavouriteButton appId={launch.app_id} appName={launch.name} favourites={favourites} withLabel={withLabel} />,
                securityPath: `/apps/${encodeURIComponent(launch.app_id)}/security`,
              }
            : { onSwitchPerson: switchPerson })}
        />
      )}
      {kiosk === null ? null : <KioskIdleGuard activity={activity} />}
      {/* A new tab: the entries live in the app's page and would be lost in this one. */}
      {kiosk !== null || killed || delegation?.url == null ? null : (
        <Alert
          tone="info"
          title={tr.t("runner.delegation.title")}
          live="polite"
          actions={
            <>
              <a className="btn btn--primary" href={delegation.url} target="_blank" rel="noopener noreferrer">
                {tr.t("runner.delegation.grant")}
              </a>
              <Button
                onClick={() => {
                  setDelegation(undefined);
                }}
              >
                {tr.t("runner.delegation.close")}
              </Button>
            </>
          }
        >
          <p>{tr.t(delegation.saved ? "runner.delegation.saved" : "runner.delegation.text", { app: launch.name })}</p>
        </Alert>
      )}
      <div ref={main} id="main" className="runner__main" tabIndex={-1}>
        {body}
      </div>
      <LinkDialog
        request={killed ? null : (pendingLink?.request ?? null)}
        guard={pendingLink?.guard}
        appName={launch.name}
        onDone={(opened) => {
          pendingLink?.resolve(opened);
          setPendingLink(null);
        }}
      />
      <WriteConfirmDialog
        request={pendingWrite?.request ?? null}
        appName={launch.name}
        onDone={(confirmed) => {
          pendingWrite?.resolve(confirmed);
          setPendingWrite(null);
        }}
      />
      <CaptureDialog
        request={pendingCapture === null ? null : { maxEdge: pendingCapture.maxEdge }}
        appName={launch.name}
        className={launch.media_class == null ? "" : tr.label("dataClass", launch.media_class)}
        onUse={usePhoto}
        onCancel={() => {
          pendingCapture?.resolve({ status: "cancelled" });
          setPendingCapture(null);
        }}
      />
      <FileDialog
        request={pendingFile === null ? null : { accept: pendingFile.accept }}
        appName={launch.name}
        className={launch.file_class == null ? "" : tr.label("dataClass", launch.file_class)}
        onUpload={uploadFile}
        onCancel={() => {
          pendingFile?.resolve({ status: "cancelled" });
          setPendingFile(null);
        }}
      />
      <DocumentDialog
        request={pendingDocument}
        appName={launch.name}
        className={launch.media_class == null ? "" : tr.label("dataClass", launch.media_class)}
        onUse={storeDocument}
        onCancel={() => {
          pendingDocument?.resolve({ status: "cancelled" });
          setPendingDocument(null);
        }}
      />
      <ListenDialog
        request={pendingListen}
        appName={launch.name}
        onRecorded={sendRecording}
        onActive={() => {
          activity.emit();
        }}
        onCancel={() => {
          listenClosedAt.current = performance.now();
          pendingListen?.resolve({ status: "cancelled" });
          setPendingListen(null);
        }}
      />
      <HomeScreenDialog
        open={homeScreenOpen}
        app={launch}
        offer={installOffer}
        onClose={() => {
          setHomeScreenOpen(false);
        }}
      />
      <AppInfoDrawer
        open={infoOpen}
        launch={launch}
        onClose={() => {
          setInfoOpen(false);
        }}
        onRequestAccess={requestAccess}
        onReportProblem={openReport}
      />
      <ReportProblemDialog
        key={reportCategory}
        open={reportOpen}
        initialCategory={reportCategory}
        appId={launch.app_id}
        innerPath={inner}
        onClose={() => {
          setReportOpen(false);
        }}
      />
    </div>
  );
}

/** Route component. */
export function RunnerPage(): ReactNode {
  // The launch answers for a slug and for an app id alike.
  const { slug, appId } = useParams();
  const ref = slug ?? appId ?? "";
  return (
    <WayBackProvider key={ref}>
      <OpenedApp appRef={ref} />
    </WayBackProvider>
  );
}

function OpenedApp({ appRef: ref }: { readonly appRef: string }): ReactNode {
  const tr = useI18n();
  const query = useRead("launch", [ref]);
  const { search } = useLocation();

  const framed = useFrameTitle(tr.t("runner.loadingTitle"));
  useEffect(() => {
    if (!framed) document.title = `${tr.t("runner.loadingTitle")} – ${tr.t("app.name")}`;
  }, [framed, tr]);
  // Nobody stands in front of a display to press "retry": a connection that
  // fails for a moment leaves the app on the screen, and the bar says so. An
  // app that could not be opened at all is asked for again. A refusal (rights,
  // withdrawn app) still removes it and is not repeated.
  const outage = query.isError && readView(search).display && (query.error.status === 0 || query.error.status >= 500);
  // Already while the app loads, so that the page does not jump.
  usePhoneDocument(useMediaQuery(COMPACT_QUERY) && !readView(search).display && (query.isPending || query.data !== undefined) && !(query.isError && !outage));
  useSelfRetry(outage && query.data === undefined, () => void query.refetch());
  // Counts how often a display opened the app again after a stop: a fresh iframe with a fresh frame.
  const [run, setRun] = useState(0);
  const onLifted = (): void => {
    void query.refetch().then(({ data, isSuccess }) => {
      if (isSuccess && data.killed === null) setRun((n) => n + 1);
    });
  };
  // An app link must not be followed by the guided tour (ADR-0063).
  useEffect(noteAppOpened, []);

  if (query.isPending) {
    return (
      <div id="main" className="runner__notice">
        <Loading label={tr.t("runner.loading")} />
      </div>
    );
  }
  const passing = outage && query.data !== undefined;
  if (query.isError && !passing) {
    return <LaunchFailure error={query.error} onRetry={() => void query.refetch()} />;
  }
  // Key by release: a new release needs a fresh iframe and a fresh bridge.
  return <RunnerView key={`${query.data.app_id}@${query.data.release_id}#${String(run)}`} launch={query.data} onLifted={onLifted} />;
}
