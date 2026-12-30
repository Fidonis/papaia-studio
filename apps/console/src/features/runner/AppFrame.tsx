/**
 * The sandboxed app iframe and its SDK bridge.
 *
 * The iframe is created imperatively, not as JSX, because the order matters
 * (PROTOCOL.md §2.1): the bridge must listen before the iframe starts loading,
 * and every app document needs a fresh iframe element *and* a fresh bridge
 * (a bridge accepts exactly one handshake). React would set `src` while
 * mounting, before effects run.
 */
import {
  type AppContext,
  type Bridge,
  type BridgeHost,
  type BridgeTransport,
  createBridge,
  type LinkPolicy,
  type MessageTarget,
} from "@papaia-studio/sdk/bridge";
import { type ReactNode, useEffect, useRef } from "react";

import { APP_ALLOW, APP_SANDBOX, bundleOf, frameNonce } from "./frame";

export interface AppFrameProps {
  /** Accessible name of the iframe (WCAG 4.1.2). */
  readonly title: string;
  /** Validated URL on the user-content origin (see `bundleUrl`). */
  readonly src: string;
  readonly appContext: AppContext;
  readonly transport: BridgeTransport;
  readonly host: BridgeHost;
  readonly className?: string;
  /** Receives the bridge once created, e.g. to emit `navigate` events. */
  readonly onBridge?: (bridge: Bridge | undefined) => void;
  /** Window to listen on; tests inject a fake. */
  readonly messageTarget?: MessageTarget;
  /** Tenant policy for `ui.openLink`; default: every external link refused. */
  readonly linkPolicy?: LinkPolicy;
  /** Nonce source; tests inject a fixed value. */
  readonly createNonce?: () => string;
}

export function AppFrame({ title, src, appContext, transport, host, className, onBridge, messageTarget, linkPolicy, createNonce }: AppFrameProps): ReactNode {
  const container = useRef<HTMLDivElement>(null);
  // Host callbacks change on every render; the bridge keeps one stable host
  // that forwards to the latest callbacks.
  const hostRef = useRef(host);
  const onBridgeRef = useRef(onBridge);
  const transportRef = useRef(transport);
  useEffect(() => {
    hostRef.current = host;
    onBridgeRef.current = onBridge;
    transportRef.current = transport;
  });
  const { appId, appSlug, version } = appContext;
  const linkPolicyRef = useRef(linkPolicy);
  useEffect(() => {
    linkPolicyRef.current = linkPolicy;
  });

  useEffect(() => {
    const parent = container.current;
    if (parent === null) {
      return undefined;
    }
    const iframe = document.createElement("iframe");
    iframe.setAttribute("sandbox", APP_SANDBOX);
    iframe.setAttribute("allow", APP_ALLOW);
    iframe.setAttribute("referrerpolicy", "no-referrer");
    iframe.setAttribute("loading", "eager");
    // A fresh nonce per frame document: the platform prelude reads it from the
    // frame name and the bridge accepts no handshake or report without it.
    const nonce = (createNonce ?? frameNonce)();
    iframe.name = `ty:${nonce}`;
    iframe.title = title;
    iframe.className = className ?? "runner__frame";
    // Attach first so that `contentWindow` exists, then create the bridge, then load.
    parent.append(iframe);

    // Required: a host method the bridge learns later must be forwarded here
    // too, or the app gets `unsupported` although the shell implements it.
    const stableHost: Required<BridgeHost> = {
      copy: (text) => hostRef.current.copy?.(text),
      notify: (n) => hostRef.current.notify?.(n),
      setTitle: (t) => hostRef.current.setTitle?.(t),
      navigate: (p) => hostRef.current.navigate?.(p),
      download: (f) => hostRef.current.download?.(f),
      onKilled: () => hostRef.current.onKilled?.(),
      onSecurityEvent: (e) => hostRef.current.onSecurityEvent?.(e),
      onActivity: () => hostRef.current.onActivity?.(),
      openLink: (request) => hostRef.current.openLink?.(request) ?? false,
      capturePhoto: (request, signal) =>
        hostRef.current.capturePhoto?.(request, signal) ?? Promise.resolve({ status: "refused", code: "unsupported" }),
      captureDocument: (request, signal) =>
        hostRef.current.captureDocument?.(request, signal) ?? Promise.resolve({ status: "refused", code: "unsupported" }),
      pickFile: (request, signal) =>
        hostRef.current.pickFile?.(request, signal) ?? Promise.resolve({ status: "refused", code: "unsupported" }),
      listen: (request, signal) =>
        hostRef.current.listen?.(request, signal) ?? Promise.resolve({ status: "refused", code: "unsupported" }),
      speak: (request, signal) => hostRef.current.speak?.(request, signal) ?? false,
      // Without the shell's dialog nothing is written (S-04 no. 3).
      confirmWrite: (request, signal) => hostRef.current.confirmWrite?.(request, signal) ?? Promise.resolve(false),
      onWriteDone: (done) => hostRef.current.onWriteDone?.(done),
      onWriteRefused: (refused) => hostRef.current.onWriteRefused?.(refused),
    };
    const stableTransport: BridgeTransport = {
      call: (call, signal) => transportRef.current.call(call, signal),
    };
    // Only a released bundle runs the platform prelude's bound handshake.
    const expectedBundle = bundleOf(new URL(src).pathname);
    const bridge = createBridge({
      iframe,
      appContext: { appId, appSlug, version },
      transport: stableTransport,
      host: stableHost,
      nonce,
      ...(expectedBundle === undefined ? {} : { expectedBundle }),
      ...(linkPolicyRef.current === undefined ? {} : { linkPolicy: linkPolicyRef.current }),
      ...(messageTarget === undefined ? {} : { window: messageTarget }),
    });
    onBridgeRef.current?.(bridge);
    // Some engines cancel a frame navigation that the shell's frame-src forbids
    // without unloading the app document, so the prelude never notices; the
    // shell's own CSP violation is the signal then. The runner frames one app.
    const onViolation = (event: SecurityPolicyViolationEvent): void => {
      if (event.effectiveDirective === "frame-src" || event.effectiveDirective === "child-src") {
        stableHost.onSecurityEvent({ kind: "frame_navigation" });
      }
    };
    const ownerDocument = iframe.ownerDocument;
    ownerDocument.addEventListener("securitypolicyviolation", onViolation);
    iframe.src = src;

    return () => {
      ownerDocument.removeEventListener("securitypolicyviolation", onViolation);
      onBridgeRef.current?.(undefined);
      bridge.dispose();
      iframe.remove();
    };
    // `title` and `className` changes are applied below without reloading the app.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [src, appId, appSlug, version, messageTarget, createNonce]);

  useEffect(() => {
    const iframe = container.current?.querySelector("iframe");
    if (iframe !== null && iframe !== undefined) {
      iframe.title = title;
    }
  }, [title]);

  return <div ref={container} className="runner__frame-host" />;
}
