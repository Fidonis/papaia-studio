/**
 * Writes into connections: the shell's confirmation and receipt (S-04 no. 3, PLT-72).
 *
 * The gateway answers a writing `data.call` first with `confirmation_required`
 * and, beside the error, what the shell's dialog shows plus a sealed token.
 * After a successful confirmed write it adds a receipt beside the result,
 * with an undo token when the function declares a reversing one. Both are
 * shell state: the bridge never passes them to the app.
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
}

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

function text(value: unknown, max: number): string | undefined {
  return typeof value === "string" && value.length > 0 && value.length <= max ? value : undefined;
}

function seconds(value: unknown): number | undefined {
  return typeof value === "number" && Number.isInteger(value) && value > 0 && value <= 3600 ? value : undefined;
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
  if (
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
  return { connection, function: fn, object, writeClass: writeClass as WriteClass, affects: affects as string[], token, expiresIn };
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
  return {
    connection: confirmation.connection,
    function: confirmation.function,
    object: confirmation.object,
    writeClass: confirmation.writeClass,
    affects: confirmation.affects,
  };
}
