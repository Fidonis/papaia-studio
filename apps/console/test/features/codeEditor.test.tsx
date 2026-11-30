/**
 * The code editor under the shell CSP: it shows the file's text, and it hands
 * the page's style nonce to CodeMirror so its one `<style>` element is allowed
 * by `style-src 'self' 'nonce-…'` (without the nonce the browser drops the
 * base styles and the editor shows line numbers only).
 */
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { CodeEditor, cspNonce } from "../../src/features/builder/CodeEditor";

const NONCE = "f63f580deffd8c196ef76757e2a79e0a";

function setNonce(value: string | undefined): void {
  document.head.querySelector('meta[name="papaia-csp-nonce"]')?.remove();
  if (value === undefined) return;
  const meta = document.createElement("meta");
  meta.name = "papaia-csp-nonce";
  meta.content = value;
  document.head.append(meta);
}

afterEach(() => {
  setNonce(undefined);
});

describe("code editor", () => {
  it("shows the file's text in a named, editable text box", async () => {
    render(<CodeEditor path="index.html" value={"<h1>Werkzeugausleihe</h1>\n<p>Hallo</p>"} onChange={() => undefined} label="Code of index.html" />);
    const box = await screen.findByRole("textbox", { name: "Code of index.html" });
    expect(box).toHaveTextContent("<h1>Werkzeugausleihe</h1>");
    expect(box).toHaveTextContent("<p>Hallo</p>");
  });

  it("mounts CodeMirror's styles with the page's CSP nonce", () => {
    setNonce(NONCE);
    render(<CodeEditor path="app.css" value="body { color: red; }" onChange={() => undefined} label="Code of app.css" />);
    const styles = [...document.head.querySelectorAll("style")];
    expect(styles.some((s) => s.getAttribute("nonce") === NONCE && s.textContent.includes(".cm-"))).toBe(true);
  });

  it("reads only a real nonce, never the unreplaced placeholder", () => {
    setNonce("__PAPAIA_CSP_NONCE__");
    expect(cspNonce()).toBeUndefined();
    setNonce("");
    expect(cspNonce()).toBeUndefined();
    setNonce("x'; style-src *");
    expect(cspNonce()).toBeUndefined();
    setNonce(NONCE);
    expect(cspNonce()).toBe(NONCE);
  });
});
