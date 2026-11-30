/**
 * Preset editor (C6): form generated from the core's field metadata, floors
 * shown and enforced, form ↔ YAML round trip, live validation, diff preview
 * with weakening changes marked, and proposing for four eyes.
 */
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { builtinDocumentsOf, type PolicyDiff, type PresetFieldMeta, presetFieldsOf } from "../../src/api/contract02";
import { PLATFORM_ROLES } from "../../src/features/admin/permissions";
import { PresetDiffView, PresetEditor } from "../../src/features/admin/policies/PresetEditor";
import { aboveCeiling, numberFromInput, presetYaml, problemsByField, withField, withNested } from "../../src/features/admin/policies/presetDocument";
import { axe, json, type Recorded, renderApp, renderWithProviders, sessionWith } from "../utils";

const CLASSES = ["public", "internal", "partner_contact", "personal", "employee", "confidential", "special", "professional_secret"];

const FIELDS: PresetFieldMeta[] = [
  { name: "name", type: "string", allowed: [], floor_key: null, help_key: "preset.help.name" },
  { name: "k_min", type: "int", allowed: [], floor_key: "preset.floor.k_min", help_key: "preset.help.k_min", minimum: 5, maximum: 1000 },
  { name: "offline_max_class", type: "class", allowed: CLASSES, floor_key: "preset.floor.offline_max_class", help_key: "preset.help.offline_max_class", ceiling: "internal" },
  { name: "employee_data_views_only", type: "bool", allowed: [], floor_key: "preset.floor.employee_data_views_only", help_key: "preset.help.employee_data_views_only" },
  { name: "works_council", type: "object", allowed: ["hold_until_deadline", "live_during_period"], floor_key: "preset.floor.works_council.forbidden", help_key: "preset.help.works_council" },
  { name: "llm_routing", type: "map", allowed: ["local", "eu"], floor_key: "preset.floor.llm_routing", help_key: "preset.help.llm_routing" },
];

const DOC = {
  name: "midsize",
  k_min: 5,
  offline_max_class: "internal",
  employee_data_views_only: true,
  works_council: { enabled: true, objection_period_days: 14, feed_mode: "hold_until_deadline", forbidden: ["employee_ranking"] },
  llm_routing: { public: ["local", "eu"] },
};

const DIFF: PolicyDiff = {
  unified_diff: "--- active\n+++ proposed\n-review_sample_rate: 0.1\n+review_sample_rate: 0.0\n",
  changes: [
    { field: "review_sample_rate", old: 0.1, new: 0, weakens: true },
    { field: "k_min", old: 5, new: 9, weakens: false },
  ],
};

/** `presets:validate` fake: below the k floor is invalid; the parsed document is echoed. */
function validator(document: Record<string, unknown> | null = null) {
  return (req: Recorded): Response => {
    const text = (req.body as { yaml: string }).yaml;
    const k = /k_min: (\d+)/u.exec(text);
    const below = k !== null && Number(k[1]) < 5;
    return json({
      valid: !below,
      errors: below ? [{ field: "k_min", code: "preset.floor.k_min", message_key: "preset.floor.k_min" }] : [],
      document: document ?? { ...DOC, k_min: k === null ? 5 : Number(k[1]) },
    });
  };
}

function renderEditor(routes: Record<string, unknown> = {}) {
  const onClose = vi.fn();
  const rendered = renderWithProviders(<PresetEditor fields={FIELDS} initial={DOC} onClose={onClose} />, {
    routes: { "POST /api/v1/presets:validate": validator(), ...routes },
  });
  return { ...rendered, onClose };
}

describe("preset document helpers", () => {
  it("sets, removes and nests fields without touching the original", () => {
    const next = withNested(withField(DOC, "k_min", 9), "works_council", "objection_period_days", 21);
    expect(next["k_min"]).toBe(9);
    expect((next["works_council"] as Record<string, unknown>)["objection_period_days"]).toBe(21);
    expect("k_min" in withField(DOC, "k_min", undefined)).toBe(false);
    expect(DOC.k_min).toBe(5);
  });

  it("keeps a non-number visible for the server to refuse instead of dropping it", () => {
    expect(numberFromInput("12")).toBe(12);
    expect(numberFromInput(" ")).toBeUndefined();
    expect(numberFromInput("abc")).toBe("abc");
  });

  it("groups problems by top-level field and blocks classes above the floor", () => {
    const grouped = problemsByField({ valid: false, errors: [{ field: "works_council.forbidden", code: "x", message_key: "x" }, { field: "<root>", code: "y", message_key: "y" }] });
    expect([...grouped.keys()]).toEqual(["works_council", ""]);
    expect(aboveCeiling({ allowed: CLASSES, ceiling: "internal" }, "personal")).toBe(true);
    expect(aboveCeiling({ allowed: CLASSES, ceiling: "internal" }, "public")).toBe(false);
  });

  it("reads field metadata and shipped documents defensively", () => {
    expect(presetFieldsOf({ fields: [{ name: "k_min", type: "int", allowed: [], floor_key: "f", help_key: "h", minimum: 5 }, { name: 3 }] })).toHaveLength(1);
    expect(presetFieldsOf({})).toEqual([]);
    expect(Object.keys(builtinDocumentsOf({ builtin_documents: { small: { name: "small" }, bad: 3 } }))).toEqual(["small"]);
  });
});

