/**
 * Creating a block app from the start page: from a description (assistant,
 * or the best-matching starter when no assistant answers) or from a choice
 * card. Name, slug and team are inferred; nothing else is asked up front.
 *
 * The assistant (`POST /gw/v1/builder/screens`) may be missing on a
 * platform; the start page asks `GET /gw/v1/builder/status` first and then
 * offers a guided form ("what is recorded?") instead. Any failure, a timeout
 * or an answer that is not a valid screens file falls back to a neutral
 * starting point built from the description, and the workspace says so
 * plainly. Starting points never carry example content; only the templates
 * do.
 *
 * No way in creates a display over a table of the app itself, which nobody
 * could fill (ADR-0098): `fillable` turns every such result into an ordinary
 * app with an entry page, and the notice says how to show it on a screen.
 */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type NeutralField, neutralScreens, starterScreens, validateScreens } from "@papaia-studio/blocks";
import { type UseMutationResult } from "@tanstack/react-query";
import { useNavigate } from "react-router";

import { useApi, useSession } from "../../../api/context";
import { ApiError } from "../../../api/http";
import { invalidate } from "../../../api/queries";
import type { BuilderScreensResult } from "../../../api/gateway";
import type { ManifestOptions } from "../../../api/types";
import { useI18n } from "../../../i18n";
import { builderPath } from "../../myapps/MyAppsPage";
import { blockAppFiles, loadBlockTemplate } from "./bundle";
import { chooseStarter, fieldsFrom, nameFrom, type StarterKind, type TemplateKind, randomSlug, uniqueSlug } from "./infer";
import { withMoneyFormats } from "./formats";
import type { ProcessStart } from "../processes/api";
import { fillable, fromRuntime, imageModel, type Screens } from "./model";
import { screensFromSource, type StartData } from "./startFromSource";

/** How long the start page waits for the assistant before using a starter. */
export const ASSISTANT_TIMEOUT_MS = 45_000;

/** What the workspace tells the person after creation (router state). */
export interface StartNotice {
  /** `guided`: built from the fields the author named, because no assistant is set up. */
  readonly source: "assistant" | "fallback" | "starter" | "template" | "guided";
  /** Starter or template used (fallback, starter, template). */
  readonly kind?: TemplateKind | "request";
  /** Whether keywords matched (fallback). */
  readonly matched?: boolean;
  /** Assistant summary and governance consequence. */
  readonly summary?: string;
  readonly governance?: string;
  /** Why the assistant was not used (fallback). */
  readonly reason?: "unavailable" | "invalid";
  /** A display was asked for over the app's own table: it became an app with an entry page (ADR-0098). */
  readonly entryPage?: boolean;
  /** Nobody describes the fields of the chosen source: the first page holds the count and the list. */
  readonly unknownFields?: boolean;
}

export function isStartNotice(value: unknown): value is StartNotice {
  return typeof value === "object" && value !== null && ["assistant", "fallback", "starter", "template", "guided"].includes(String((value as { source?: unknown }).source));
}

export interface CreateInput {
  readonly description: string;
  /** A choice card; without one the description decides. */
  readonly kind?: StarterKind;
  /** Where the figures of a dashboard or display come from, as chosen on the start page. */
  readonly source?: StartData;
  /**
   * A ready-made example app from the template gallery (the starter of that
   * kind with its example content and name); wins over `kind`.
   */
  readonly template?: TemplateKind;
  /** For the delivery-note template: also check for hazardous waste. */
  readonly waste?: boolean;
  /** For the delivery-note template: every checked note goes on to a process (ADR-0104). */
  readonly handOver?: boolean;
  /** For the delivery-note template: a booking proposal as an import file (ADR-0114). */
  readonly booking?: boolean;
  /** "Request with approval": the app starts this process and shows the person's requests. */
  readonly process?: ProcessStart;
  /** Default name when the description is empty (the card's title). */
  readonly defaultName: string;
  /** Screens an assistant already prepared in a chat (ADR-0072); used instead of asking again. */
  readonly prepared?: {
    readonly screens: unknown;
    readonly summary: string;
    readonly governance?: BuilderScreensResult["governance"] | undefined;
    readonly notes?: readonly string[] | undefined;
  };
  /**
   * The name the author chose on the start page or in the chat; wins over the
   * inferred one.
   */
  readonly name?: string;
  /**
   * What the app records, from the guided form: the app is built from these
   * fields without asking the assistant (it is not set up).
   */
  readonly fields?: readonly NeutralField[];
}

