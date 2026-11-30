// Local development shell of `papaia-studio dev`.
//
// Mirrors what the console's app runner does in production: it creates the
// shell bridge from @papaia-studio/sdk *before* the sandboxed iframe starts loading,
// attaches the app identity from its own state (never from the app), and
// answers SDK calls through a transport. Here the transport is the in-memory
// mock gateway, fed with the app's fixtures. On every file change the server
// sends a `reload` event; the shell then replaces the iframe and the bridge
// together, because a bridge accepts exactly one handshake in its lifetime.
//
// All text from fixtures, manifests or the app is inserted with textContent,
// never as HTML.
import { createBridge } from "/_sdk/bridge/index.js";
import { createMockTransport, parseMockFixtures } from "/_sdk/mock/index.js";

const NOTICE_MS = 5000;

const stage = document.getElementById("ty-stage");
const scopeList = document.getElementById("ty-scopes");
const problemBox = document.getElementById("ty-problems");
const notices = document.getElementById("ty-notices");
const reloadInfo = document.getElementById("ty-reload");
const appName = document.getElementById("ty-app-name");

/** @type {{ iframe: HTMLIFrameElement, bridge: { dispose(): void } } | null} */
let current = null;

function showProblems(problems) {
  problemBox.replaceChildren();
  if (problems.length === 0) {
    problemBox.hidden = true;
    return;
  }
  const list = document.createElement("ul");
  for (const text of problems) {
    const item = document.createElement("li");
    item.textContent = text;
    list.append(item);
  }
  problemBox.append(list);
  problemBox.hidden = false;
}

function showScopes(scopes) {
  scopeList.replaceChildren();
  for (const scope of scopes.length > 0 ? scopes : ["(none declared)"]) {
    const item = document.createElement("li");
    item.textContent = scope;
    scopeList.append(item);
  }
}

function notify(message, level) {
  const note = document.createElement("div");
  note.className = `notice notice-${level}`;
  note.setAttribute("role", level === "error" ? "alert" : "status");
  note.textContent = message;
  notices.append(note);
  setTimeout(() => {
    note.remove();
  }, NOTICE_MS);
}

function download(file) {
  const link = document.createElement("a");
  link.href = file.url;
  link.download = file.filename;
  link.rel = "noopener";
  document.body.append(link);
  link.click();
  link.remove();
}

function entryUrl(origin, entry) {
  return `${origin}/${entry.split("/").map(encodeURIComponent).join("/")}`;
}

async function loadConfig() {
  const response = await fetch("/_dev/config.json", { cache: "no-store" });
  if (!response.ok) {
    throw new Error(`The development server answered ${String(response.status)}.`);
  }
  return response.json();
}

async function mount(reason) {
  let config;
  try {
    config = await loadConfig();
  } catch (error) {
    showProblems([`Cannot load the app configuration: ${String(error)}`]);
    return;
  }
  const problems = [...config.problems];
  let fixtures = {};
  try {
    fixtures = parseMockFixtures(config.fixtures);
  } catch (error) {
    problems.push(error instanceof Error ? error.message : String(error));
  }
  showProblems(problems);
  showScopes(config.scopes);
  appName.textContent = config.app.name;
  document.title = `${config.app.name} (local development)`;

  if (current !== null) {
    current.bridge.dispose();
    current.iframe.remove();
    current = null;
  }

  const iframe = document.createElement("iframe");
  for (const token of stage.dataset.sandbox.split(" ")) {
    iframe.sandbox.add(token);
  }
  iframe.title = config.app.name;
  iframe.referrerPolicy = "no-referrer";
  iframe.className = "app-frame";

  // The bridge must listen before the iframe document can send its hello.
  const bridge = createBridge({
    iframe,
    appContext: { appId: `local:${config.app.slug}`, appSlug: config.app.slug, version: "dev" },
    transport: createMockTransport(fixtures),
    host: {
      copy: (text) => navigator.clipboard.writeText(text),
      notify: ({ message, level }) => {
        notify(message, level);
      },
      setTitle: (title) => {
        document.title = `${title} (local development)`;
      },
      navigate: (innerPath) => {
        history.replaceState(null, "", `/a/${config.app.slug}${innerPath}`);
      },
      download,
      onKilled: () => {
        notify("This app has been switched off.", "error");
      },
      onSecurityEvent: (event) => {
        console.warn("papaia-studio dev: security event from the app frame", event.kind);
      },
    },
  });
  iframe.src = entryUrl(config.app_origin, config.entry);
  stage.append(iframe);
  current = { iframe, bridge };
  if (reason !== "initial") {
    reloadInfo.textContent = `Reloaded at ${new Date().toLocaleTimeString()}`;
  }
}

const events = new EventSource("/_dev/events");
events.addEventListener("reload", () => {
  void mount("change");
});
events.addEventListener("error", () => {
  reloadInfo.textContent = "Development server not reachable. Is 'papaia-studio dev' still running?";
});
events.addEventListener("open", () => {
  if (reloadInfo.textContent.startsWith("Development server")) {
    reloadInfo.textContent = "";
  }
});

void mount("initial");