describe("preset editor", () => {
  it("shows help, floors and bounds, and offers no class above a floor", async () => {
    const { container } = renderEditor();
    const k = await screen.findByRole("spinbutton", { name: "k_min" });
    expect(k).toHaveAttribute("min", "5");
    expect(k).toHaveAttribute("max", "1000");
    expect(k).toHaveAccessibleDescription(/Floor, cannot be lowered: Aggregated results always cover at least five people\..*Allowed: 5 to 1,000\./u);
    const offline = screen.getByRole("combobox", { name: "offline_max_class" });
    expect(within(offline).getByRole("option", { name: "Personal data (above the floor)" })).toBeDisabled();
    expect(within(offline).getByRole("option", { name: "Internal" })).not.toBeDisabled();
    expect(await screen.findByText("The preset passes every check, including the floors.")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("writes form edits into the YAML and follows YAML edits back into the form", async () => {
    renderEditor({ "POST /api/v1/presets:validate": validator() });
    const k = await screen.findByRole("spinbutton", { name: "k_min" });
    await userEvent.clear(k);
    await userEvent.type(k, "9");
    await userEvent.click(screen.getByRole("checkbox", { name: "works_council.enabled" }));
    await userEvent.click(screen.getByRole("tab", { name: "YAML" }));
    const yaml = screen.getByRole("textbox", { name: "Preset as YAML" });
    expect((yaml as HTMLTextAreaElement).value).toContain("k_min: 9");
    expect((yaml as HTMLTextAreaElement).value).toContain("enabled: false");
    fireEvent.change(yaml, { target: { value: presetYaml({ ...DOC, k_min: 12 }) } });
    await userEvent.click(screen.getByRole("tab", { name: "Form" }));
    await waitFor(() => {
      expect(screen.getByRole("spinbutton", { name: "k_min" })).toHaveValue(12);
    });
  });

  it("shows a floor violation at its field and keeps Propose disabled", async () => {
    const { calls } = renderEditor();
    const k = await screen.findByRole("spinbutton", { name: "k_min" });
    await userEvent.clear(k);
    await userEvent.type(k, "2");
    expect(await screen.findByText("The preset does not pass the checks")).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByRole("spinbutton", { name: "k_min" })).toHaveAttribute("aria-invalid", "true");
    });
    expect(screen.getByRole("listitem")).toHaveTextContent("k_min: Aggregated results always cover at least five people.");
    const propose = screen.getByRole("button", { name: "Propose" });
    expect(propose).toBeDisabled();
    expect(propose).toHaveAccessibleDescription("Fix the problems listed above before you propose.");
    expect(screen.getByRole("button", { name: "Preview changes" })).toBeDisabled();
    expect(calls.some((c) => c.url.endsWith("/policies"))).toBe(false);
  });

  it("previews the changes with weakening marked in words and proposes the YAML", async () => {
    const { calls, onClose } = renderEditor({
      "POST /api/v1/presets:diff": DIFF,
      "POST /api/v1/policies": json({ id: "p1", kind: "preset", version: 3, name: "midsize", content_hash: "h", status: "proposed", is_own: true }, 201),
    });
    const k = await screen.findByRole("spinbutton", { name: "k_min" });
    await userEvent.clear(k);
    await userEvent.type(k, "9");
    const preview = screen.getByRole("button", { name: "Preview changes" });
    await waitFor(() => {
      expect(preview).toBeEnabled();
    });
    await userEvent.click(preview);
    expect(await screen.findByRole("heading", { name: "Changes against the active preset" })).toBeInTheDocument();
    const row = screen.getByRole("row", { name: /review_sample_rate/u });
    expect(within(row).getByText("Weakens protection")).toBeInTheDocument();
    expect(within(screen.getByRole("row", { name: /k_min/u })).getByText("No weakening")).toBeInTheDocument();
    expect(screen.getByText(/1 change weakens protection/u)).toBeInTheDocument();
    expect((calls.find((c) => c.url.endsWith("presets:diff"))?.body as { yaml: string }).yaml).toContain("k_min: 9");
    await userEvent.click(screen.getByRole("button", { name: "Propose" }));
    await waitFor(() => {
      expect(onClose).toHaveBeenCalled();
    });
    const posted = calls.find((c) => c.method === "POST" && c.url.endsWith("/api/v1/policies"));
    expect((posted?.body as { content: string }).content).toContain("k_min: 9");
  });

  it("explains an empty diff", async () => {
    renderWithProviders(<PresetDiffView diff={{ unified_diff: "", changes: [] }} />);
    expect(await screen.findByText("No changes against the active preset.")).toBeInTheDocument();
  });

  it("opens from the policies page for administrators", async () => {
    renderApp("/admin/policies", {
      session: sessionWith([PLATFORM_ROLES.platformAdmin], 4),
      routes: {
        "GET /api/v1/presets": { builtin: ["small"], active_name: "midsize", active_version: 2, active: DOC, fields: FIELDS, builtin_documents: { small: { ...DOC, name: "small" } } },
        "GET /api/v1/policies": { items: [], next_page_token: null },
        "GET /api/v1/admin/settings": { version: 1, settings: {}, active_preset: "midsize", active_preset_version: 2 },
        "POST /api/v1/presets:validate": validator(),
      },
    });
    const base = await screen.findByRole("combobox", { name: "Start from" });
    await userEvent.selectOptions(base, "small");
    await userEvent.click(screen.getByRole("button", { name: "Open in the editor" }));
    expect(await screen.findByRole("heading", { name: "Preset editor" })).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "name" })).toHaveValue("small");
  });
});
