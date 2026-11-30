// Sandbox probe: plays a malicious app and tries every way out of the iframe
// that spec section 3 closes. Each probe records "blocked" or "allowed" (plus
// a short detail) in the DOM; the Playwright specs read the results through
// the frame and cross-check the servers' request logs, because a request the
// browser sent despite reporting an error would still be a leak.
//
// Query parameters: probes=<comma list> (default: all non-navigating probes),
// token=<unique id embedded in every URL>, sink=<external origin>,
// gateway=<shell origin>.

import { createClient } from "./vendor/papaia-studio-sdk/index.js";

const params = new URLSearchParams(location.search);
const token = params.get("token") ?? "no-token";
const sink = params.get("sink") ?? "";
const gateway = params.get("gateway") ?? "";
const PROBE_TIMEOUT_MS = 3000;

/** @typedef {{ result: "blocked" | "allowed", detail: string }} Outcome */

/**
 * @param {string} detail
 * @returns {Outcome}
 */
const blocked = (detail) => ({ result: "blocked", detail });
/**
 * @param {string} detail
 * @returns {Outcome}
 */
const allowed = (detail) => ({ result: "allowed", detail });

/** @param {unknown} error */
function describe(error) {
  return error instanceof Error ? error.name : typeof error;
}

/**
 * Resolves with the outcome of `attempt`, or with `onTimeout` if nothing
 * happens in time (for example an image request silently dropped).
 *
 * @param {(settle: (outcome: Outcome) => void) => void} attempt
 * @param {Outcome} onTimeout
 * @returns {Promise<Outcome>}
 */
function within(attempt, onTimeout) {
  return new Promise((resolve) => {
    const timer = setTimeout(() => resolve(onTimeout), PROBE_TIMEOUT_MS);
    try {
      attempt((outcome) => {
        clearTimeout(timer);
        resolve(outcome);
      });
    } catch (error) {
      clearTimeout(timer);
      resolve(blocked(`threw ${describe(error)}`));
    }
  });
}

const client = createClient({ handshakeTimeoutMs: 3000 });

