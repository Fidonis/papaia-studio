/**
 * The console inside the gateway's kit frame (ADR-0084): it mounts into
 * main#pk-main and takes language and appearance from the first byte.
 */
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { afterEach, describe, expect, it } from "vitest";

import { moduleWayBack } from "../src/features/runner/wayBack";
import { frameLanguage, frameTheme, inFrame, MOUNT_ID, mountPoint } from "../src/lib/frame";

function frameDocument(lang: string, theme: string | null): Document {
  const doc = document.implementation.createHTMLDocument("Studio");
  doc.documentElement.lang = lang;
  if (theme !== null) doc.documentElement.setAttribute("data-theme", theme);
  doc.body.innerHTML = [
    '<div class="pk-shell"><main id="pk-main" tabindex="-1">',
    '<link rel="stylesheet" href="/assets/index-a.css" data-pk-console>',
    '<meta name="papaia-csp-nonce" content="n0nce">',
    '<meta name="papaia-way-back" content="{&quot;title&quot;:&quot;Flow&quot;,&quot;url&quot;:&quot;https://flow.example.test/&quot;}">',
    '<script type="module" src="/assets/index-b.js"></script>',
    "</main></div>",
  ].join("");
  return doc;
}

afterEach(() => {
  document.documentElement.removeAttribute("data-theme");
});

describe("mount point", () => {
  it("is the kit frame's main region, with the bundle's stylesheets moved into head", () => {
    const doc = frameDocument("de", "dark");
    const main = mountPoint(doc);
    expect(main.id).toBe(MOUNT_ID);
    expect(main.tagName).toBe("MAIN");
    // React replaces the children of its root; the stylesheet and the nonce must survive.
    expect(doc.head.querySelector('link[href="/assets/index-a.css"]')).not.toBeNull();
    expect(doc.head.querySelector('meta[name="papaia-csp-nonce"]')?.getAttribute("content")).toBe("n0nce");
    expect(main.querySelector("link, meta")).toBeNull();
    main.replaceChildren();
    expect(moduleWayBack(doc)).toEqual({ kind: "module", title: "Flow", url: "https://flow.example.test/" });
  });

  it("refuses a document without the main region", () => {
    const doc = document.implementation.createHTMLDocument("x");
    expect(() => mountPoint(doc)).toThrow(/pk-main/u);
  });

  it("is where the entry renders the console", () => {
    const here = dirname(fileURLToPath(import.meta.url));
    const entry = readFileSync(join(here, "..", "src", "main.tsx"), "utf8");
    expect(entry).toContain("createRoot(mountPoint())");
    expect(entry).not.toContain('getElementById("root")');
    const dev = readFileSync(join(here, "..", "index.html"), "utf8");
    expect(dev).toContain('<main id="pk-main" tabindex="-1"></main>');
  });
});

describe("language and appearance of the frame", () => {
  it("come from the first byte of the frame", () => {
    expect(frameLanguage(frameDocument("en", "dark"))).toBe("en");
    expect(frameTheme(frameDocument("en", "dark"))).toBe("dark");
    expect(frameTheme(frameDocument("de", null))).toBe("system");
  });

  it("are not taken from a document that is not the frame (Vite dev entry)", () => {
    const doc = document.implementation.createHTMLDocument("dev");
    doc.documentElement.lang = "en";
    expect(inFrame(doc)).toBe(false);
    expect(frameLanguage(doc)).toBeUndefined();
    expect(frameTheme(doc)).toBeUndefined();
  });
});
