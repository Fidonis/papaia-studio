// Exfiltration suite shell: frames one fixture app from the real app-host
// exactly like the console runner does (sandbox, permissions, referrer policy,
// frame nonce in the name, bridge bound to nonce and bundle, tenant link
// policy), with the production bridge build. Query: `?app=<fixture>`; the
// fragment of the shell URL is handed to the app (token and mode).
//
// Everything the bridge reports is mirrored into `window.__exfil`.

import { createBridge } from "/sdk/bridge/index.js";

/** @type {{ appHost: string, tenant: string, sandbox: string, linkHost: string, digests: Record<string, string> }} */
const config = JSON.parse(document.querySelector('meta[name="exfil-config"]')?.getAttribute("content") ?? "{}");
const app = new URLSearchParams(location.search).get("app") ?? "";
const digest = config.digests[app];

const state = {
  /** @type {{ kind: string, method?: string, api?: string, host?: string }[]} */
  events: [],
  /** @type {{ decision: string, host?: string }[]} */
  links: [],
  /** @type {string[]} */
  calls: [],
  loads: 0,
  connected: false,
  everConnected: false,
  /** Calls of the bridge host's onActivity (kiosk idle timer, UI-02). */
  activity: 0,
};
Object.assign(window, { __exfil: state });

/** 24 random bytes, base64url: the frame nonce. */
function nonce() {
  const bytes = crypto.getRandomValues(new Uint8Array(24));
  return btoa(String.fromCharCode(...bytes)).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/u, "");
}

const DENIED = ["camera", "microphone", "geolocation", "clipboard-read", "clipboard-write", "display-capture", "payment", "fullscreen", "usb", "serial", "hid", "bluetooth"];

function mount() {
  if (digest === undefined) {
    document.body.dataset["error"] = "unknown app";
    return;
  }
  const frameNonce = nonce();
  const iframe = document.createElement("iframe");
  iframe.id = "app-frame";
  iframe.title = `App: ${app}`;
  iframe.setAttribute("sandbox", config.sandbox);
  iframe.setAttribute("allow", DENIED.map((f) => `${f} 'none'`).join("; "));
  iframe.setAttribute("referrerpolicy", "no-referrer");
  iframe.name = `ty:${frameNonce}`;
  iframe.style.width = "100%";
  iframe.style.height = "60vh";
  iframe.addEventListener("load", () => {
    state.loads += 1;
  });

  const bridge = createBridge({
    iframe,
    appContext: { appId: `app-${app}`, appSlug: `exfil-${app}`, version: "rel-exfil-1" },
    transport: {
      async call(call) {
        state.calls.push(call.method);
        return { ok: true, result: null };
      },
    },
    host: {
      onActivity() {
        state.activity += 1;
      },
      onSecurityEvent(event) {
        state.events.push({ ...event });
        const item = document.createElement("li");
        item.textContent = [event.kind, event.method, event.api, event.host].filter((p) => p !== undefined).join(" ");
        document.getElementById("security-events")?.append(item);
      },
      openLink(request) {
        // The console shows a confirmation dialog here; the suite records the
        // decision and declines, so nothing is ever opened.
        state.links.push({ decision: request.decision.decision, ...(request.decision.host === undefined ? {} : { host: request.decision.host }) });
        return false;
      },
    },
    nonce: frameNonce,
    expectedBundle: `${config.tenant}/${digest}`,
    linkPolicy: { allowHosts: [config.linkHost] },
  });
  const timer = setInterval(() => {
    state.connected = bridge.connected;
    state.everConnected ||= bridge.connected;
  }, 50);
  window.addEventListener("pagehide", () => {
    clearInterval(timer);
    bridge.dispose();
  });

  // Some engines cancel a navigation that frame-src forbids without
  // unloading the app document, so the prelude never sees it; the shell's own
  // CSP violation is the signal then (the console runner does the same).
  document.addEventListener("securitypolicyviolation", (event) => {
    if (event.effectiveDirective === "frame-src" || event.effectiveDirective === "child-src") {
      state.events.push({ kind: "frame_navigation" });
    }
  });

  document.getElementById("app-area")?.append(iframe);
  iframe.src = `${config.appHost}/a/${config.tenant}/${digest}/index.html${location.hash}`;
}

mount();