/** One line on what sharing the app would need, from the gateway's governance answer. */
export function governanceText(value: BuilderScreensResult["governance"]): string | undefined {
  if (value === undefined || value === null) return undefined;
  const reasons = value.reasons.filter((r) => r.trim() !== "");
  const head = value.approver === undefined || value.approver === "" ? value.tier : `${value.tier} · ${value.approver}`;
  return reasons.length === 0 ? head : `${head}: ${reasons.join("; ")}`;
}

/** The summary plus the gateway's notes (left-out sources and the like). */
export function summaryText(answer: Pick<BuilderScreensResult, "summary" | "notes">): string {
  return [answer.summary, ...(answer.notes ?? [])].filter((s) => s.trim() !== "").join(" ");
}

/**
 * The author's team for a new app: their department when it is one of their
 * teams (that is where colleagues and reviewers are), else the first team the
 * manifest options offer, else the first group, else the department. The
 * alphabetical first entry can be a technical group such as a qualification
 * group, in which no reviewer sits.
 */
export function defaultTeam(options: ManifestOptions | undefined, groups: readonly string[] | undefined, department: string | null): string {
  const teams = options?.teams.map((team) => team.name) ?? [];
  if (department !== null && department !== "" && (teams.includes(department) || (teams.length === 0 && (groups ?? []).includes(department)))) return department;
  return teams[0] ?? groups?.[0] ?? department ?? "";
}

/** The example name of a template (its first screen's title) in the given language. */
export function templateName(kind: TemplateKind, locale: "de" | "en"): string {
  return starterScreens(kind, { locale }).screens[0]?.title ?? kind;
}

/** The start point "Request with approval": the form of a process and the person's own requests. */
export function requestScreens(process: ProcessStart, name: string): Screens {
  return {
    version: 1,
    screens: [
      {
        id: "main",
        title: name,
        blocks: [
          { id: "workflow", type: "workflow", ...process },
          { id: "requests", type: "requests", target: process.target },
        ],
      },
    ],
  };
}

