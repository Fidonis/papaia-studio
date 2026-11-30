/**
 * Code examples for guided fixes (contract §4 M5). The server explains each
 * finding (`fix.<code>.explain` from the core); the console adds a short
 * example of the platform way to do the same thing.
 *
 * The code itself stays code, but every comment inside it is prose a person
 * reads, so comments and placeholder names follow the interface language: a
 * German screen with English comments in the example was the reason people
 * could not follow it. Examples are secondary help for whoever edits code;
 * people who built with a chat assistant get a ready instruction instead
 * (see `prompt.ts`).
 */
import type { Locale } from "../../i18n";

interface Words {
  readonly handlerHtml: string;
  readonly handlerJs: string;
  readonly handlerBody: string;
  readonly buttonId: string;
  readonly buttonLabel: string;
  readonly scriptHtml: string;
  readonly vendor: string;
  readonly network: string;
  readonly innerHtml: string;
  readonly storageManifest: string;
  readonly storageJs: string;
}

const WORDS: Readonly<Record<Locale, Words>> = {
  de: {
    handlerHtml: "index.html: id statt onclick",
    handlerJs: "app.js, geladen mit <script type=\"module\" src=\"app.js\"></script>",
    handlerBody: "hier steht, was bisher im onclick-Attribut stand",
    buttonId: "aktualisieren",
    buttonLabel: "Aktualisieren",
    scriptHtml: "index.html: das Skript liegt in app.js",
    vendor: "Datei herunterladen, unter vendor/ ablegen und in der Lockdatei eintragen",
    network: "Statt fetch(): eine freigegebene Datensicht lesen oder ein Werkzeug aus dem Katalog aufrufen",
    innerHtml: "Statt element.innerHTML = ...",
    storageManifest: "papaia-studio.yaml",
    storageJs: "app.js: statt localStorage",
  },
  en: {
    handlerHtml: "index.html: an id instead of onclick",
    handlerJs: "app.js, loaded with <script type=\"module\" src=\"app.js\"></script>",
    handlerBody: "what used to be in the onclick attribute goes here",
    buttonId: "refresh",
    buttonLabel: "Refresh",
    scriptHtml: "index.html: the script lives in app.js",
    vendor: "Download the file, put it under vendor/ and list it in the lockfile",
    network: "Instead of fetch(): read an approved data view or call a catalog tool",
    innerHtml: "Instead of element.innerHTML = ...",
    storageManifest: "papaia-studio.yaml",
    storageJs: "app.js: instead of localStorage",
  },
};

const BUILDERS: Readonly<Record<string, (w: Words) => readonly string[]>> = {
  "html.inline_handler": (w) => [
    `<!-- ${w.handlerHtml} -->`,
    `<button id="${w.buttonId}">${w.buttonLabel}</button>`,
    "",
    `// ${w.handlerJs}`,
    `document.querySelector("#${w.buttonId}")?.addEventListener("click", () => {`,
    `  // ${w.handlerBody}`,
    "});",
  ],
  "html.inline_script": (w) => [
    `<!-- ${w.scriptHtml} -->`,
    "<script type=\"module\" src=\"app.js\"></script>",
  ],
  "url.external": (w) => [
    `<!-- ${w.vendor} -->`,
    "<script type=\"module\" src=\"vendor/library@1.0.0/library.js\"></script>",
  ],
  "js.network_api": (w) => [
    `// ${w.network}`,
    "const rows = await studio.data.view(\"open-orders\", { status: \"open\" });",
    "const order = await studio.data.call(\"erp\", \"get_order\", { id });",
  ],
  "js.inner_html": (w) => [
    `// ${w.innerHtml}`,
    "const item = document.createElement(\"li\");",
    "item.textContent = order.title;",
    "list.append(item);",
  ],
  "js.browser_storage": (w) => [
    `# ${w.storageManifest}`,
    "spec:",
    "  store:",
    "    tables:",
    "      - name: notes",
    "        columns: [{ name: text, type: text }]",
    "",
    `// ${w.storageJs}`,
    "await studio.store.insert(\"notes\", { text });",
  ],
};

/** Example code for a guided fix in `locale`, or `null` when the explanation suffices. */
export function snippetFor(code: string, locale: Locale = "en"): string | null {
  const build = BUILDERS[code];
  return build === undefined ? null : build(WORDS[locale]).join("\n");
}
