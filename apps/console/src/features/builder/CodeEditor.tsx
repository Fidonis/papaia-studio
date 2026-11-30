/**
 * CodeMirror 6 editor.
 *
 * Accessibility: the editable element gets an accessible name, Tab is *not*
 * captured (so keyboard users can leave the editor, WCAG 2.1.2; indentation is
 * available via the standard indent commands), and CodeMirror's own search and
 * history keymaps are enabled.
 *
 * CSP: in a document (as opposed to a shadow root) CodeMirror injects its
 * base styles as one `<style>` element, which `style-src 'self'` blocks; the
 * editor then shows line numbers but no text. The console's web server puts a
 * fresh nonce into the CSP header and into `<meta name="papaia-csp-nonce">`
 * of every HTML response, and the editor hands it to CodeMirror
 * (`EditorView.cspNonce`). No `'unsafe-inline'` is needed.
 */
import { defaultKeymap, history, historyKeymap, indentLess, indentMore } from "@codemirror/commands";
import { css } from "@codemirror/lang-css";
import { html } from "@codemirror/lang-html";
import { javascript } from "@codemirror/lang-javascript";
import { json } from "@codemirror/lang-json";
import { markdown } from "@codemirror/lang-markdown";
import { yaml } from "@codemirror/lang-yaml";
import { bracketMatching, defaultHighlightStyle, indentOnInput, syntaxHighlighting } from "@codemirror/language";
import { EditorState, type Extension } from "@codemirror/state";
import { EditorView, highlightActiveLine, keymap, lineNumbers } from "@codemirror/view";
import { type ReactNode, useEffect, useRef } from "react";

/** Placeholder the web server replaces; still present when no server did (development). */
const NONCE_PLACEHOLDER = "__PAPAIA_CSP_NONCE__";

/**
 * The CSP style nonce of this page, if the server set one. Only a plain
 * token is accepted; anything else (the placeholder, an empty value) means
 * "no nonce", and CodeMirror then mounts its styles without one.
 */
export function cspNonce(doc: Document = document): string | undefined {
  const value = doc.querySelector('meta[name="papaia-csp-nonce"]')?.getAttribute("content") ?? "";
  return value !== NONCE_PLACEHOLDER && /^[A-Za-z0-9+/_=-]{16,128}$/u.test(value) ? value : undefined;
}

/** Language support by file extension. */
export function languageFor(path: string): Extension[] {
  const ext = path.slice(path.lastIndexOf(".") + 1).toLowerCase();
  switch (ext) {
    case "js":
    case "mjs":
      return [javascript()];
    case "ts":
      return [javascript({ typescript: true })];
    case "jsx":
    case "tsx":
      return [javascript({ jsx: true, typescript: ext === "tsx" })];
    case "html":
    case "htm":
      return [html()];
    case "css":
      return [css()];
    case "json":
      return [json()];
    case "md":
      return [markdown()];
    case "yaml":
    case "yml":
      return [yaml()];
    default:
      return [];
  }
}

export interface CodeEditorProps {
  readonly path: string;
  readonly value: string;
  readonly onChange: (value: string) => void;
  /** Accessible name, e.g. "Code of index.html". */
  readonly label: string;
  readonly readOnly?: boolean;
  /** Moves the selection to a 1-based line; change `nonce` to jump again to the same line. */
  readonly goTo?: { readonly line: number; readonly nonce: number } | undefined;
  /** Ctrl/Cmd+S inside the editor. */
  readonly onSave?: () => void;
}

/**
 * Editor colours from the console's design tokens, so the editor follows the
 * light and dark theme (and forced colours) without a second theme object.
 */
const tokenTheme = EditorView.theme({
  "&": { color: "var(--color-text)", backgroundColor: "var(--color-surface-raised)", height: "100%" },
  ".cm-content": { caretColor: "var(--color-text)", fontFamily: "var(--font-mono)", fontSize: "var(--text-sm)" },
  ".cm-gutters": { backgroundColor: "var(--color-surface)", color: "var(--color-text-muted)", borderRight: "1px solid var(--color-border-subtle)" },
  ".cm-activeLine": { backgroundColor: "var(--color-surface-hover)" },
  ".cm-activeLineGutter": { backgroundColor: "var(--color-surface-hover)" },
  "&.cm-focused": { outline: "2px solid var(--color-focus)", outlineOffset: "-2px" },
  ".cm-selectionBackground, &.cm-focused .cm-selectionBackground": { backgroundColor: "var(--color-primary-surface)" },
});

export function CodeEditor({ path, value, onChange, label, readOnly = false, goTo, onSave }: CodeEditorProps): ReactNode {
  const host = useRef<HTMLDivElement>(null);
  const view = useRef<EditorView | undefined>(undefined);
  const onChangeRef = useRef(onChange);
  const onSaveRef = useRef(onSave);
  useEffect(() => {
    onChangeRef.current = onChange;
    onSaveRef.current = onSave;
  });

  // One editor per file: switching files creates a fresh state (own undo history).
  useEffect(() => {
    const parent = host.current;
    if (parent === null) {
      return undefined;
    }
    const nonce = cspNonce();
    const editor = new EditorView({
      parent,
      state: EditorState.create({
        doc: value,
        extensions: [
          ...(nonce === undefined ? [] : [EditorView.cspNonce.of(nonce)]),
          lineNumbers(),
          history(),
          highlightActiveLine(),
          indentOnInput(),
          bracketMatching(),
          syntaxHighlighting(defaultHighlightStyle, { fallback: true }),
          keymap.of([
            {
              key: "Mod-s",
              preventDefault: true,
              run: () => {
                onSaveRef.current?.();
                return true;
              },
            },
            ...defaultKeymap,
            ...historyKeymap,
            { key: "Mod-]", run: indentMore },
            { key: "Mod-[", run: indentLess },
          ]),
          tokenTheme,
          EditorState.readOnly.of(readOnly),
          // An explicit tabindex marks the scroll region's content as focusable for
          // assistive technology (axe scrollable-region-focusable) without a second tab stop.
          EditorView.contentAttributes.of({ "aria-label": label, tabindex: "0" }),
          EditorView.updateListener.of((update) => {
            if (update.docChanged) {
              onChangeRef.current(update.state.doc.toString());
            }
          }),
          ...languageFor(path),
        ],
      }),
    });
    view.current = editor;
    return () => {
      editor.destroy();
      view.current = undefined;
    };
    // Re-created only when the file changes; `value` updates are applied below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, readOnly, label]);

  // External value changes (file loaded, assistant inserted code) replace the document.
  useEffect(() => {
    const editor = view.current;
    if (editor !== undefined && editor.state.doc.toString() !== value) {
      editor.dispatch({ changes: { from: 0, to: editor.state.doc.length, insert: value } });
    }
  }, [value]);

  // Jump to a line (from a check finding).
  useEffect(() => {
    const editor = view.current;
    if (editor === undefined || goTo === undefined) return;
    const line = Math.min(Math.max(1, goTo.line), editor.state.doc.lines);
    const target = editor.state.doc.line(line);
    editor.dispatch({ selection: { anchor: target.from, head: target.to }, scrollIntoView: true });
    editor.focus();
  }, [goTo]);

  return <div ref={host} className="editor" />;
}