export function useCreateBlockApp(options: ManifestOptions | undefined, groups: readonly string[] | undefined): UseMutationResult<string, Error, CreateInput> {
  const api = useApi();
  const client = useQueryClient();
  const navigate = useNavigate();
  const session = useSession();
  const { t, locale } = useI18n();
  // Document blocks need a model that reads images; the block says so when there is none.
  const alias = imageModel(options);
  const model = alias === undefined ? {} : { model: alias };
  const team = defaultTeam(options, groups, session.user.department);

  const startScreens = async (input: CreateInput, name: string): Promise<{ screens: Screens; notice: StartNotice }> => {
    if (input.template !== undefined) {
      return { screens: fromRuntime(starterScreens(input.template, { title: name, locale, ...model, waste: input.waste === true, handOver: input.handOver === true, booking: input.booking === true })), notice: { source: "template", kind: input.template } };
    }
    if (input.process !== undefined) return { screens: requestScreens(input.process, name), notice: { source: "starter", kind: "request" } };
    const neutral = (of: StarterKind, fields = input.fields): Screens =>
      fromRuntime(neutralScreens(of, { title: name, locale, ...model, ...(input.description === "" ? {} : { intro: input.description }), ...(fields === undefined ? {} : { fields }) }));
    const { kind, source } = input;
    if ((kind === "dashboard" || kind === "display") && source !== undefined && source.kind !== "table") {
      const texts = { count: t("simple.start.page.count"), sum: t("simple.start.page.sum", { field: "{field}" }), by: t("simple.start.page.by", { field: "{field}" }), trend: t("simple.start.page.trend"), list: t("simple.start.page.list") };
      const { screens, known } = screensFromSource(kind, source, { title: name, intro: input.description, texts, catalog: options });
      return { screens, notice: { source: "starter", kind, ...(known ? {} : { unknownFields: true }) } };
    }
    if (kind !== undefined) {
      const fields = source?.kind === "table" ? fieldsFrom(source.fields) : undefined;
      return { screens: neutral(kind, fields), notice: { source: "starter", kind } };
    }
    if (input.fields !== undefined) {
      const best = chooseStarter(input.description).kind;
      return { screens: neutral(best), notice: { source: "guided", kind: best } };
    }
    if (input.prepared !== undefined) {
      const checked = validateScreens(input.prepared.screens);
      if (checked.ok) {
        const governance = governanceText(input.prepared.governance);
        return { screens: fromRuntime(checked.value), notice: { source: "assistant", summary: summaryText({ summary: input.prepared.summary, notes: input.prepared.notes ?? [] }), ...(governance === undefined ? {} : { governance }) } };
      }
    }
    const fallback = (reason: "unavailable" | "invalid"): { screens: Screens; notice: StartNotice } => {
      const { kind: best, matched } = chooseStarter(input.description);
      return { screens: neutral(best), notice: { source: "fallback", kind: best, matched, reason } };
    };
    try {
      const answer = await api.builderScreens({ description: input.description }, AbortSignal.timeout(ASSISTANT_TIMEOUT_MS));
      const checked = validateScreens(answer.screens);
      if (!checked.ok) return fallback("invalid");
      const governance = governanceText(answer.governance);
      return { screens: fromRuntime(checked.value), notice: { source: "assistant", summary: summaryText(answer), ...(governance === undefined ? {} : { governance }) } };
    } catch {
      return fallback("unavailable");
    }
  };

  const screensFor = async (input: CreateInput, name: string): Promise<{ screens: Screens; notice: StartNotice }> => {
    const started = await startScreens(input, name);
    const { notice } = started;
    // Amounts are written as money from the start (N5); ready-made examples keep their own formats.
    const screens = input.template === undefined ? withMoneyFormats(started.screens) : started.screens;
    const filled = fillable(screens, { page: t("simple.defaults.form"), form: t("simple.defaults.form") });
    return filled.changed ? { screens: filled.screens, notice: { ...notice, entryPage: true } } : { screens, notice };
  };

  return useMutation({
    mutationFn: async (input: CreateInput) => {
      const description = input.description.trim();
      const chosen = input.name?.trim().slice(0, 120) ?? "";
      const name = chosen !== "" ? chosen : (input.template === undefined ? nameFrom(description) : "") || input.defaultName;
      const [{ screens, notice }, template, mine] = await Promise.all([
        screensFor({ ...input, description }, name),
        loadBlockTemplate(),
        api.myApps(undefined, name).catch(() => undefined),
      ]);
      const taken = new Set((mine?.items ?? []).map((a) => a.slug));
      // Slugs are unique per tenant, and other people's apps are not listed here: after a conflict the
      // slug gets a short random suffix, so a common name such as "Mein Dashboard" never stops the start.
      for (let attempt = 0; ; attempt += 1) {
        const slug = attempt === 0 ? uniqueSlug(name, taken) : randomSlug(name);
        const meta = { slug, name, team, description };
        try {
          const created = await api.createApp({ ...meta, via: "ui", files: blockAppFiles(template, screens, meta, locale) });
          await invalidate(client, "createApp");
          await navigate(builderPath(created.id), { state: { notice } });
          return created.id;
        } catch (error) {
          if (!(error instanceof ApiError && error.status === 409) || attempt >= 5) throw error;
        }
      }
    },
  });
}
