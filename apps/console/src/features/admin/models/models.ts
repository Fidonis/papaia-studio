/** Models of the administration (ADR-0106): from the form to the document and back, and what a key may look like. */
import { DATA_CLASSES, type DataClass, type LlmModel } from "../../../api/types";

export const COLLECTION = "llm-models";
/** Name of the image model that Studio's own key opens in the papaia platform (`papaia-app.yaml`). */
export const DOCUMENT_MODEL = "papaia-documents";
/** Namespaces of a key reference (`catalog_rules.SECRET_PREFIXES`). */
export const ENV_PREFIX = "env:PAPAIA_STUDIO_SECRET_";
export const FILE_PREFIX = "file:/run/secrets/papaia-studio/";

export const LOCATIONS = ["local", "eu", "third_country"] as const;
export type Location = (typeof LOCATIONS)[number];
export type KeyKind = "none" | "env" | "file";

/** One address of a model in the form. `rest` keeps what the form does not show. */
export interface BackendForm {
  readonly id: string;
  readonly baseUrl: string;
  readonly model: string;
  readonly keyKind: KeyKind;
  /** The name behind the namespace, never a key. */
  readonly keyName: string;
  readonly location: Location;
  readonly maxClass: DataClass;
  readonly images: boolean;
  readonly rest: Readonly<Record<string, unknown>>;
}

const ALIAS = /^[a-z0-9][a-z0-9._-]{0,63}$/u;
const KEY_NAMES: Readonly<Record<Exclude<KeyKind, "none">, RegExp>> = { env: /^[A-Z0-9_]{0,100}$/u, file: /^(?!\.)[A-Za-z0-9._-]{0,100}$/u };
/** The forms the control plane refuses as well (`schemas._KEY_LIKE`). */
const KEY_LIKE = /\b(?:bearer\s+\S{8,}|(?:sk-|gsk_|hf_|gh[a-z]_|glpat-|xox[a-z]-)[a-z0-9_-]{16,})|\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}/iu;

/** Whether `value` looks like an access key instead of a name. */
export function looksLikeKey(value: string): boolean {
  return KEY_LIKE.test(value);
}

/**
 * What somebody typed or pasted as the name of a key, without its namespace;
 * `null` when it is no name. A `null` never reaches the form's state, so a
 * pasted key is neither shown nor sent.
 */
export function keyName(kind: Exclude<KeyKind, "none">, raw: string): string | null {
  const value = raw.trim();
  const prefix = kind === "env" ? ENV_PREFIX : FILE_PREFIX;
  const bare = prefix.slice(prefix.indexOf(":") + 1);
  const name = value.startsWith(prefix) ? value.slice(prefix.length) : value.startsWith(bare) ? value.slice(bare.length) : value;
  if (!KEY_NAMES[kind].test(name) || looksLikeKey(name)) return null;
  const long = name.split(/[^A-Za-z0-9]+/u).some((word) => word.length >= 20 && /\d/u.test(word) && /[A-Za-z]/u.test(word));
  return long ? null : name;
}

function splitReference(ref: unknown): Pick<BackendForm, "keyKind" | "keyName"> {
  if (typeof ref === "string" && ref.startsWith(ENV_PREFIX)) return { keyKind: "env", keyName: ref.slice(ENV_PREFIX.length) };
  if (typeof ref === "string" && ref.startsWith(FILE_PREFIX)) return { keyKind: "file", keyName: ref.slice(FILE_PREFIX.length) };
  return { keyKind: "none", keyName: "" };
}

const text = (value: unknown): string => (typeof value === "string" ? value : "");

function toForm(stored: Readonly<Record<string, unknown>>): BackendForm {
  const { id, base_url: url, model, api_key_ref: ref, location, max_class: ceiling, images, ...rest } = stored;
  return {
    id: text(id),
    baseUrl: text(url),
    model: text(model),
    ...splitReference(ref),
    location: LOCATIONS.find((l) => l === location) ?? "third_country",
    // A class off the scale closes the address; the form starts at the lowest instead of a guess.
    maxClass: DATA_CLASSES.find((c) => c === ceiling) ?? "public",
    images: images === true,
    rest,
  };
}

export function backendForms(model: LlmModel): BackendForm[] {
  return model.backends.map(toForm);
}

/** Whether the installation is part of the papaia platform: its catalog then says something about every model. */
export function inPlatform(models: readonly LlmModel[]): boolean {
  return models.some((m) => m.platform_bound !== undefined && m.platform_bound !== "none");
}

/** A new entry; in the platform with the address and the key of a model that is there already. */
export function newModel(models: readonly LlmModel[]): { readonly alias: string; readonly backends: BackendForm[] } {
  const empty: BackendForm = { id: "main", baseUrl: "", model: "", keyKind: "env", keyName: "", location: "local", maxClass: "internal", images: false, rest: {} };
  const known = inPlatform(models) ? models.find((m) => m.platform_bound !== "none" && m.backends.length > 0) : undefined;
  const first = known?.backends[0];
  if (first === undefined) return { alias: "", backends: [empty] };
  const name = models.some((m) => m.alias === DOCUMENT_MODEL) ? "" : DOCUMENT_MODEL;
  return { alias: name, backends: [{ ...toForm(first), id: "main", model: name, images: name !== "" }] };
}

export type AliasProblem = "invalid" | "known";

export function aliasProblem(alias: string, known: readonly string[]): AliasProblem | undefined {
  if (!ALIAS.test(alias) || looksLikeKey(alias)) return "invalid";
  return known.includes(alias) ? "known" : undefined;
}

export interface BackendProblems {
  readonly baseUrl?: "invalid" | "parts";
  readonly model?: "missing" | "key";
  readonly keyName?: "missing";
  readonly maxClass?: "location";
}

/** What the server would refuse, named at the field. The server decides. */
export function backendProblems(form: BackendForm): BackendProblems {
  const url = form.baseUrl.trim();
  const special = DATA_CLASSES.indexOf(form.maxClass) >= DATA_CLASSES.indexOf("special");
  const authority = url.replace(/^https?:\/\//u, "").split("/", 1)[0] ?? "";
  return {
    ...(authority.includes("@") || /[?#]/u.test(url) ? { baseUrl: "parts" as const } : /^https?:\/\/[^\s/]+\S*$/u.test(url) ? {} : { baseUrl: "invalid" as const }),
    ...(form.model.trim() === "" ? { model: "missing" as const } : looksLikeKey(form.model) ? { model: "key" as const } : {}),
    ...(form.keyKind !== "none" && form.keyName === "" ? { keyName: "missing" as const } : {}),
    ...(form.location === "third_country" && special ? { maxClass: "location" as const } : {}),
  };
}

function toBackend(form: BackendForm): Record<string, unknown> {
  return {
    ...form.rest,
    id: form.id,
    base_url: form.baseUrl.trim(),
    model: form.model.trim(),
    ...(form.keyKind === "none" ? {} : { api_key_ref: `${form.keyKind === "env" ? ENV_PREFIX : FILE_PREFIX}${form.keyName}` }),
    location: form.location,
    max_class: form.maxClass,
    images: form.images,
  };
}

/** The document of `PUT /config/llm-models/{alias}`. */
export function modelSpec(backends: readonly BackendForm[], stored: LlmModel | undefined): Record<string, unknown> {
  // An entry that still waits is stored switched off; it was proposed to work.
  const enabled = stored === undefined || stored.state === "pending_creation" || stored.enabled;
  return { backends: backends.map(toBackend), required_groups: stored?.required_groups ?? [], enabled };
}
