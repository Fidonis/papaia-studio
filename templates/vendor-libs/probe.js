// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Renders one vetted library inside the sandboxed app frame and reports the
// outcome on <body> (data-result, data-trusted-types). The e2e suite reads
// those attributes; a library joins the vetted list only when it renders here
// without a single CSP report (contract §5 S3, ADR-0038).
//
// Libraries are loaded with dynamic import() from a computed path so the type
// checker does not try to type-check minified third-party code.
// @ts-check

const LIBS = /** @type {const} */ (["chart.js", "uplot", "preact-htm", "pico", "trusted-types-control"]);

/** @typedef {(typeof LIBS)[number]} Lib */

/**
 * @param {string} path module path relative to this file
 * @returns {Promise<Record<string, unknown>>}
 */
async function load(path) {
  const specifier = `./${path}`;
  return /** @type {Record<string, unknown>} */ (await import(specifier));
}

/** @param {string} tag */
function element(tag) {
  const node = document.createElement(tag);
  const stage = document.getElementById("stage");
  if (stage === null) {
    throw new Error("probe markup is missing #stage");
  }
  stage.append(node);
  return node;
}

/**
 * Chart.js (UMD build, loaded as a classic script by index.html).
 * @returns {Promise<string>}
 */
async function probeChart() {
  const ctor = /** @type {unknown} */ (Reflect.get(globalThis, "Chart"));
  if (typeof ctor !== "function") {
    return "Chart global missing";
  }
  const canvas = /** @type {HTMLCanvasElement} */ (element("canvas"));
  canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", "Probe chart");
  const Chart = /** @type {new (target: HTMLCanvasElement, config: unknown) => { destroy(): void }} */ (ctor);
  const chart = new Chart(canvas, {
    type: "bar",
    data: { labels: ["A", "B", "C"], datasets: [{ label: "Probe", data: [3, 5, 2] }] },
    options: { animation: false, responsive: false },
  });
  await Promise.resolve();
  const ok = canvas.width > 0 && canvas.height > 0;
  chart.destroy();
  return ok ? "ok" : "canvas not drawn";
}

/** @returns {Promise<string>} */
async function probeUplot() {
  const module = await load("uplot@1.6.31/uPlot.esm.js");
  const ctor = module["default"];
  if (typeof ctor !== "function") {
    return "uPlot export missing";
  }
  const UPlot = /** @type {new (options: unknown, data: unknown, target: HTMLElement) => { destroy(): void }} */ (ctor);
  const target = /** @type {HTMLDivElement} */ (element("div"));
  const plot = new UPlot(
    { width: 280, height: 160, series: [{}, { label: "Probe", stroke: "#1f6feb" }] },
    [
      [1, 2, 3],
      [3, 5, 2],
    ],
    target,
  );
  const ok = target.querySelector("canvas") !== null;
  plot.destroy();
  return ok ? "ok" : "no canvas";
}

/** @returns {Promise<string>} */
async function probePreactHtm() {
  const preact = await load("preact@10.24.3/preact.module.js");
  const htmModule = await load("htm@3.1.1/htm.module.js");
  const h = preact["h"];
  const render = preact["render"];
  const htm = htmModule["default"];
  if (typeof h !== "function" || typeof render !== "function" || typeof htm !== "function") {
    return "exports missing";
  }
  // htm turns tagged templates into h() calls: no HTML string reaches the DOM.
  const html = /** @type {(strings: TemplateStringsArray, ...values: unknown[]) => unknown} */ (htm.bind(h));
  const target = /** @type {HTMLDivElement} */ (element("div"));
  const name = "<img src=x>";
  /** @type {(vnode: unknown, parent: Element) => void} */ (render)(html`<p id="preact-out">Hello ${name}</p>`, target);
  const out = target.querySelector("#preact-out");
  // The value must stay text: an <img> element here would mean HTML injection.
  return out !== null && out.textContent === "Hello <img src=x>" && target.querySelector("img") === null ? "ok" : "unexpected output";
}

/** @returns {Promise<string>} */
async function probePico() {
  await Promise.resolve();
  const value = getComputedStyle(document.documentElement).getPropertyValue("--pico-font-family").trim();
  return value === "" ? "stylesheet not applied" : "ok";
}

/**
 * Proves the policy is active: an HTML string sink must throw where the
 * engine implements Trusted Types.
 * @returns {Promise<string>}
 */
async function probeTrustedTypes() {
  await Promise.resolve();
  const target = element("div");
  try {
    Reflect.set(target, "innerHTML", "<b>probe</b>");
  } catch {
    return "ok";
  }
  return target.querySelector("b") === null ? "ok" : "sink not blocked";
}

/** @type {Readonly<Record<Lib, () => Promise<string>>>} */
const PROBES = {
  "chart.js": probeChart,
  uplot: probeUplot,
  "preact-htm": probePreactHtm,
  pico: probePico,
  "trusted-types-control": probeTrustedTypes,
};

async function main() {
  const requested = new URLSearchParams(window.location.search).get("lib") ?? "";
  const lib = LIBS.find((candidate) => candidate === requested);
  const status = document.getElementById("status");
  let result = "unknown library";
  if (lib !== undefined) {
    try {
      result = await PROBES[lib]();
    } catch (error) {
      result = error instanceof Error ? `error: ${error.message}` : "error";
    }
  }
  document.body.dataset["trustedTypes"] = "trustedTypes" in globalThis ? "supported" : "unsupported";
  document.body.dataset["result"] = result;
  if (status !== null) {
    status.textContent = `${requested}: ${result}`;
  }
  document.body.dataset["ready"] = "true";
}

void main();
