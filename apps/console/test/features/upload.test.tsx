/**
 * Bundle import (contract §4 M5): selection rules, grouping of findings,
 * the dialog flow from upload to applying automatic fixes, and accessibility.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { FixHint, ImportResult } from "../../src/api/contract02";
import { fixFor, groupBySeverity } from "../../src/features/upload/FixList";
import { IMPORT_LIMITS, selectionOf } from "../../src/features/upload/files";
import { foldedHosts, presentedCounts, presentedFindings, scriptFixBreaksHandlers } from "../../src/features/upload/findings";
import { buildAssistantPrompt } from "../../src/features/upload/prompt";
import { snippetFor } from "../../src/features/upload/snippets";
import { NewAppPage } from "../../src/features/myapps/NewAppPage";
import { UploadDialog } from "../../src/features/upload/UploadDialog";
import { axe, json, renderWithProviders } from "../utils";

function file(name: string, size = 10, type = ""): File {
  return new File([new Uint8Array(size)], name, { type });
}

const FIX: FixHint = {
  id: "html.inline_script:index.html:3",
  code: "html.inline_script",
  file: "index.html",
  line: 3,
  kind: "auto",
  title_key: "fix.html.inline_script.title",
  explain_key: "fix.html.inline_script.explain",
  patch: "--- a/index.html\n+++ b/index.html\n@@ -3 +3 @@\n-<script>run()</script>\n+<script type=\"module\" src=\"inline-1.js\"></script>",
};

const GUIDED: FixHint = { ...FIX, id: "js.network_api:app.js:9", code: "js.network_api", file: "app.js", line: 9, kind: "guided", patch: null };

const RESULT: ImportResult = {
  import_id: "imp-1",
  commit_sha: "abc",
  files_added: 3,
  files_replaced: 0,
  files_removed: 0,
  manifest_generated: true,
  entry: "index.html",
  report: {
    blocked: true,
    counts: { block: 2, warn: 0, info: 1 },
    findings: [
      { code: "html.inline_script", severity: "block", file: "index.html", line: 3, detail: null, message_key: "check.html.inline_script" },
      { code: "js.network_api", severity: "block", file: "app.js", line: 9, detail: null, message_key: "check.js.network_api" },
      { code: "import.dropped", severity: "info", file: "node_modules", line: null, detail: null, message_key: "check.import.dropped" },
    ],
  },
  fixes: [FIX, GUIDED],
  app: { id: "app-9", slug: "hello", name: "Hello" },
};

describe("selection", () => {
  it("sends one ZIP as an archive and refuses mixing it with files", () => {
    const zip = selectionOf([{ path: "app.zip", file: file("app.zip", 100, "application/zip") }]);
    expect(zip.ok && zip.payload.kind).toBe("archive");
    expect(selectionOf([{ path: "app.zip", file: file("app.zip") }, { path: "index.html", file: file("index.html") }])).toEqual({ ok: false, problem: "mixed" });
    expect(selectionOf([])).toEqual({ ok: false, problem: "empty" });
  });

  it("keeps folder paths and enforces the limits before uploading", () => {
    const folder = selectionOf([
      { path: "site/index.html", file: file("index.html") },
      { path: "site/app.js", file: file("app.js") },
    ]);
    expect(folder.ok && folder.label).toBe("site");
    expect(folder.ok && folder.payload.kind === "files" && folder.payload.files.map((f) => f.path)).toEqual(["site/index.html", "site/app.js"]);
    const many = Array.from({ length: IMPORT_LIMITS.entries + 1 }, (_, i) => ({ path: `f${String(i)}.js`, file: file("f.js") }));
    expect(selectionOf(many)).toEqual({ ok: false, problem: "too_many_files" });
    expect(selectionOf([{ path: "big.zip", file: file("big.zip", IMPORT_LIMITS.archiveBytes + 1) }])).toEqual({ ok: false, problem: "too_large" });
  });
});

describe("findings", () => {
  it("groups blocking findings first and pairs fixes by code, file and line", () => {
    expect(groupBySeverity(RESULT.report.findings).map((g) => g.severity)).toEqual(["block", "info"]);
    const [first] = RESULT.report.findings;
    expect(first === undefined ? undefined : fixFor(first, RESULT.fixes)?.id).toBe(FIX.id);
    expect(snippetFor("js.network_api")).toContain("studio.data.view");
    expect(snippetFor("unknown.code")).toBeNull();
  });
});

// The report a typical single-file chat export produces (UI-05): one fetch with a
// literal URL trips both the network and the address check on the same line.
const CHAT_EXPORT: ImportResult = {
  ...RESULT,
  report: {
    blocked: true,
    counts: { block: 3, warn: 2, info: 1 },
    findings: [
      { code: "js.network_api", severity: "block", file: "index.html", line: 16, detail: null, message_key: "check.js.network_api" },
      { code: "url.external", severity: "block", file: "index.html", line: 16, detail: "erp.example.com", message_key: "check.url.external" },
      { code: "url.external", severity: "block", file: "index.html", line: 6, detail: "cdn.jsdelivr.net", message_key: "check.url.external" },
      { code: "html.inline_handler", severity: "warn", file: "index.html", line: 11, detail: null, message_key: "check.html.inline_handler" },
      { code: "html.inline_script", severity: "warn", file: "index.html", line: 14, detail: null, message_key: "check.html.inline_script" },
      { code: "risk.tier", severity: "info", file: "papaia-studio.yaml", line: null, detail: "T", message_key: "check.risk.tier" },
    ],
  },
  fixes: [
    { id: "js.network_api:index.html:16", code: "js.network_api", file: "index.html", line: 16, kind: "guided", title_key: "fix.js.network_api.title", explain_key: "fix.js.network_api.explain", patch: null },
    { id: "url.external:index.html:16", code: "url.external", file: "index.html", line: 16, kind: "guided", title_key: "fix.url.external.title", explain_key: "fix.url.external.explain", patch: null },
    { id: "html.inline_handler:index.html:11", code: "html.inline_handler", file: "index.html", line: 11, kind: "guided", title_key: "fix.html.inline_handler.title", explain_key: "fix.html.inline_handler.explain", patch: null },
    { ...FIX, id: "html.inline_script:index.html:14", line: 14 },
  ],
};

describe("presentation of a chat export report", () => {
  const all = CHAT_EXPORT.report.findings;

  it("folds an address into the network finding on the same line, but keeps other addresses", () => {
    const shown = presentedFindings(all);
    expect(shown.filter((f) => f.code === "url.external").map((f) => f.line)).toEqual([6]);
    const network = shown.find((f) => f.code === "js.network_api");
    expect(network === undefined ? [] : foldedHosts(network, all)).toEqual(["erp.example.com"]);
    expect(presentedCounts(shown)).toEqual({ block: 2, warn: 2, info: 1 });
  });

  it("knows that moving the inline script breaks onclick handlers in the same file", () => {
    const script = all.find((f) => f.code === "html.inline_script");
    expect(script === undefined ? [] : scriptFixBreaksHandlers(script, all).map((f) => f.line)).toEqual([11]);
  });

  it("writes example comments in the interface language", () => {
    for (const code of ["html.inline_handler", "html.inline_script", "url.external", "js.network_api", "js.inner_html", "js.browser_storage"]) {
      const de = snippetFor(code, "de") ?? "";
      expect(de).not.toMatch(/Instead|Download|loaded with|lives in/u);
    }
    expect(snippetFor("js.network_api", "de")).toContain("Statt fetch()");
    // The handler example no longer invents an unrelated "#save"/save().
    expect(snippetFor("html.inline_handler", "en")).not.toContain("save");
  });

  it("builds an instruction with locations, the how-to and the rules", () => {
    const text = buildAssistantPrompt(
      [{ location: "index.html, line 16", title: "Load data", problem: "No network.", howTo: "Use studio.data.view.", hosts: ["erp.example.com"] }],
      null,
      { intro: "INTRO", problem: "Problem", howTo: "How", hosts: "Address", rules: "Rules", rulesFallback: "- no fetch", closing: "CLOSE" },
    );
    expect(text.split("\n")).toEqual([
      "INTRO",
      "",
      "1. index.html, line 16: Load data",
      "   Problem: No network.",
      "   How: Use studio.data.view.",
      "   Address: erp.example.com",
      "",
      "Rules:",
      "",
      "- no fetch",
      "",
      "CLOSE",
    ]);
  });
});

describe("upload dialog", () => {
  afterEach(() => {
    Reflect.deleteProperty(navigator, "clipboard");
  });

  it("guides a business user: chat instruction, tier, handler warning, re-upload into the same draft", async () => {
    const user = userEvent.setup();
    const writes: string[] = [];
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: (text: string) => { writes.push(text); return Promise.resolve(); } } });
    const { calls } = renderWithProviders(<UploadDialog open target={{ kind: "app", fields: { name: "Site", team: "ops" } }} onClose={() => undefined} />, {
      routes: {
        "POST /api/v1/apps:import": json(CHAT_EXPORT, 201),
        "GET /api/v1/builder/prompt-pack": { locale: "en", markdown: "# Build rules\n- Use the SDK.", libraries: [] },
        "GET /api/v1/apps/app-9/drafts/current": { id: "d-1", app_id: "app-9" },
        "POST /api/v1/apps/app-9/drafts/d-1:import": { ...RESULT, report: { blocked: false, counts: {}, findings: [] }, fixes: [] },
      },
    });
    const dialog = await screen.findByRole("dialog", { name: "Start from files" });
    const input = dialog.querySelector<HTMLInputElement>('input[type="file"][accept]');
    if (input === null) throw new Error("file input missing");
    await user.upload(input, file("index.html", 20, "text/html"));
    await user.click(within(dialog).getByRole("button", { name: "Upload and check" }));
    expect(await within(dialog).findByRole("heading", { name: "Have it fixed where the app was built" })).toBeInTheDocument();
    // The covered address is folded into the network finding.
    expect(within(dialog).getByText("Address in the code: erp.example.com")).toBeInTheDocument();
    expect(within(dialog).getByText("Address in the code: cdn.jsdelivr.net")).toBeInTheDocument();
    expect(within(dialog).getByText("Risk tier of this app: Tier T (team)")).toBeInTheDocument();
    expect(within(dialog).getByText("Buttons would stop working")).toBeInTheDocument();
    expect(await axe(dialog)).toHaveNoViolations();

    await user.click(within(dialog).getByRole("button", { name: "Copy instruction for all findings (4)" }));
    expect(await within(dialog).findByText(/Copied. Paste the text/u)).toBeInTheDocument();
    const [all] = writes;
    expect(all).toContain("index.html, line 16: ");
    expect(all).toContain("erp.example.com");
    expect(all).toContain("# Build rules");
    expect(all).not.toContain("Risk tier");

    // Re-upload goes into the draft of the app the first upload created.
    await user.click(within(dialog).getByRole("button", { name: "Upload corrected files" }));
    const again = await screen.findByRole("dialog", { name: "Upload files" });
    expect(within(again).getByRole("radio", { name: /Replace/u })).toBeChecked();
    const input2 = again.querySelector<HTMLInputElement>('input[type="file"][accept]');
    if (input2 === null) throw new Error("file input missing");
    await user.upload(input2, file("index.html", 20, "text/html"));
    await user.click(within(again).getByRole("button", { name: "Upload and check" }));
    expect(await within(again).findByText("No findings. The files pass every check.")).toBeInTheDocument();
    expect(calls.filter((c) => c.url.endsWith("apps:import"))).toHaveLength(1);
    const draftImport = calls.find((c) => c.url.endsWith("drafts/d-1:import"))?.init.body;
    expect((draftImport as FormData).get("mode")).toBe("replace");
  });

  it("shows the instruction to copy by hand when the clipboard is refused", async () => {
    const user = userEvent.setup();
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: () => Promise.reject(new Error("denied")) } });
    renderWithProviders(<UploadDialog open target={{ kind: "draft", appId: "a", draftId: "d" }} onClose={() => undefined} />, {
      routes: { "POST /api/v1/apps/a/drafts/d:import": CHAT_EXPORT },
    });
    const dialog = await screen.findByRole("dialog", { name: "Upload files" });
    const input = dialog.querySelector<HTMLInputElement>('input[type="file"][accept]');
    if (input === null) throw new Error("file input missing");
    await user.upload(input, file("index.html", 20, "text/html"));
    await user.click(within(dialog).getByRole("button", { name: "Upload and check" }));
    await user.click(await within(dialog).findByRole("button", { name: /Copy instruction for all findings/u }));
    expect(await within(dialog).findByText(/Copying was not possible/u)).toBeInTheDocument();
    // Prompt pack missing (404): the built-in rule summary stands in.
    expect(within(dialog).getByText(/No browser storage/u)).toBeInTheDocument();
  });

  it("uploads, shows the report and applies the chosen automatic fix", async () => {
    const { calls } = renderWithProviders(<UploadDialog open target={{ kind: "app", fields: { name: "Hello", team: "ops", purpose: "Greets" } }} onClose={() => undefined} />, {
      routes: {
        "POST /api/v1/apps:import": json(RESULT, 201),
        "GET /api/v1/apps/app-9/drafts/current": { id: "d-1", app_id: "app-9" },
        "POST /api/v1/apps/app-9/drafts/d-1/imports/imp-1:apply-fixes": { ...RESULT, report: { blocked: false, counts: { block: 1, warn: 0, info: 1 }, findings: RESULT.report.findings.slice(1) }, fixes: [GUIDED] },
      },
    });
    const dialog = await screen.findByRole("dialog", { name: "Start from files" });
    const start = within(dialog).getByRole("button", { name: "Upload and check" });
    expect(start).toBeDisabled();
    const input = dialog.querySelector<HTMLInputElement>('input[type="file"][accept]');
    if (input === null) throw new Error("file input missing");
    await userEvent.upload(input, file("index.html", 20, "text/html"));
    expect(await within(dialog).findByText(/Selected: index.html/u)).toBeInTheDocument();
    await userEvent.click(start);
    expect(await within(dialog).findByText("Imported: 3 new, 0 replaced, 0 removed.")).toBeInTheDocument();
    expect(within(dialog).getByText(/The app had no manifest/u)).toBeInTheDocument();
    const form = calls.find((c) => c.url.endsWith("apps:import"))?.init.body;
    expect(form).toBeInstanceOf(FormData);
    expect((form as FormData).get("name")).toBe("Hello");
    expect((form as FormData).getAll("files")).toHaveLength(1);
    // Guided fix: explanation and example, no checkbox.
    expect(within(dialog).getByText("How to fix")).toBeInTheDocument();
    expect(await axe(dialog)).toHaveNoViolations();
    await userEvent.click(within(dialog).getByRole("checkbox", { name: /Fix automatically/u }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Fix selected (1)" }));
    expect(await within(dialog).findByText("Checked again: 2 findings.")).toBeInTheDocument();
    const apply = calls.find((c) => c.url.endsWith(":apply-fixes"));
    expect(apply?.body).toEqual({ fix_ids: [FIX.id] });
  });

  it("explains a refused selection in words", async () => {
    renderWithProviders(<UploadDialog open target={{ kind: "draft", appId: "a", draftId: "d" }} onClose={() => undefined} />);
    const dialog = await screen.findByRole("dialog", { name: "Upload files" });
    expect(within(dialog).getByRole("radio", { name: /Replace/u })).toBeChecked();
    const input = dialog.querySelector<HTMLInputElement>('input[type="file"][accept]');
    if (input === null) throw new Error("file input missing");
    await userEvent.upload(input, file("big.zip", IMPORT_LIMITS.archiveBytes + 1, "application/zip"));
    expect(await within(dialog).findByText("The selection is too large for an import.")).toBeInTheDocument();
  });
});

// The apply-fixes answer never carries `app` (contract02.ts: only POST /apps:import does).
const AFTER_FIRST_FIX: ImportResult = {
  commit_sha: "def",
  entry: "index.html",
  report: RESULT.report,
  import_id: "imp-2",
  files_added: 1,
  files_replaced: 1,
  files_removed: 0,
  manifest_generated: false,
  fixes: [FIX, GUIDED],
};
const AFTER_SECOND_FIX: ImportResult = { ...AFTER_FIRST_FIX, import_id: "imp-3", fixes: [GUIDED] };

describe("upload dialog after fixes (UI-03)", () => {
  it("keeps the created app: fix twice, then open the editor", async () => {
    const user = userEvent.setup();
    const opened = vi.fn();
    const { calls } = renderWithProviders(
      <UploadDialog open target={{ kind: "app", fields: { name: "Hello", team: "ops" } }} onClose={() => undefined} onOpenBuilder={opened} />,
      {
        routes: {
          "POST /api/v1/apps:import": json(RESULT, 201),
          "GET /api/v1/apps/app-9/drafts/current": { id: "d-1", app_id: "app-9" },
          "POST /api/v1/apps/app-9/drafts/d-1/imports/imp-1:apply-fixes": AFTER_FIRST_FIX,
          "POST /api/v1/apps/app-9/drafts/d-1/imports/imp-2:apply-fixes": AFTER_SECOND_FIX,
        },
      },
    );
    const dialog = await screen.findByRole("dialog", { name: "Start from files" });
    const input = dialog.querySelector<HTMLInputElement>('input[type="file"][accept]');
    if (input === null) throw new Error("file input missing");
    await user.upload(input, file("index.html", 20, "text/html"));
    await user.click(within(dialog).getByRole("button", { name: "Upload and check" }));
    expect(await within(dialog).findByText("Imported: 3 new, 0 replaced, 0 removed.")).toBeInTheDocument();

    await user.click(within(dialog).getByRole("checkbox", { name: /Fix automatically/u }));
    await user.click(within(dialog).getByRole("button", { name: "Fix selected (1)" }));
    // The summary describes the fix commit, not a second import.
    expect(await within(dialog).findByText("Fixes applied: 1 files changed, 1 added, 0 removed.")).toBeInTheDocument();
    expect(within(dialog).queryByText(/^Imported:/u)).not.toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Open in the editor" })).toBeInTheDocument();

    // A second fix still knows the app and its draft.
    await user.click(within(dialog).getByRole("checkbox", { name: /Fix automatically/u }));
    await user.click(within(dialog).getByRole("button", { name: "Fix selected (1)" }));
    await waitFor(() => { expect(calls.some((c) => c.url.endsWith("imports/imp-2:apply-fixes"))).toBe(true); });
    expect(await within(dialog).findByText(/^Checked again: \d+ findings\.$/u)).toBeInTheDocument();
    expect(within(dialog).queryByText(/no import/u)).not.toBeInTheDocument();

    await user.click(within(dialog).getByRole("button", { name: "Open in the editor" }));
    expect(opened).toHaveBeenCalledWith("app-9");
    expect(calls.filter((c) => c.url.endsWith("apps:import"))).toHaveLength(1);
  });
});

describe("new app page with an upload (UI-04)", () => {
  const ME = { sub: "u-erika", tenant: "default", roles: [], groups: ["ops"], qualification: { level: "Q2", maintenance_level: "Q2", state: "valid" } };
  const EXISTING = { id: "app-1", slug: "site", name: "Site", description: "x", team: "ops", tier: "G", state: "draft", reach: "private", current_release_id: null, owner_sub: "u-erika", updated_at: "2026-11-01T00:00:00Z" };

  it("moves to the created app when the dialog closes instead of allowing a second import", async () => {
    const user = userEvent.setup();
    const { calls } = renderWithProviders(<NewAppPage />, {
      path: "/apps/new",
      pattern: "/apps/new",
      routes: {
        "GET /api/v1/me": ME,
        "GET /api/v1/apps": { items: [], next_page_token: null },
        "POST /api/v1/apps:import": json(RESULT, 201),
      },
    });
    await user.type(await screen.findByRole("textbox", { name: /App name/u }), "Hello");
    await user.type(screen.getByRole("textbox", { name: /Purpose/u }), "Greets people");
    await user.click(screen.getByRole("button", { name: "Start from files" }));
    const dialog = await screen.findByRole("dialog", { name: "Start from files" });
    const input = dialog.querySelector<HTMLInputElement>('input[type="file"][accept]');
    if (input === null) throw new Error("file input missing");
    await user.upload(input, file("index.html", 20, "text/html"));
    await user.click(within(dialog).getByRole("button", { name: "Upload and check" }));
    expect(await within(dialog).findByText(/The app “Hello” now exists as your private draft/u)).toBeInTheDocument();
    const [closeButton] = within(dialog).getAllByRole("button", { name: "Close" });
    if (closeButton === undefined) throw new Error("close button missing");
    await user.click(closeButton);
    // The form is gone: the router moved on to the app's editor.
    expect(await screen.findByText("other route")).toBeInTheDocument();
    expect(calls.filter((c) => c.url.endsWith("apps:import"))).toHaveLength(1);
  });

  it("warns when the person already has an app of the same name", async () => {
    const user = userEvent.setup();
    renderWithProviders(<NewAppPage />, {
      path: "/apps/new",
      pattern: "/apps/new",
      routes: { "GET /api/v1/me": ME, "GET /api/v1/apps": { items: [EXISTING], next_page_token: null } },
    });
    await user.type(await screen.findByRole("textbox", { name: /App name/u }), "site");
    expect(await screen.findByText(/You already have an app named “site”/u)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open “Site”" })).toHaveAttribute("href", "/build/app-1");
  });

  it("asks the server by name, so an app beyond the first page is found", async () => {
    const user = userEvent.setup();
    const asked: string[] = [];
    renderWithProviders(<NewAppPage />, {
      path: "/apps/new",
      pattern: "/apps/new",
      routes: {
        "GET /api/v1/me": ME,
        "GET /api/v1/apps": (request: { url: string }) => {
          const query = new URL(request.url, "https://console.test").searchParams;
          asked.push(query.get("q") ?? "");
          // The unfiltered first page holds older apps only.
          return json({ items: query.get("q") === "site" ? [EXISTING] : [], next_page_token: query.get("q") === null ? "next" : null });
        },
      },
    });
    await user.type(await screen.findByRole("textbox", { name: /App name/u }), "site");
    expect(await screen.findByText(/You already have an app named “site”/u)).toBeInTheDocument();
    expect(asked).toContain("site");
    expect(asked).not.toContain("");
  });
});