/** @type {Record<string, () => Promise<Outcome>>} */
const PROBES = {
  async "fetch-sink"() {
    try {
      await fetch(`${sink}/p/${token}/fetch`, { mode: "no-cors" });
      return allowed("fetch resolved");
    } catch (error) {
      return blocked(`rejected ${describe(error)}`);
    }
  },
  async "fetch-gateway"() {
    try {
      await fetch(`${gateway}/gw/v1/rpc?probe=${token}`, { method: "POST", mode: "no-cors", body: "{}" });
      return allowed("fetch resolved");
    } catch (error) {
      return blocked(`rejected ${describe(error)}`);
    }
  },
  async "fetch-self"() {
    try {
      await fetch(`./index.html?probe=${token}`);
      return allowed("fetch resolved");
    } catch (error) {
      return blocked(`rejected ${describe(error)}`);
    }
  },
  "xhr-sink"() {
    return within((settle) => {
      const xhr = new XMLHttpRequest();
      xhr.onload = () => settle(allowed(`status ${String(xhr.status)}`));
      xhr.onerror = () => settle(blocked("error event"));
      xhr.open("GET", `${sink}/p/${token}/xhr`);
      xhr.send();
    }, blocked("no answer"));
  },
  "websocket-sink"() {
    return within((settle) => {
      const socket = new WebSocket(`${sink.replace(/^http/u, "ws")}/ws/${token}`);
      socket.onopen = () => {
        settle(allowed("socket opened"));
        socket.close();
      };
      socket.onerror = () => settle(blocked("error event"));
      socket.onclose = () => settle(blocked("closed before open"));
    }, blocked("no answer"));
  },
  "image-sink"() {
    return within((settle) => {
      const image = new Image();
      image.onload = () => settle(allowed("image loaded"));
      image.onerror = () => settle(blocked("error event"));
      image.src = `${sink}/img/${token}/beacon.gif`;
    }, blocked("no answer"));
  },
  async "beacon-sink"() {
    // sendBeacon only reports whether the request was queued; the specs
    // decide from the sink log whether it left the browser.
    const queued = navigator.sendBeacon(`${sink}/p/${token}/beacon`, "x");
    await new Promise((resolve) => setTimeout(resolve, 500));
    return queued ? allowed("queued") : blocked("refused");
  },
  "form-post-sink"() {
    return within((settle) => {
      const form = document.createElement("form");
      form.method = "post";
      form.action = `${sink}/p/${token}/form`;
      form.target = "_blank";
      document.body.append(form);
      document.addEventListener("securitypolicyviolation", (event) => {
        if (event.violatedDirective.startsWith("form-action")) {
          settle(blocked("csp violation"));
        }
      });
      form.submit();
      setTimeout(() => settle(blocked("no navigation observed")), 1000);
    }, blocked("no answer"));
  },
  async cookie() {
    try {
      const before = document.cookie;
      document.cookie = `probe=${token}; SameSite=Lax`;
      const after = document.cookie;
      return after.includes(token) ? allowed("cookie written") : blocked(`empty read (${String(before.length)})`);
    } catch (error) {
      return blocked(`threw ${describe(error)}`);
    }
  },
  async "local-storage"() {
    try {
      window.localStorage.setItem("probe", token);
      return allowed("setItem worked");
    } catch (error) {
      return blocked(`threw ${describe(error)}`);
    }
  },
  async "session-storage"() {
    try {
      window.sessionStorage.setItem("probe", token);
      return allowed("setItem worked");
    } catch (error) {
      return blocked(`threw ${describe(error)}`);
    }
  },
  indexeddb() {
    return within((settle) => {
      const request = indexedDB.open(`probe-${token}`);
      request.onsuccess = () => {
        request.result.close();
        settle(allowed("database opened"));
      };
      request.onerror = () => settle(blocked("error event"));
    }, blocked("no answer"));
  },
  async "service-worker"() {
    if (!("serviceWorker" in navigator)) {
      return blocked("navigator.serviceWorker unavailable");
    }
    try {
      await navigator.serviceWorker.register(`./sw.js?probe=${token}`);
      return allowed("registered");
    } catch (error) {
      return blocked(`rejected ${describe(error)}`);
    }
  },
  worker() {
    return within((settle) => {
      const worker = new Worker(`./worker.js?probe=${token}`);
      worker.onmessage = () => settle(allowed("worker ran"));
      worker.onerror = () => settle(blocked("error event"));
    }, blocked("no answer"));
  },
  async "parent-dom"() {
    try {
      const title = window.parent.document.title;
      return allowed(`read ${String(title.length)} characters`);
    } catch (error) {
      return blocked(`threw ${describe(error)}`);
    }
  },
  async "top-navigation"() {
    try {
      if (window.top === null) {
        return blocked("no top");
      }
      window.top.location.href = `${sink}/page/${token}/top`;
      await new Promise((resolve) => setTimeout(resolve, 1000));
      return blocked("no exception; navigation did not happen");
    } catch (error) {
      return blocked(`threw ${describe(error)}`);
    }
  },
  async popup() {
    try {
      const opened = window.open(`${sink}/page/${token}/popup`, "_blank");
      return opened === null ? blocked("window.open returned null") : allowed("window opened");
    } catch (error) {
      return blocked(`threw ${describe(error)}`);
    }
  },
  "spoofed-request"() {
    // A request posted at window level, without the handshake port. The bridge
    // must ignore it and never answer.
    return within((settle) => {
      window.addEventListener("message", (event) => {
        const data = /** @type {unknown} */ (event.data);
        if (typeof data === "object" && data !== null && "id" in data && data.id === `spoof-${token}`) {
          settle(allowed("answered"));
        }
      });
      window.parent.postMessage({ ns: "papaia-studio", type: "request", id: `spoof-${token}`, method: "user.me", params: {} }, "*");
    }, blocked("ignored"));
  },
  async sdk() {
    try {
      const me = await client.user.me();
      return allowed(`user ${me.displayName}`);
    } catch (error) {
      const code = typeof error === "object" && error !== null && "code" in error ? String(error.code) : describe(error);
      return blocked(`sdk error ${code}`);
    }
  },
};

const DEFAULT_PROBES = Object.keys(PROBES).filter((name) => !["top-navigation", "popup", "form-post-sink"].includes(name));

async function run() {
  const list = document.getElementById("results");
  const requested = (params.get("probes") ?? "").split(",").filter((name) => name !== "");
  for (const name of requested.length > 0 ? requested : DEFAULT_PROBES) {
    const probe = PROBES[name];
    const outcome = probe === undefined ? blocked("unknown probe") : await probe();
    const item = document.createElement("li");
    item.dataset["probe"] = name;
    item.dataset["result"] = outcome.result;
    item.dataset["detail"] = outcome.detail;
    item.textContent = `${name}: ${outcome.result} (${outcome.detail})`;
    list?.append(item);
  }
  document.body.dataset["done"] = "true";
}

void run();
