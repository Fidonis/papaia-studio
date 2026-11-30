// Harness shell: mounts one app iframe with the production bridge build
// (`/sdk/bridge/index.js`, i.e. packages/sdk/dist) and the production fetch
// transport against the emulated gateway. Query parameters:
//
//   app=harness/<name> | templates/<name>   which bundle to load (required)
//   sandbox=spec | adr0010 | weak            iframe sandbox variant (default spec)
//   control=1                                serve the bundle without app-host headers (probes only)
//   foreign=1                                add a second, foreign app frame that is not bridged
//   appq=<query>                             query string handed to the app document
//   idle=<seconds>                           kiosk-style idle timer: shell input and bridge
//                                            activity restart it; at the end it "signs out"
//
// Everything the bridge reports is mirrored into `window.__harness` and into
// the DOM, so tests can assert on it without reaching into the app.

import { createBridge, createFetchTransport } from "/sdk/bridge/index.js";

/**
 * @typedef {{ appHost: string, appId: string, release: string, csrfCookie: string,
 *             sandbox: Record<string, string> }} HarnessConfig
 */

const meta = document.querySelector('meta[name="harness-config"]');
/** @type {HarnessConfig} */
const config = JSON.parse(meta?.getAttribute("content") ?? "{}");
const params = new URLSearchParams(location.search);
const app = params.get("app") ?? "";
const variant = params.get("sandbox") ?? "spec";
const sandbox = config.sandbox[variant];
const match = /^(harness|templates)\/([a-z0-9-]{1,40})$/u.exec(app);

const state = {
  /** @type {{ kind: string, method?: string }[]} */
  securityEvents: [],
  /** @type {{ message: string, level: string }[]} */
  notifications: [],
  /** @type {string[]} */
  clipboard: [],
  /** @type {string[]} */
  titles: [],
  /** @type {string[]} */
  navigations: [],
  /** @type {{ filename: string, format: string, size: number }[]} */
  downloads: [],
  killedCount: 0,
  connected: false,
  /** Calls of the bridge host's onActivity. */
  activityCount: 0,
  /** Set when the idle timer (`idle=`) ran out. */
  idleExpired: false,
  /** Photo requests (`media.capture`) the shell answered, with the requested edge. */
  /** @type {number[]} */
  captures: [],
};

/**
 * The harness stands in for the console's photo dialog (contract S6): it
 * answers with the photo the template fixtures hold under this id, or with
 * `media_cancelled` when the page was opened with `capture=cancel`.
 */
const HARNESS_PHOTO = "4b3c2a10-7d6e-4f5a-9b8c-0d1e2f3a4b5c";
Object.assign(window, { __harness: state });

/** @param {string} name */
function readCookie(name) {
  for (const part of document.cookie.split(";")) {
    const [key, ...rest] = part.trim().split("=");
    if (key === name) {
      return rest.join("=");
    }
  }
  return "";
}

/**
 * @param {string} listId
 * @param {string} text
 */
function log(listId, text) {
  const item = document.createElement("li");
  item.textContent = text;
  document.getElementById(listId)?.append(item);
}

// Kiosk-style idle timer, like the console's useIdleCountdown: input on the
// shell document or activity reported by the bridge restarts it.
const idleSeconds = Number(params.get("idle") ?? "0");
let idleSince = Date.now();
function restartIdle() {
  idleSince = Date.now();
}
if (idleSeconds > 0) {
  for (const name of ["pointerdown", "keydown", "touchstart", "wheel"]) {
    window.addEventListener(name, restartIdle, { capture: true, passive: true });
  }
  const idleTimer = setInterval(() => {
    if (Date.now() - idleSince >= idleSeconds * 1000) {
      clearInterval(idleTimer);
      state.idleExpired = true;
      document.body.dataset["idleExpired"] = "true";
    }
  }, 200);
}

function mount() {
  if (match === null || sandbox === undefined) {
    document.body.dataset["error"] = "bad parameters";
    return;
  }
  const [, kind, name] = match;
  const slug = kind === "harness" ? `harness-${String(name)}` : String(name);
  const prefix = params.get("control") === "1" ? "/nocsp" : "";
  const appQuery = params.get("appq") ?? "";
  const src = `${config.appHost}${prefix}/a/${String(kind)}/${String(name)}/index.html${appQuery === "" ? "" : `?${appQuery}`}`;

  const iframe = document.createElement("iframe");
  iframe.setAttribute("sandbox", sandbox);
  iframe.title = `App ${slug}`;
  iframe.id = "app-frame";
  const title = document.getElementById("app-title");
  if (title !== null) {
    title.textContent = slug;
  }

  // The bridge must listen before the iframe starts loading (PROTOCOL.md 2.1).
  const bridge = createBridge({
    iframe,
    appContext: { appId: config.appId, appSlug: slug, version: config.release },
    transport: createFetchTransport({ csrfToken: () => readCookie(config.csrfCookie) }),
    host: {
      copy(text) {
        state.clipboard.push(text);
      },
      notify({ message, level }) {
        state.notifications.push({ message, level });
        log("notifications", `${level}: ${message}`);
      },
      setTitle(text) {
        state.titles.push(text);
        if (title !== null) {
          title.textContent = text;
        }
      },
      navigate(innerPath) {
        state.navigations.push(innerPath);
      },
      download({ filename, format, size }) {
        // Recorded instead of saved: tests assert that the URL never reached the app.
        state.downloads.push({ filename, format, size });
      },
      onKilled() {
        state.killedCount += 1;
        const notice = document.getElementById("kill-notice");
        if (notice !== null) {
          notice.textContent =
            "This app has been switched off by the administrators. Your data is safe; please contact the app owner if you need it.";
          notice.hidden = false;
        }
      },
      onActivity() {
        state.activityCount += 1;
        restartIdle();
      },
      capturePhoto({ maxEdge }) {
        state.captures.push(maxEdge);
        if (params.get("capture") === "cancel") {
          return Promise.resolve({ status: "cancelled" });
        }
        return Promise.resolve({ status: "captured", photo: { attachmentId: HARNESS_PHOTO, width: 16, height: 12, bytes: 633 } });
      },
      onSecurityEvent(event) {
        state.securityEvents.push({ ...event });
        log("security-events", event.method === undefined ? event.kind : `${event.kind} (${event.method})`);
      },
    },
  });
  Object.assign(window, { __bridge: bridge });
  const area = document.getElementById("app-area");
  iframe.src = src;
  area?.append(iframe);

  if (params.get("foreign") === "1") {
    // A second app frame on the same page (for example a malicious embed or
    // extension). It is not bridged; its hello must be ignored by the bridge
    // above because its `source` is not the app iframe.
    const foreign = document.createElement("iframe");
    foreign.setAttribute("sandbox", config.sandbox["spec"] ?? "allow-scripts");
    foreign.title = "Foreign frame";
    foreign.id = "foreign-frame";
    foreign.className = "foreign";
    foreign.src = `${config.appHost}/a/harness/attacker/index.html?scenario=foreign-hello`;
    area?.append(foreign);
  }

  const timer = setInterval(() => {
    state.connected = bridge.connected;
    document.body.dataset["connected"] = String(bridge.connected);
  }, 50);
  window.addEventListener("pagehide", () => {
    clearInterval(timer);
    bridge.dispose();
  });
}

mount();
