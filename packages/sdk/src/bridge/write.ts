/**
 * Effects that wait for the person: the shell's confirmation and receipt (S-04
 * no. 3, PLT-72; ADR-0104).
 *
 * The gateway answers a writing `data.call` first with `confirmation_required`
 * and, beside the error, what the shell's dialog shows plus a sealed token.
 * After a successful confirmed write it adds a receipt beside the result,
 * with an undo token when the function declares a reversing one. Both are
 * shell state: the bridge never passes them to the app.
 *
 * After a model answer the gateway asks the same way for every other effect: a
 * change of an app table, a mail, a webhook, a start or a step in papaia Flow.
 * Its answer then names the `operation` and what is written or sent.
 */
import { isPlainObject, type RpcResponse } from "../protocol.js";

/** Class of a writing action (`ui/write-actions.yaml`). */
export type WriteClass = "reversible" | "final" | "affects_others";

/** What the shell's dialog shows (pattern 4; pattern 5 for `final`). */
export interface WriteConfirmRequest {
  /** Connection (Anbindung). */
  readonly connection: string;
  /** Display name of the function. */
  readonly function: string;
  /** The object the function changes, when the function names one. */
  readonly object: string | null;
  readonly writeClass: WriteClass;
  /** Who else the change reaches (groups, workflows, dashboards). */
  readonly affects: readonly string[];
  /** The platform's own effect behind the dialog (`egress.mail`, `store.delete/<table>`, ...); absent for connections. */
  readonly operation?: string;
  /** What is written or sent, as text; also the arguments of a connection's function. Long values end with "…". */
  readonly details?: readonly WriteDetail[];
  /** Entries of the content the list leaves out. */
  readonly detailsMore?: number;
  /** Conditions that `object` leaves out. */
  readonly objectMore?: number;
  /** Recipients that `connection` leaves out. */
  readonly connectionMore?: number;
  /** What the stored entry calls itself, read by the gateway; `object` is then its id or the target. */
  readonly objectTitle?: string;
  /** Why the platform asks without a model answer: the stored entry is no longer what this person typed. */
  readonly reason?: "changed";
}

/** One entry of what is written or sent. */
export interface WriteDetail {
  readonly name: string;
  readonly value: string;
  /** Characters of the value that are left out. */
  readonly more?: number;
  /** What the app's screens call this field. */
  readonly label?: string;
  /** What the app's screens call this value. */
  readonly text?: string;
  /** What the shell words itself: whom an entry goes to, the link to it, yes and no, dates, photos. */
  readonly kind?: WriteDetailKind;
}

const DETAIL_KINDS = ["assignee", "unassigned", "link", "yes", "no", "date", "datetime", "photo"] as const;
export type WriteDetailKind = (typeof DETAIL_KINDS)[number];

/** A confirmation request as the gateway sends it, with the shell's token. */
export interface WriteConfirmation extends WriteConfirmRequest {
  readonly token: string;
  readonly expiresIn: number;
}

/** The reversing call the receipt offers. */
export interface WriteUndo {
  readonly tool: string;
  readonly token: string;
  readonly expiresIn: number;
}

/** Receipt of a confirmed write: "Ausgeführt am <Zeit>. Kennung: <id>". */
export interface WriteReceipt {
  readonly executedAt: string;
  readonly id: string;
  readonly undo?: WriteUndo;
}

/** A gateway answer with the shell-only parts of a write. */
export type TransportResponse = RpcResponse & {
  readonly confirmation?: WriteConfirmation;
  readonly receipt?: WriteReceipt;
};

/** What the shell shows after a confirmed write. */
export interface WriteDone extends WriteConfirmRequest {
  readonly executedAt: string;
  readonly id: string;
  /** Reverses the write; offered for `undoSeconds`. Resolves `true` when it worked. */
  readonly undo?: () => Promise<boolean>;
  readonly undoSeconds?: number;
}

const TOKEN = /^[A-Za-z0-9_-]{40,1024}$/u;
const NAME = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/u;
const CLASSES: readonly string[] = ["reversible", "final", "affects_others"];

/** Whether a text is at most `max` characters long, counted in code points as the gateway cuts it: an emoji is one. */
function fits(value: string, max: number): boolean {
  return value.length <= max || (value.length <= 2 * max && Array.from(value).length <= max);
}

function text(value: unknown, max: number): string | undefined {
  return typeof value === "string" && value.length > 0 && fits(value, max) ? value : undefined;
}

function count(value: unknown, least: number): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= least;
}

function seconds(value: unknown): number | undefined {
  return typeof value === "number" && Number.isInteger(value) && value > 0 && value <= 3600 ? value : undefined;
}

const OPERATION = /^[a-z]+\.[a-z]+(?:\/[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127})?$/u;

