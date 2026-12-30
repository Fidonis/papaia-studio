/**
 * Shell-side validation of request parameters.
 *
 * The gateway is the policy enforcement point and validates everything again. The
 * bridge validates as well because (a) it is the first component that sees
 * untrusted app input, so malformed or hostile payloads are stopped before they
 * cost a network round trip and an access-log entry, and (b) shell methods
 * (`ui.*`) never reach the gateway at all.
 *
 * Known fields are checked strictly. Unknown fields are forwarded untouched so that
 * a newer SDK minor version keeps working against this shell; the gateway rejects
 * fields it does not know (see PROTOCOL.md, "Compatibility").
 */
import { isPlainObject, type Method } from "../protocol.js";
import { FILE_KINDS } from "../types.js";
import { IDENTIFIER, isWhere } from "../where.js";

/** Limits that do not depend on configuration. */
export const LIMITS = {
  /** Characters of a search for people. */
  search: 100,
  /** Rows of one `flow.entries` or `store.assignments` call. */
  entries: 50,
  messages: 256,
  stop: 8,
  orderBy: 8,
  queryLimit: 1000,
  aggregateQueries: 8,
  aggregateGroupBy: 2,
  timeZone: 64,
  insertRows: 1000,
  pageToken: 1024,
  filename: 200,
  metaText: 1000,
  metaFields: 50,
  notify: 500,
  title: 200,
  path: 2048,
  url: 2048,
  linkReason: 200,
  jsonDepth: 32,
  formSections: 100,
  formFields: 200,
  formLabel: 200,
  formValue: 5000,
  formAttachments: 50,
  mediaEdgeMin: 640,
  mediaEdgeMax: 4096,
  documentPages: 8,
  documentFields: 56,
  documentOptions: 50,
  documentText: 12_000,
  listenSeconds: 60,
  speak: 500,
} as const;

/** Attachment ids are UUIDs in lower-case canonical form (gateway `app_attachments.id`). */
const ATTACHMENT_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/u;

/** True for an attachment id. */
export function isAttachmentId(value: unknown): value is string {
  return typeof value === "string" && ATTACHMENT_ID.test(value);
}

// eslint-disable-next-line no-control-regex -- matching control characters is the point.
const CONTROL_CHARS = /[\u0000-\u001f\u007f-\u009f\u2028\u2029]/u;

