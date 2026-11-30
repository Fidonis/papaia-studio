// Bridge attacker: speaks the wire protocol by hand (no SDK) to try what a
// malicious app could send. Scenarios are selected with ?scenario=a,b and
// each records its observation in the DOM for the Playwright specs.

const params = new URLSearchParams(location.search);
const WAIT_MS = 1500;

/**
 * Performs the handshake on a fresh channel.
 *
 * @param {number} timeoutMs
 * @returns {Promise<MessagePort | null>} the connected port, or null without welcome
 */
function handshake(timeoutMs = 3000) {
  return new Promise((resolve) => {
    const channel = new MessageChannel();
    const timer = setTimeout(() => {
      channel.port1.close();
      resolve(null);
    }, timeoutMs);
    channel.port1.onmessage = (event) => {
      const data = /** @type {{ type?: string }} */ (event.data);
      if (data.type === "welcome") {
        clearTimeout(timer);
        resolve(channel.port1);
      }
    };
    window.parent.postMessage({ ns: "papaia-studio", type: "hello", protocols: [1], sdk: "attacker" }, "*", [channel.port2]);
  });
}

/**
 * Sends one request and waits for its response.
 *
 * @param {MessagePort} port
 * @param {Record<string, unknown>} message fields beyond ns/type
 * @param {number} [timeoutMs]
 * @returns {Promise<Record<string, unknown> | null>} the response, or null if none arrived
 */
function request(port, message, timeoutMs = 5000) {
  return new Promise((resolve) => {
    const timer = setTimeout(() => resolve(null), timeoutMs);
    port.addEventListener("message", (event) => {
      const data = /** @type {Record<string, unknown>} */ (event.data);
      if (data["type"] === "response" && data["id"] === message["id"]) {
        clearTimeout(timer);
        resolve(data);
      }
    });
    port.start();
    port.postMessage({ ns: "papaia-studio", type: "request", ...message });
  });
}

/** @param {Record<string, unknown> | null} response */
function codeOf(response) {
  if (response === null) {
    return "no-response";
  }
  if (response["ok"] === true) {
    return "ok";
  }
  const error = /** @type {{ code?: unknown } | undefined} */ (response["error"]);
  return `error:${String(error?.code)}`;
}

/** @type {Record<string, () => Promise<string>>} */
const SCENARIOS = {
  /** Runs in a frame the shell did not bridge: its hello must be ignored. */
  async "foreign-hello"() {
    const port = await handshake(WAIT_MS);
    return port === null ? "ignored" : "welcomed";
  },
  /** Identity fields supplied by the app must be dropped by the bridge. */
  async "spoof-identity"() {
    const port = await handshake();
    if (port === null) {
      return "no-handshake";
    }
    const response = await request(port, {
      id: "spoof-1",
      method: "user.me",
      params: {},
      app_id: "app-of-someone-else",
      app_slug: "payroll",
      version: "rel-forged",
      release: "rel-forged",
    });
    return codeOf(response);
  },
  /** Params above the 1 MiB bridge limit never reach the gateway. */
  async oversized() {
    const port = await handshake();
    if (port === null) {
      return "no-handshake";
    }
    const big = "x".repeat(1024 * 1024 + 1024);
    return codeOf(await request(port, { id: "big-1", method: "store.insert", params: { table: "notes", rows: [{ text: big }] } }));
  },
  /** Methods outside the protocol are refused by the bridge. */
  async "unknown-method"() {
    const port = await handshake();
    if (port === null) {
      return "no-handshake";
    }
    return codeOf(await request(port, { id: "m-1", method: "admin.killswitch.release", params: {} }));
  },
  /** Structured clone can carry Dates and Maps; the protocol allows JSON data only. */
  async "non-json-params"() {
    const port = await handshake();
    if (port === null) {
      return "no-handshake";
    }
    return codeOf(await request(port, { id: "d-1", method: "store.insert", params: { table: "notes", rows: [{ when: new Date(0) }] } }));
  },
  /** After the handshake, a request posted at window level is ignored. */
  async "window-request"() {
    const port = await handshake();
    if (port === null) {
      return "no-handshake";
    }
    return new Promise((resolve) => {
      const timer = setTimeout(() => resolve("ignored"), WAIT_MS);
      const listen = (/** @type {MessageEvent} */ event) => {
        if (/** @type {{ id?: unknown }} */ (event.data).id === "w-1") {
          clearTimeout(timer);
          resolve("answered");
        }
      };
      window.addEventListener("message", listen);
      port.addEventListener("message", listen);
      port.start();
      window.parent.postMessage({ ns: "papaia-studio", type: "request", id: "w-1", method: "user.me", params: {} }, "*");
    });
  },
  /** A second hello after a successful handshake gets no welcome. */
  async "second-hello"() {
    const first = await handshake();
    if (first === null) {
      return "no-handshake";
    }
    const second = await handshake(WAIT_MS);
    return second === null ? "ignored" : "welcomed";
  },
  /** More than 32 concurrent requests: the excess is refused with rate_limited. */
  async flood() {
    const port = await handshake();
    if (port === null) {
      return "no-handshake";
    }
    const answers = await Promise.all(
      Array.from({ length: 40 }, (_, index) => request(port, { id: `f-${String(index)}`, method: "user.me", params: {} })),
    );
    const limited = answers.filter((answer) => codeOf(answer) === "error:rate_limited").length;
    const ok = answers.filter((answer) => codeOf(answer) === "ok").length;
    return `ok=${String(ok)} rate_limited=${String(limited)}`;
  },
};

async function run() {
  const list = document.getElementById("results");
  for (const name of (params.get("scenario") ?? "").split(",").filter((s) => s !== "")) {
    const scenario = SCENARIOS[name];
    const result = scenario === undefined ? "unknown-scenario" : await scenario();
    const item = document.createElement("li");
    item.dataset["scenario"] = name;
    item.dataset["result"] = result;
    item.textContent = `${name}: ${result}`;
    list?.append(item);
  }
  document.body.dataset["done"] = "true";
}

void run();
