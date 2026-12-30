/**
 * Builder: manifest editing, templates, file tree, checks panel, the
 * assistant's proposals and the start page with the template gallery.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeAll, describe, expect, it } from "vitest";

import type { CheckFinding } from "../../src/api/types";
import { sortFindings } from "../../src/features/builder/ChecksPanel";
import { MAX_TURNS, openFileHint } from "../../src/features/builder/ChatPanel";
import { buildTree, isValidNewPath } from "../../src/features/builder/FileTree";
import { readMetadata, setMetadata, yamlScalar } from "../../src/features/builder/manifestEdit";
import { adaptTemplate, isTemplateId, loadTemplate, TEMPLATE_IDS, TemplateManifestError, utf8Base64 } from "../../src/features/builder/templates";
import { APP, DRAFT, page } from "../fixtures";
import { axe, renderApp } from "../utils";

// jsdom has no layout; CodeMirror measures ranges when scrolling to a line.
beforeAll(() => {
  const empty: DOMRectList = Object.assign([], { item: () => null });
  Range.prototype.getClientRects = () => empty;
  Range.prototype.getBoundingClientRect = () => new DOMRect();
});

const MANIFEST = "apiVersion: papaia-studio/v1\nkind: App\nmetadata:\n  slug: demo\n  name: Demo # keep\nspec:\n  visibility:\n    reach: private\n";

describe("manifestEdit", () => {
  it("quotes strings so input cannot inject YAML", () => {
    expect(yamlScalar('a: b\n# c')).toBe('"a: b\\n# c"');
    expect(yamlScalar(30)).toBe("30");
    expect(() => yamlScalar(Number.NaN)).toThrow(RangeError);
  });

  it("replaces and adds metadata fields and keeps everything else", () => {
    const out = setMetadata(MANIFEST, { name: "New name", purpose: "Approve purchases", retention_days: 365 });
    expect(out).toBeDefined();
    expect(out).toContain('  name: "New name"');
    expect(out).toContain('  purpose: "Approve purchases"');
    expect(out).toContain("  retention_days: 365");
    expect(out).toContain("spec:\n  visibility:\n    reach: private");
    expect(readMetadata(out ?? "", "purpose")).toBe("Approve purchases");
  });

  it("refuses manifests it cannot edit safely", () => {
    expect(setMetadata("metadata: { slug: x }\n", { name: "y" })).toBeUndefined();
    expect(setMetadata("kind: App\n", { name: "y" })).toBeUndefined();
  });
});

describe("templates", () => {
  it("knows its ids", () => {
    expect(isTemplateId("checklist")).toBe(true);
    expect(isTemplateId("../etc")).toBe(false);
    expect(isTemplateId(null)).toBe(false);
  });

  it("encodes UTF-8 to base64", () => {
    expect(atob(utf8Base64("ä"))).toBe("Ã¤");
  });

  it.each(TEMPLATE_IDS)("bundles %s with a manifest that adapts to the new app", async (id) => {
    const files = await loadTemplate(id);
    expect(files.has("papaia-studio.yaml")).toBe(true);
    const out = adaptTemplate(files, { slug: "my-app", name: "My app", team: "Purchasing", description: "Mine" });
    const manifest = new TextDecoder().decode(Uint8Array.from(atob(out.find((f) => f.path === "papaia-studio.yaml")?.content_base64 ?? ""), (c) => c.charCodeAt(0)));
    expect(manifest).toContain('slug: "my-app"');
    expect(manifest).toContain('team: "Purchasing"');
    expect(manifest).toContain('name: "My app"');
    expect(manifest).toContain('purpose: "Mine"');
    expect(manifest).toContain('description: "Mine"');
  });

  it("never creates an app under the template's identity when the manifest is missing", () => {
    expect(() => adaptTemplate(new Map([["index.html", "<p>x</p>"]]), { slug: "a", name: "a", team: "t", description: "" })).toThrow(TemplateManifestError);
  });
});

describe("file tree helpers", () => {
  it("builds folders from flat paths", () => {
    const tree = buildTree([
      { path: "lib/b.js", size: 1, sha256: "" },
      { path: "index.html", size: 1, sha256: "" },
      { path: "lib/a.js", size: 1, sha256: "" },
    ]);
    expect(tree.files.map((f) => f.path)).toEqual(["index.html"]);
    expect(tree.folders[0]?.name).toBe("lib");
    expect(tree.folders[0]?.files.map((f) => f.path)).toEqual(["lib/a.js", "lib/b.js"]);
  });

  it("accepts only safe new paths", () => {
    expect(isValidNewPath("lib/helpers.js", ["index.html"])).toBe(true);
    expect(isValidNewPath("index.html", ["index.html"])).toBe(false);
    expect(isValidNewPath("../x.js", [])).toBe(false);
    expect(isValidNewPath("lib//x.js", [])).toBe(false);
    expect(isValidNewPath(".env", [])).toBe(false);
    expect(isValidNewPath("/abs.js", [])).toBe(false);
    expect(isValidNewPath("a b.js", [])).toBe(false);
  });
});

describe("checks and chat helpers", () => {
  it("orders findings by severity, file and line", () => {
    const f = (severity: CheckFinding["severity"], file: string | null, line: number | null): CheckFinding => ({ severity, code: "c", file, line, message_key: "k", detail: null });
    expect(sortFindings([f("info", "a", 1), f("block", "b", 2), f("warn", "a", 9), f("block", "a", 3)]).map((x) => `${x.severity}:${x.file ?? ""}`)).toEqual([
      "block:a",
      "block:b",
      "warn:a",
      "info:a",
    ]);
  });

  it("sends only a sanitised path hint", () => {
    expect(openFileHint("a\nb.js")).toEqual({ role: "system", content: "Open file: a b.js\n" });
    expect(MAX_TURNS).toBeGreaterThan(0);
  });
});

const PROPOSAL = {
  app_id: "app-1",
  draft_id: "d-1",
  parent: "c2",
  changes: [{ path: "index.html", op: "put", content: "<h1>New</h1>" }],
  findings: [],
  denied_scopes: [],
  dropped: [],
  applicable: true,
  token: "sealed-token",
};

const BUILDER_ROUTES = {
  "GET /api/v1/apps/app-1/drafts/current": DRAFT,
  "GET /api/v1/apps/app-1/drafts/d-1/files": { path: "index.html", content: "<h1>Hello</h1>", head_commit_id: "c2" },
  "GET /api/v1/apps/app-1/drafts/d-1/publish-preview": {
    capability_diff: [],
    tier: "G",
    approvers: [],
    sla_working_days: 0,
    data_sheet: { purpose: null, retention_days: null, data_classes: [], personal_data: false, reach: "private", audience_size: 1, llm_with_data: false, export_formats: [], egress_targets: [], sources: [] },
    check_report: { blocked: false, counts: { info: 0, warn: 1, block: 0 }, findings: [{ severity: "warn", code: "js.window_open", file: "index.html", line: 3, message_key: "check.js.window_open", detail: null }] },
    purpose_required: false,
    retention_required: false,
    forbidden_purpose: false,
    commit_id: "c2",
    review_required: false,
    outcome: "auto_promote",
    works_council: "not_required",
    owners: { required: true, accountable_missing: false, deputy_missing: false, deputy: "Erika Muster", emergency_contact_missing: false, may_choose_deputy: true },
    team_change: null,
    authorization: { allowed: true, reason_code: "granted", message_key: "policy.granted", required_level: null },
    triggers: [],
  },
};

describe("builder workspace", () => {
  it("makes the code editor's scroll content focusable without a second tab stop (B7)", async () => {
    const { container } = renderApp("/build/app-1", { routes: BUILDER_ROUTES });
    await waitFor(() => {
      expect(container.querySelector(".cm-content")).not.toBeNull();
    }, { timeout: 5000 });
    const content = container.querySelector(".cm-content");
    expect(content).toHaveAttribute("tabindex", "0");
    expect(content).toHaveAttribute("aria-label", "Code of index.html");
    // CodeMirror keeps its scroller out of the tab order itself.
    expect(container.querySelector(".cm-scroller")?.getAttribute("tabindex") ?? "-1").toBe("-1");
  });

  it("opens the submit dialog again after the fresh sign-in, at the step it left (GF-9)", async () => {
    window.localStorage.setItem("papaia-studio.submit.resume", JSON.stringify({ draftId: "d-1", step: "send", promote: true, at: Date.now() }));
    renderApp("/build/app-1", { routes: BUILDER_ROUTES });
    const dialog = await screen.findByRole("dialog", { name: /Submit/u }, { timeout: 5000 });
    expect(await within(dialog).findByRole("button", { name: "Submit" })).toBeInTheDocument();
    expect(window.localStorage.getItem("papaia-studio.submit.resume")).toBeNull();
  });

  it("applies a sealed proposal only by its token", async () => {
    const { calls } = renderApp("/build/app-1", {
      routes: {
        ...BUILDER_ROUTES,
        "POST /gw/v1/builder/chat": { message: { role: "assistant", content: "Here is a heading." }, model: "local", proposal: PROPOSAL },
        "POST /gw/v1/builder/proposals:apply": { sha: "c3" },
      },
    });
    await userEvent.type(await screen.findByRole("textbox", { name: "Your question" }), "Add a heading");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    const proposal = await screen.findByRole("group", { name: "Change proposal" });
    expect(within(proposal).getByText("1 file changed")).toBeInTheDocument();
    await userEvent.click(within(proposal).getByRole("button", { name: "Apply" }));
    await waitFor(() => {
      expect(calls.find((c) => c.url.endsWith("proposals:apply"))?.body).toEqual({ proposal: "sealed-token" });
    });
  });

  it("shows a rejected proposal without an apply button", async () => {
    renderApp("/build/app-1", {
      routes: {
        ...BUILDER_ROUTES,
        "POST /gw/v1/builder/chat": {
          message: { role: "assistant", content: "Done." },
          model: "local",
          proposal: { ...PROPOSAL, applicable: false, token: undefined, denied_scopes: [{ scope: "tool:hr/salaries:read", reason: "user_forbidden" }] },
        },
      },
    });
    await userEvent.type(await screen.findByRole("textbox", { name: "Your question" }), "Show salaries");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("Proposal rejected")).toBeInTheDocument();
    expect(screen.getByText("tool:hr/salaries:read")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Apply" })).toBeNull();
  });

  it("lists check findings inline and jumps to their location", async () => {
    renderApp("/build/app-1", { routes: BUILDER_ROUTES });
    await userEvent.click(await screen.findByRole("tab", { name: /Checks/u }));
    const jump = await screen.findByRole("button", { name: "Go to index.html:3" });
    await userEvent.click(jump);
    expect(screen.getByRole("button", { name: /index\.html/u, current: true })).toBeInTheDocument();
  });

  it("refuses an invalid new file path", async () => {
    const { calls } = renderApp("/build/app-1", { routes: BUILDER_ROUTES });
    await userEvent.click(await screen.findByRole("button", { name: "New file" }));
    const dialog = await screen.findByRole("dialog", { name: "Create a new file" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Path/u }), "../evil.js");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    expect(await within(dialog).findByText("This path is not valid or already exists.")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "PUT")).toBe(false);
  });

  it("creates a new file with a note for the history", async () => {
    const { calls } = renderApp("/build/app-1", { routes: { ...BUILDER_ROUTES, "PUT /api/v1/apps/app-1/drafts/d-1/files": { commit_id: "c3" } } });
    await userEvent.click(await screen.findByRole("button", { name: "New file" }));
    const dialog = await screen.findByRole("dialog", { name: "Create a new file" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Path/u }), "lib/util.js");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    await waitFor(() => {
      expect((calls.find((c) => c.method === "PUT")?.body as { note: string } | undefined)?.note).toBe("Created lib/util.js");
    });
  });
});

describe("builder start page", () => {
  it("for developers shows recent apps, the CLI and the template gallery", async () => {
    const { container } = renderApp("/build/developers", { routes: { "GET /api/v1/apps": page([APP]) } });
    expect(await screen.findByRole("heading", { level: 1, name: "For developers" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Start with code" })).toHaveAttribute("href", "/apps/new");
    expect(screen.getByRole("link", { name: "Manage command line sign-ins" })).toHaveAttribute("href", "/device");
    expect(await screen.findByRole("link", { name: /Purchase requests/u })).toHaveAttribute("href", "/build/app-1");
    expect(screen.getByRole("link", { name: "Use template Checklist" })).toHaveAttribute("href", "/apps/new?template=checklist");
    expect(await axe(container)).toHaveNoViolations();
  });

  it("sends the old drafts address to the drafts filter of My apps, which lists drafts only", async () => {
    const routes = { "GET /api/v1/apps": page([APP, { ...APP, id: "app-2", name: "Draft app", state: "draft", current_release_id: null }]) };
    renderApp("/drafts", { routes });
    expect(await screen.findByRole("link", { name: "Draft app" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Purchase requests" })).toBeNull();
    const filter = screen.getByRole("group", { name: "Show" });
    expect(within(filter).getByRole("button", { name: "Drafts and in review" })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(within(filter).getByRole("button", { name: "All apps" }));
    expect(await screen.findByRole("link", { name: "Purchase requests" })).toBeInTheDocument();
  });
});