/** Characters allowed in an inner path: RFC 3986 path, query and fragment characters. */
const PATH_CHARS = /^[A-Za-z0-9\-._~!$&'()*+,;=:@%/?#]*$/;

type Params = Readonly<Record<string, unknown>>;

function isSpeechLanguage(value: unknown): boolean {
  return value === "de" || value === "en";
}

function isId(value: unknown): value is string {
  return typeof value === "string" && IDENTIFIER.test(value);
}

function isText(value: unknown, max: number, min = 0): value is string {
  return typeof value === "string" && value.length >= min && value.length <= max && !CONTROL_CHARS.test(value);
}

function optional(value: unknown, check: (v: unknown) => boolean): boolean {
  return value === undefined || check(value);
}

function isStringArray(value: unknown, max: number, item: (v: unknown) => boolean): boolean {
  return Array.isArray(value) && value.length <= max && value.every(item);
}

function isIntInRange(value: unknown, min: number, max: number): boolean {
  return typeof value === "number" && Number.isInteger(value) && value >= min && value <= max;
}

function isRowArray(value: unknown, min: number, max: number): boolean {
  return (
    Array.isArray(value) &&
    value.length >= min &&
    value.length <= max &&
    value.every((row) => isPlainObject(row) && Object.keys(row).every((k) => IDENTIFIER.test(k)))
  );
}

/**
 * True when `value` consists only of JSON data: plain objects, arrays, strings,
 * finite numbers, booleans and null, nested at most `LIMITS.jsonDepth` deep.
 *
 * Structured clone lets an app send Maps, Dates, typed arrays, Blobs or BigInts;
 * none of those have a JSON representation, and silently dropping them would make
 * the gateway see something else than the app intended.
 */
export function isJsonData(value: unknown, depth = 0): boolean {
  if (depth > LIMITS.jsonDepth) {
    return false;
  }
  if (value === null || typeof value === "string" || typeof value === "boolean") {
    return true;
  }
  if (typeof value === "number") {
    return Number.isFinite(value);
  }
  if (Array.isArray(value)) {
    return value.every((v) => isJsonData(v, depth + 1));
  }
  if (isPlainObject(value)) {
    return Object.values(value).every((v) => isJsonData(v, depth + 1));
  }
  return false;
}

/** Validates a chat message list. */
function isMessages(value: unknown): boolean {
  return (
    Array.isArray(value) &&
    value.length >= 1 &&
    value.length <= LIMITS.messages &&
    value.every(
      (m) =>
        isPlainObject(m) &&
        (m["role"] === "system" || m["role"] === "user" || m["role"] === "assistant") &&
        typeof m["content"] === "string",
    )
  );
}

function isChatOpts(value: unknown): boolean {
  if (!isPlainObject(value)) {
    return false;
  }
  const t = value["temperature"];
  return (
    optional(t, (v) => typeof v === "number" && v >= 0 && v <= 2) &&
    optional(value["max_tokens"], (v) => isIntInRange(v, 1, 1_000_000)) &&
    optional(value["stop"], (v) => isStringArray(v, LIMITS.stop, (s) => typeof s === "string")) &&
    optional(value["response_format"], (v) => v === "text" || v === "json")
  );
}

function isOrderBy(value: unknown): boolean {
  return (
    Array.isArray(value) &&
    value.length <= LIMITS.orderBy &&
    value.every(
      (o) =>
        isPlainObject(o) &&
        isId(o["column"]) &&
        optional(o["direction"], (d) => d === "asc" || d === "desc"),
    )
  );
}

function isFilename(value: unknown): boolean {
  return isText(value, LIMITS.filename, 1) && !/[/\\]/.test(value) && value !== "." && value !== "..";
}

function isMeta(value: unknown): boolean {
  if (!isPlainObject(value)) {
    return false;
  }
  const fields = value["fields"];
  return (
    optional(value["title"], (v) => isText(v, LIMITS.metaText)) &&
    optional(value["description"], (v) => typeof v === "string" && v.length <= LIMITS.metaText) &&
    optional(
      fields,
      (f) =>
        isPlainObject(f) &&
        Object.keys(f).length <= LIMITS.metaFields &&
        Object.entries(f).every(([k, v]) => isText(k, 100, 1) && isText(v, LIMITS.metaText)),
    )
  );
}

function isFormSection(value: unknown): boolean {
  if (!isPlainObject(value)) {
    return false;
  }
  const fields = value["fields"];
  return (
    isText(value["heading"], LIMITS.formLabel, 1) &&
    Array.isArray(fields) &&
    fields.length <= LIMITS.formFields &&
    fields.every(
      (f) =>
        isPlainObject(f) &&
        isText(f["label"], LIMITS.formLabel, 1) &&
        typeof f["value"] === "string" &&
        f["value"].length <= LIMITS.formValue,
    )
  );
}

/** The PDF form report of contract S6: sections of label/value pairs plus photos. */
function isFormExport(p: Params): boolean {
  return (
    p["format"] === "pdf" &&
    p["rows"] === undefined &&
    p["table"] === undefined &&
    p["where"] === undefined &&
    p["columns"] === undefined &&
    Array.isArray(p["sections"]) &&
    p["sections"].length <= LIMITS.formSections &&
    p["sections"].every(isFormSection) &&
    optional(p["title"], (v) => isText(v, LIMITS.formLabel)) &&
    optional(p["attachments"], (v) => isStringArray(v, LIMITS.formAttachments, isAttachmentId)) &&
    optional(p["filename"], isFilename) &&
    optional(p["attach"], (v) => typeof v === "boolean")
  );
}

function isExport(p: Params): boolean {
  if (p["layout"] === "form") {
    return isFormExport(p);
  }
  if (p["layout"] !== undefined && p["layout"] !== "table") {
    return false;
  }
  const hasRows = p["rows"] !== undefined;
  const hasTable = p["table"] !== undefined;
  if (hasRows === hasTable) {
    return false; // exactly one source
  }
  return (
    (p["format"] === "xlsx" || p["format"] === "csv" || p["format"] === "pdf") &&
    (hasRows ? isRowArray(p["rows"], 0, Number.MAX_SAFE_INTEGER) : isId(p["table"])) &&
    optional(p["where"], (w) => hasTable && isWhere(w)) &&
    optional(p["columns"], (c) => isStringArray(c, 1000, isId)) &&
    optional(p["filename"], isFilename) &&
    optional(p["meta"], isMeta) &&
    optional(p["attach"], (v) => typeof v === "boolean")
  );
}

const EGRESS_TARGET = /^[a-z0-9][a-z0-9:_.-]{0,127}$/u;

function isTarget(value: unknown): boolean {
  return typeof value === "string" && EGRESS_TARGET.test(value);
}

const FLOW_FIELD = /^[A-Za-z_][A-Za-z0-9_]{0,63}$/u;
const SCREEN_ID = /^[a-z0-9][a-z0-9_-]{0,40}$/u;

/** A process a row is handed over to: names mapped to columns, never values (ADR-0104). */
function isProcess(p: Params, others: readonly string[]): boolean {
  const fields = p["fields"];
  return (
    isTarget(p["target"]) &&
    isPlainObject(fields) &&
    Object.keys(fields).length <= 50 &&
    Object.entries(fields).every(([name, column]) => FLOW_FIELD.test(name) && isId(column)) &&
    optional(p["link"], (link) => {
      if (!isPlainObject(link)) return false;
      const { field, screen, ...rest } = link;
      return typeof field === "string" && FLOW_FIELD.test(field) && typeof screen === "string" && SCREEN_ID.test(screen) && Object.keys(rest).length === 0;
    }) &&
    Object.keys(p).every((key) => key === "target" || key === "fields" || key === "link" || others.includes(key))
  );
}

/**
 * `egress.send` (S12): a target name, never an address or URL. Mail carries a
 * subject, plain text and at most 20 attachment references; a workflow
 * payload is any JSON object (the gateway caps its size).
 */
function isEgress(p: Params): boolean {
  if (typeof p["target"] !== "string" || !EGRESS_TARGET.test(p["target"]) || !isPlainObject(p["payload"])) {
    return false;
  }
  const payload = p["payload"] as Params;
  if (p["channel"] === "workflow") {
    return true;
  }
  if (p["channel"] === "flow") {
    // Start: any JSON object as input. Signal: a correlation and an optional object;
    // the gateway knows which mode the target has and checks again.
    const correlation = payload["correlation"];
    return correlation === undefined || (isText(correlation, 512, 1) && Object.keys(payload).every((key) => key === "correlation" || (key === "payload" && isPlainObject(payload["payload"]))));
  }
  return (
    p["channel"] === "mail" &&
    isText(payload["subject"], 200, 1) &&
    // Plain text: line breaks and tabs are fine, other control characters are refused.
    typeof payload["text"] === "string" &&
    isText(payload["text"].replace(/[\n\r\t]/gu, ""), 20_000) &&
    payload["text"].length <= 20_000 &&
    optional(payload["attachments"], (a) => isStringArray(a, 20, (v) => typeof v === "string" && v.length > 0 && v.length <= 128)) &&
    Object.keys(payload).every((key) => key === "subject" || key === "text" || key === "attachments")
  );
}

// Flow's run ids are integers, like its task ids: no dot segments.
const FLOW_RUN_ID = /^[0-9]{1,18}$/u;
const TASK_ID = /^[0-9]{1,18}$/u;
const TASK_DECISION = /^[A-Za-z0-9_.:-]{1,64}$/u;

/** `task.context`: nothing, or the frame's own task id (the gateway refuses any other). */
function isTaskContext(p: Params): boolean {
  return Object.keys(p).every((key) => key === "task_id") && optional(p["task_id"], (v) => typeof v === "string" && TASK_ID.test(v));
}

/** `task.complete`: a decision (approval), form fields (form step) or both, nothing else. */
function isTaskComplete(p: Params): boolean {
  return (
    (p["decision"] !== undefined || p["fields"] !== undefined) &&
    Object.keys(p).every((key) => key === "task_id" || key === "decision" || key === "fields") &&
    optional(p["task_id"], (v) => typeof v === "string" && TASK_ID.test(v)) &&
    optional(p["decision"], (v) => typeof v === "string" && TASK_DECISION.test(v)) &&
    optional(p["fields"], isPlainObject)
  );
}

/**
 * Validates an inner path for `ui.navigate`. The shell appends it to
 * `/a/<slug>`, so it must stay inside that prefix: absolute, no scheme, no
 * protocol-relative `//`, no backslashes, no dot segments.
 */
export function isInnerPath(value: unknown): value is string {
  if (typeof value !== "string" || value.length === 0 || value.length > LIMITS.path) {
    return false;
  }
  if (!value.startsWith("/") || value.startsWith("//") || !PATH_CHARS.test(value)) {
    return false;
  }
  const pathPart = value.split(/[?#]/u, 1)[0] ?? "";
  let decoded: string;
  try {
    decoded = decodeURIComponent(pathPart);
  } catch {
    return false;
  }
  if (decoded.includes("\\") || CONTROL_CHARS.test(decoded) || decoded.startsWith("//")) {
    return false;
  }
  return !decoded.split("/").some((segment) => segment === ".." || segment === ".");
}

/** Keys of `value` are all in `allowed`. */
function onlyKeys(value: Readonly<Record<string, unknown>>, allowed: readonly string[]): boolean {
  return Object.keys(value).every((k) => allowed.includes(k));
}

const METRIC_TEXT = 200;
const METRIC_OPS = ["eq", "in", "between", "gte", "lte"];

function isMetricScalar(value: unknown): boolean {
  return isText(value, METRIC_TEXT) || typeof value === "boolean" || (typeof value === "number" && Number.isFinite(value));
}

function isMetricFilter(value: unknown): boolean {
  return (
    isPlainObject(value) &&
    onlyKeys(value, ["field", "op", "value", "viewer_changeable"]) &&
    isText(value["field"], METRIC_TEXT, 1) &&
    typeof value["op"] === "string" &&
    METRIC_OPS.includes(value["op"]) &&
    optional(value["value"], (v) => isMetricScalar(v) || isStringArray(v, 100, isMetricScalar)) &&
    typeof value["viewer_changeable"] === "boolean"
  );
}

/** `data.metric`: one bound selection of a Data metric version (S-16). */
function isMetricRequest(p: Params): boolean {
  const metric = p["metric"];
  return (
    onlyKeys(p, ["metric", "dimensions", "filters"]) &&
    isPlainObject(metric) &&
    onlyKeys(metric, ["id", "version"]) &&
    isText(metric["id"], METRIC_TEXT, 1) &&
    isIntInRange(metric["version"], 1, Number.MAX_SAFE_INTEGER) &&
    isStringArray(p["dimensions"], 16, (d) => isText(d, METRIC_TEXT, 1)) &&
    isStringArray(p["filters"], 32, isMetricFilter)
  );
}

const PERIODS: readonly unknown[] = ["day", "week", "month", "quarter", "year"];

function isGroupBy(value: unknown): boolean {
  return isPlainObject(value) && onlyKeys(value, ["column", "period"]) && isId(value["column"]) && optional(value["period"], (v) => PERIODS.includes(v));
}

function isAggregateQuery(value: unknown): boolean {
  return (
    isPlainObject(value) &&
    onlyKeys(value, ["where", "column", "group_by", "limit"]) &&
    optional(value["where"], (w) => isWhere(w)) &&
    optional(value["column"], isId) &&
    optional(value["group_by"], (g) => isStringArray(g, LIMITS.aggregateGroupBy, isGroupBy)) &&
    optional(value["limit"], (v) => isIntInRange(v, 1, LIMITS.queryLimit))
  );
}

/** `store.aggregate` (ADR-0096): a closed set of keys, unlike `store.query`. */
function isAggregate(p: Params): boolean {
  const queries = p["queries"];
  return (
    onlyKeys(p, ["table", "time_zone", "queries"]) &&
    isId(p["table"]) &&
    optional(p["time_zone"], (v) => isText(v, LIMITS.timeZone, 1)) &&
    Array.isArray(queries) &&
    queries.length >= 1 &&
    queries.length <= LIMITS.aggregateQueries &&
    queries.every(isAggregateQuery)
  );
}

const DOCUMENT_FIELD_NAME = /^[a-z][a-z0-9_]{0,62}$/u;
const DOCUMENT_CHECKS: ReadonlySet<unknown> = new Set(["dangerous_goods", "hazardous_waste"]);
const DOCUMENT_FIELD_TYPES: ReadonlySet<unknown> = new Set(["text", "longtext", "integer", "decimal", "boolean", "date", "datetime", "choice"]);

function isDocumentField(value: unknown): boolean {
  return (
    isPlainObject(value) &&
    onlyKeys(value, ["name", "label", "type", "options", "hint"]) &&
    typeof value["name"] === "string" &&
    DOCUMENT_FIELD_NAME.test(value["name"]) &&
    isText(value["label"], 120, 1) &&
    DOCUMENT_FIELD_TYPES.has(value["type"]) &&
    (value["type"] === "choice"
      ? isStringArray(value["options"], LIMITS.documentOptions, (o) => isText(o, 200, 1)) && (value["options"] as unknown[]).length > 0
      : value["options"] === undefined) &&
    optional(value["hint"], (v) => isText(v, 300))
  );
}

/** `document.read` (ADR-0103): a closed set of keys; the app gives no prompt. */
function isDocumentRead(p: Params): boolean {
  const { attachments, text, fields, checks } = p;
  return (
    onlyKeys(p, ["model", "attachments", "text", "fields", "checks"]) &&
    isId(p["model"]) &&
    (attachments === undefined
      ? isText(text, LIMITS.documentText, 1)
      : text === undefined && Array.isArray(attachments) && attachments.length >= 1 && attachments.length <= LIMITS.documentPages && attachments.every(isAttachmentId)) &&
    Array.isArray(fields) &&
    fields.length >= 1 &&
    fields.length <= LIMITS.documentFields &&
    fields.every(isDocumentField) &&
    optional(checks, (v) => Array.isArray(v) && new Set(v).size === v.length && v.every((c) => DOCUMENT_CHECKS.has(c)))
  );
}

const VALIDATORS: Readonly<Record<Method, (p: Params, maxText: number) => boolean>> = {
  "data.call": (p) => isId(p["connector"]) && isId(p["tool"]) && isPlainObject(p["args"]),
  "data.view": (p) => isId(p["view"]) && isPlainObject(p["params"]),
  "data.metric": isMetricRequest,
  "llm.chat": (p) =>
    isId(p["model"]) &&
    isMessages(p["messages"]) &&
    optional(p["opts"], isChatOpts) &&
    optional(p["stream"], (v) => typeof v === "boolean"),
  "store.query": (p) =>
    isId(p["table"]) &&
    optional(p["where"], (w) => isWhere(w)) &&
    optional(p["order_by"], isOrderBy) &&
    optional(p["newest_first"], (v) => v === true && p["order_by"] === undefined) &&
    optional(p["limit"], (v) => isIntInRange(v, 1, LIMITS.queryLimit)) &&
    optional(p["page_token"], (v) => typeof v === "string" && v.length <= LIMITS.pageToken),
  "store.aggregate": isAggregate,
  // `offline` and `idempotency_key` are the shell's to set (C2).
  "store.insert": (p) =>
    isId(p["table"]) &&
    isRowArray(p["rows"], 1, p["process"] === undefined ? LIMITS.insertRows : 1) &&
    optional(p["process"], (v) => isPlainObject(v) && isAttachmentId(v["key"]) && isProcess(v, ["key"])) &&
    Object.keys(p).every((k) => k === "table" || k === "rows" || k === "process"),
  "store.update": (p) =>
    isId(p["table"]) && isWhere(p["where"], true) && isRowArray([p["set"]], 1, 1) && Object.keys(p["set"] as object).length > 0,
  "store.delete": (p) => isId(p["table"]) && isWhere(p["where"], true),
  "store.assign": (p) =>
    isId(p["table"]) && isAttachmentId(p["id"]) && (p["assignee"] === null || isAttachmentId(p["assignee"])) && onlyKeys(p, ["table", "id", "assignee"]),
  "store.assignees": (p) => isId(p["table"]) && optional(p["search"], (v) => isText(v, LIMITS.search)) && onlyKeys(p, ["table", "search"]),
  "store.assignments": (p) =>
    isId(p["table"]) && isStringArray(p["ids"], LIMITS.entries, isAttachmentId) && (p["ids"] as unknown[]).length > 0 && onlyKeys(p, ["table", "ids"]),
  "export.create": isExport,
  "user.me": () => true,
  "app.info": () => true,
  "ui.copy": (p, maxText) => typeof p["text"] === "string" && p["text"].length <= maxText,
  "ui.notify": (p) =>
    isText(p["message"], LIMITS.notify, 1) &&
    optional(p["level"], (v) => v === "info" || v === "success" || v === "warning" || v === "error"),
  "ui.setTitle": (p) => isText(p["title"], LIMITS.title),
  "ui.navigate": (p) => isInnerPath(p["path"]),
  "ui.openLink": (p) => isText(p["url"], LIMITS.url, 1) && optional(p["reason"], (v) => isText(v, LIMITS.linkReason)),
  "media.capture": (p) => optional(p["max_edge"], (v) => isIntInRange(v, LIMITS.mediaEdgeMin, LIMITS.mediaEdgeMax)),
  "media.document": (p) =>
    onlyKeys(p, ["max_edge", "max_pages"]) &&
    optional(p["max_edge"], (v) => isIntInRange(v, LIMITS.mediaEdgeMin, LIMITS.mediaEdgeMax)) &&
    optional(p["max_pages"], (v) => isIntInRange(v, 1, LIMITS.documentPages)),
  "document.read": isDocumentRead,
  "media.listen": (p) =>
    optional(p["language"], isSpeechLanguage) && optional(p["max_seconds"], (v) => isIntInRange(v, 1, LIMITS.listenSeconds)),
  "ui.speak": (p) => isText(p["text"], LIMITS.speak, 1) && optional(p["language"], isSpeechLanguage),
  "media.read": (p) => isAttachmentId(p["attachment_id"]),
  "files.pick": (p) =>
    optional(p["accept"], (v) => isStringArray(v, FILE_KINDS.length, (k) => typeof k === "string" && (FILE_KINDS as readonly string[]).includes(k)) && new Set(v as string[]).size === (v as string[]).length),
  "files.info": (p) => isAttachmentId(p["attachment_id"]),
  "files.open": (p) => isAttachmentId(p["attachment_id"]),
  "egress.send": isEgress,
  "flow.run": (p) =>
    typeof p["target"] === "string" &&
    EGRESS_TARGET.test(p["target"]) &&
    typeof p["run_id"] === "string" &&
    FLOW_RUN_ID.test(p["run_id"]) &&
    Object.keys(p).every((key) => key === "target" || key === "run_id"),
  "flow.runs": (p) => typeof p["target"] === "string" && EGRESS_TARGET.test(p["target"]) && Object.keys(p).length === 1,
  // With `step`: the confirmation of that column, as the release declares it (ADR-0113).
  "flow.submit": (p) => isId(p["table"]) && isAttachmentId(p["id"]) && ("step" in p ? isId(p["step"]) && onlyKeys(p, ["table", "id", "step"]) : isProcess(p, ["table", "id"])),
  "flow.entries": (p) =>
    isId(p["table"]) &&
    isTarget(p["target"]) &&
    isStringArray(p["ids"], LIMITS.entries, isAttachmentId) &&
    (p["ids"] as unknown[]).length > 0 &&
    Object.keys(p).every((key) => key === "table" || key === "target" || key === "ids"),
  "task.context": isTaskContext,
  "task.complete": isTaskComplete,
};

/**
 * Validates the parameters of a known method.
 *
 * @param maxText upper bound for free text that has no fixed limit (`ui.copy`).
 */
export function validateParams(method: Method, params: Params, maxText: number): boolean {
  return isJsonData(params) && VALIDATORS[method](params, maxText);
}