/** What is written or sent; `null` when it is malformed, `{}` from an older gateway that does not say it for connections. */
function parseContent(raw: Record<string, unknown>): Pick<WriteConfirmRequest, "details" | "detailsMore"> | null {
  const { operation, details, details_more: more } = raw;
  if (operation === undefined && details === undefined) return {};
  if (!Array.isArray(details) || details.length > 20 || !count(more, 0)) return null;
  const list: WriteDetail[] = [];
  for (const item of details as unknown[]) {
    if (!isPlainObject(item)) return null;
    const { name, value, more: left, label, text: worded, kind } = item;
    if (typeof name !== "string" || typeof value !== "string" || !fits(name, 64) || !fits(value, 300)) return null;
    if (left !== undefined && !count(left, 1)) return null;
    if (![label, worded].every((x) => x === undefined || text(x, 120) !== undefined)) return null;
    // A kind this shell does not know yet: name and value still say everything.
    const known = DETAIL_KINDS.find((k) => k === kind);
    list.push({
      name,
      value,
      ...(left === undefined ? {} : { more: left }),
      ...(typeof label === "string" ? { label } : {}),
      ...(typeof worded === "string" ? { text: worded } : {}),
      ...(known === undefined ? {} : { kind: known }),
    });
  }
  return { details: list, detailsMore: more };
}

/** The parts of an effect of the platform itself; `null` when they are malformed. */
function parseEffect(raw: Record<string, unknown>): Pick<WriteConfirmRequest, "operation" | "objectMore" | "connectionMore" | "objectTitle" | "reason"> | null {
  const { operation, reason } = raw;
  if (operation === undefined) return {};
  if (typeof operation !== "string" || !OPERATION.test(operation)) return null;
  // An older gateway does not count these; then nothing is claimed about them.
  const counted: Partial<Record<"objectMore" | "connectionMore", number>> = {};
  for (const [key, value] of [["objectMore", raw["object_more"]], ["connectionMore", raw["connection_more"]]] as const) {
    if (value === undefined) continue;
    if (!count(value, 0)) return null;
    counted[key] = value;
  }
  const title = raw["object_title"] ?? undefined;
  if (title !== undefined && text(title, 120) === undefined) return null;
  return { operation, ...counted, ...(typeof title === "string" ? { objectTitle: title } : {}), ...(reason === "changed" ? { reason } : {}) };
}

/** Validates the `confirmation` member of a `confirmation_required` error. */
export function parseConfirmation(raw: unknown): WriteConfirmation | undefined {
  if (!isPlainObject(raw)) return undefined;
  const connection = text(raw["connection"], 128);
  const fn = text(raw["function"], 120);
  const object = raw["object"] === null ? null : text(raw["object"], 200);
  const writeClass = raw["class"];
  const affects = raw["affects"];
  const token = raw["token"];
  const expiresIn = seconds(raw["expires_in"]);
  const effect = parseEffect(raw);
  const content = parseContent(raw);
  if (
    effect === null ||
    content === null ||
    connection === undefined ||
    fn === undefined ||
    object === undefined ||
    typeof writeClass !== "string" ||
    !CLASSES.includes(writeClass) ||
    !Array.isArray(affects) ||
    affects.length > 20 ||
    !affects.every((a) => text(a, 120) !== undefined) ||
    typeof token !== "string" ||
    !TOKEN.test(token) ||
    expiresIn === undefined
  ) {
    return undefined;
  }
  return { connection, function: fn, object, writeClass: writeClass as WriteClass, affects: affects as string[], ...effect, ...content, token, expiresIn };
}

/** Validates the `receipt` member of a successful write. */
export function parseReceipt(raw: unknown): WriteReceipt | undefined {
  if (!isPlainObject(raw)) return undefined;
  const executedAt = text(raw["executed_at"], 64);
  const id = text(raw["id"], 128);
  if (executedAt === undefined || Number.isNaN(Date.parse(executedAt)) || id === undefined) return undefined;
  const undo = raw["undo"];
  if (undo === undefined) return { executedAt, id };
  if (!isPlainObject(undo)) return undefined;
  const tool = undo["tool"];
  const token = undo["token"];
  const expiresIn = seconds(undo["expires_in"]);
  if (typeof tool !== "string" || !NAME.test(tool) || typeof token !== "string" || !TOKEN.test(token) || expiresIn === undefined) {
    return undefined;
  }
  return { executedAt, id, undo: { tool, token, expiresIn } };
}

/** The dialog's content without the token (the token never leaves the bridge). */
export function shownPart(confirmation: WriteConfirmation): WriteConfirmRequest {
  const { connection, function: name, object, writeClass, affects, operation, details, detailsMore, objectMore, connectionMore, objectTitle, reason } = confirmation;
  return {
    connection,
    function: name,
    object,
    writeClass,
    affects,
    ...(operation === undefined ? {} : { operation }),
    ...(details === undefined ? {} : { details }),
    ...(detailsMore === undefined ? {} : { detailsMore }),
    ...(objectMore === undefined ? {} : { objectMore }),
    ...(connectionMore === undefined ? {} : { connectionMore }),
    ...(objectTitle === undefined ? {} : { objectTitle }),
    ...(reason === undefined ? {} : { reason }),
  };
}
