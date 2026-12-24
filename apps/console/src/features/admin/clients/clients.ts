/** Registered chat clients (ADR-0099): what the documents and the waiting changes say about each program. */
import type { ConfigChange, ConfigDocument } from "../../../api/types";

export const COLLECTION = "builder-clients";
/** The client that every chat client may use without a registration of its own. */
export const BUILTIN = "papaia-studio-builder";
/** Client ids of the platform itself; the server refuses them too (`builder_client_reserved`). */
export const RESERVED: readonly string[] = ["papaia-studio-cli", "papaia-studio-builder-mcp", "papaia-work"];
export const CEILINGS = ["public", "internal"] as const;
export type Ceiling = (typeof CEILINGS)[number];

const ID = /^[a-z0-9][a-z0-9._-]{0,127}$/u;

export interface ClientSpec {
  readonly name: string;
  readonly class_ceiling: Ceiling;
  readonly enabled: boolean;
}

export interface ChatClient {
  readonly id: string;
  readonly builtin: boolean;
  /** What is in force; `undefined` for a new registration that still waits for a second person. */
  readonly spec: ClientSpec | undefined;
  readonly waiting: boolean;
}

/** The built-in client first, then registrations and new ones that wait, by id. */
export function chatClients(documents: readonly ConfigDocument[], changes: readonly ConfigChange[], builtinName: string): ChatClient[] {
  const waiting = new Set(changes.filter((c) => c.collection === COLLECTION && c.status === "pending").map((c) => c.name));
  const specs = new Map<string, ClientSpec>([[BUILTIN, { name: builtinName, class_ceiling: "internal", enabled: true }]]);
  for (const { name: id, spec } of documents) {
    const name = spec["name"];
    specs.set(id, { name: typeof name === "string" ? name : id, class_ceiling: spec["class_ceiling"] === "public" ? "public" : "internal", enabled: spec["enabled"] !== false });
  }
  const others = [...new Set([...specs.keys(), ...waiting])].filter((id) => id !== BUILTIN).sort();
  return [BUILTIN, ...others].map((id) => ({ id, builtin: id === BUILTIN, spec: specs.get(id), waiting: waiting.has(id) }));
}

/** Why an id cannot be registered, or `undefined`. */
export function idProblem(id: string, known: readonly string[]): "invalid" | "reserved" | "known" | undefined {
  if (!ID.test(id)) return "invalid";
  if (RESERVED.includes(id)) return "reserved";
  return known.includes(id) ? "known" : undefined;
}
