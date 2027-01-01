/**
 * Public types of the `@papaia-studio/sdk` API surface and their wire counterparts.
 *
 * The public API uses camelCase; the wire format (shared with the Python gateway)
 * uses snake_case. The mapping happens in exactly one place, `client.ts`, so the
 * two vocabularies never mix inside app code.
 */
import type { FieldError } from "./protocol.js";

/** A JSON scalar. */
export type Scalar = string | number | boolean | null;

/** Any JSON-compatible value. Values crossing the bridge must be of this type. */
export type JsonValue = Scalar | readonly JsonValue[] | JsonObject;

/** A JSON object. */
export interface JsonObject {
  readonly [key: string]: JsonValue;
}

/** One row of tabular data, keyed by column name. */
export type Row = Readonly<Record<string, JsonValue>>;

// ---------------------------------------------------------------------------
// Data metrics (papaia Data, read with the viewer's identity)
// ---------------------------------------------------------------------------

/** A filter condition of a bound Data metric; taken from the binding, never a result. */
export interface DataMetricFilter {
  readonly field: string;
  readonly op: "eq" | "in" | "between" | "gte" | "lte";
  readonly value?: string | number | boolean | readonly (string | number | boolean)[];
  readonly viewer_changeable: boolean;
}

/** One selection of a Data metric version, exactly as the app's screens bind it. */
export interface DataMetricRequest {
  readonly metric: { readonly id: string; readonly version: number };
  readonly dimensions?: readonly string[];
  readonly filters?: readonly DataMetricFilter[];
}

/** A column of a Data answer: the dimensions first, then the one measure. */
export interface DataMetricColumn {
  readonly name: string;
  readonly role: "dimension" | "measure";
  readonly unit?: string;
  readonly aggregate?: string;
}

/** Review status of a metric version as Data reports it. */
export type DataMetricStatus = "geprueft" | "ungeprueft" | "veraltet";

/**
 * The figures of one metric version as the viewing person may see them. Values
 * live only in the app's memory; nothing is stored by the platform.
 */
export interface DataMetricResult {
  readonly metric: { readonly id: string; readonly version: number; readonly title: string; readonly status: DataMetricStatus };
  readonly dataset: { readonly id: string; readonly version: number };
  /** Data class of the figures (platform scale). */
  readonly dataClass: string;
  /** When Data read the figures (ISO 8601). */
  readonly asOf: string;
  readonly columns: readonly DataMetricColumn[];
  /** One row per group, keyed by column name; decimals arrive as text. */
  readonly rows: readonly Row[];
  /** Data's page that shows how the figure is calculated, if Data named one. */
  readonly evidenceUrl: string | undefined;
  /** Newest version of the metric; above `metric.version` only for the app's owners. */
  readonly latestVersion: number;
  /** Fixed words: `ungeprueft`, `veraltet`, `neue_version`. */
  readonly notices: readonly string[];
  /** Whether the figures may leave the app as a file (Data's export limit). */
  readonly exportAllowed: boolean;
}

// ---------------------------------------------------------------------------
// Store
// ---------------------------------------------------------------------------

/**
 * Condition on one column. A bare scalar means equality; a range holds one lower
 * and one upper bound (`{ gte: 10, lt: 20 }`). All conditions in a
 * `Where` are combined with AND; OR is intentionally not offered in v1 so that the
 * gateway can translate filters into index-friendly, parameterised SQL.
 */
export type Condition =
  | Scalar
  | { readonly eq: Scalar }
  | { readonly ne: Scalar }
  | { readonly lt: string | number }
  | { readonly lte: string | number }
  | { readonly gt: string | number }
  | { readonly gte: string | number }
  | { readonly gt: string | number; readonly lt: string | number }
  | { readonly gt: string | number; readonly lte: string | number }
  | { readonly gte: string | number; readonly lt: string | number }
  | { readonly gte: string | number; readonly lte: string | number }
  | { readonly in: readonly Scalar[] }
  | { readonly is_null: boolean }
  | { readonly contains: string };

/** Column conditions combined with AND. */
export type Where = Readonly<Record<string, Condition>>;

/** Sort key for `store.query`. */
export interface OrderBy {
  readonly column: string;
  readonly direction?: "asc" | "desc";
}

/** Options for `studio.store.query`. */
export interface StoreQueryOptions {
  readonly where?: Where;
  readonly orderBy?: readonly OrderBy[];
  /**
   * `true`: the entry added last comes first. Not together with `orderBy`. Entries
   * added while paging neither repeat nor hide another one.
   */
  readonly newestFirst?: boolean;
  /** Page size, 1..1000. The gateway defaults to 100. */
  readonly limit?: number;
  /** Opaque page token from a previous page. */
  readonly pageToken?: string;
}

/** One page of rows. */
export interface StoreQueryResult<R extends Row = Row> {
  readonly rows: readonly R[];
  /** Token for the next page, or `null` on the last page. */
  readonly nextPageToken: string | null;
}

/** Calendar period of a group; weeks start on Monday. */
export type StorePeriod = "day" | "week" | "month" | "quarter" | "year";

/** One grouping of `store.aggregate`. */
export interface StoreGroupBy {
  /** Any column except those of type `json` and `attachment`. */
  readonly column: string;
  /** Only for `date` and `datetime`; the key is then the first day of the period, `YYYY-MM-DD`. */
  readonly period?: StorePeriod;
}

/** One question of `studio.store.aggregate`. */
export interface StoreAggregateQuery {
  readonly where?: Where;
  /** Column of type `integer` or `decimal` to calculate with; without it entries are only counted. */
  readonly column?: string;
  /** At most two groupings. */
  readonly groupBy?: readonly StoreGroupBy[];
  /** Number of groups, 1..1000. The gateway defaults to 200. */
  readonly limit?: number;
}

/**
 * Figures over entries. An average is `sum / n`. Decimal columns answer with
 * text, as `store.query` does, so that no digit is lost.
 */
export interface StoreFigures {
  /** Number of entries. */
  readonly rows: number;
  /** Number of entries with a number in `column`; 0 without a `column`. */
  readonly n: number;
  readonly sum: string | number | null;
  readonly min: string | number | null;
  readonly max: string | number | null;
}

/** The figures of one group; `keys` follow `groupBy`, an empty value is `null`. */
export interface StoreFigureGroup extends StoreFigures {
  readonly keys: readonly Scalar[];
}

/** Answer to one {@link StoreAggregateQuery}. */
export interface StoreAggregateResult {
  /** A first grouping by period: newest first; otherwise most entries first. Empty without `groupBy`. */
  readonly groups: readonly StoreFigureGroup[];
  /** Whether groups beyond `limit` are missing. */
  readonly truncated: boolean;
  /** Every matching entry, also those of missing groups. */
  readonly total: StoreFigures;
}

/** Result of `store.insert`. */
export interface StoreInsertResult {
  /** Primary keys of the inserted rows, in input order. Empty when the insert was queued. */
  readonly ids: readonly string[];
  /**
   * `true` when the shell had no connection and kept the insert in its offline
   * queue (tables declared under `spec.offline`, contract C2). The rows are
   * sent automatically once the device is online again and the same person is
   * signed in; until then they are not in the store, so do not query for them.
   */
  readonly queued?: boolean;
  /**
   * What became of the hand-over to a process (only with `process`, ADR-0104).
   * Absent when the insert was queued: the shell hands the row over with it.
   */
  readonly process?: SubmitResult;
}

/**
 * Hands a saved row over to a papaia Flow process, a declared `flow` start
 * target. The platform builds the input from the stored row, so what runs in
 * Flow is what was saved.
 */
export interface ProcessRequest {
  /** Name of the `flow` egress target. */
  readonly target: string;
  /** Names of the process mapped to columns of the table. Photos cannot be handed over; use `link`. */
  readonly fields: Readonly<Record<string, string>>;
  /** Field of the process that gets the address of the row in this app, and the screen it opens. */
  readonly link?: { readonly field: string; readonly screen: string };
}

/** `process` of `store.insert`. */
export interface InsertProcess extends ProcessRequest {
  /**
   * A random UUID for this one entry. Keep it until the outcome is known and send
   * it again after an error: the row is then found instead of entered twice.
   */
  readonly key: string;
}

/**
 * Outcome of a hand-over:
 *
 * - `started`: the process runs, `runId` names it;
 * - `open`: the row is saved, nothing was started. `code`, `messageKey` and
 *   `fields` say why; try again with `flow.submit`;
 * - `unclear`: the row is saved, the answer of Flow never came. With
 *   `repeatable`, `flow.submit` finds out without starting a second process;
 *   without, only Flow itself can tell.
 */
export type SubmitResult =
  | { readonly status: "started"; readonly runId: string }
  | { readonly status: "open"; readonly code: string; readonly messageKey: string; readonly fields?: readonly FieldError[] }
  | { readonly status: "unclear"; readonly repeatable: boolean };

/** The hand-over state of one stored row (`studio.flow.entries`). */
export interface EntryState {
  /** Id of the row. */
  readonly id: string;
  /** Whether the signed-in person entered it; only they can hand it over. */
  readonly own: boolean;
  /**
   * `open` and `unclear` as in {@link SubmitResult}; `submitted`: handed over by
   * somebody else, whose run Flow shows only to them; otherwise the state of the
   * person's own run now.
   */
  readonly status: FlowRunItem["status"] | "open" | "unclear" | "submitted";
  /** Only with `unclear`. */
  readonly repeatable?: boolean;
  readonly runId?: string;
  readonly decision?: string;
  /** Notes of the person's own run, as in {@link FlowRunState}. */
  readonly notes?: Readonly<Record<string, string>>;
  /** The step the person's own run waits at, as in {@link FlowRunState}. */
  readonly waitingStep?: WaitingStep;
  /** Time of the last attempt (RFC 3339). */
  readonly at?: string;
}

/** Somebody an entry can be assigned to (`studio.store.assignees`). */
export interface Assignee {
  /** What names the person in this app; not their account. */
  readonly ref: string;
  readonly name: string;
}

/** A person in the history of an entry. Only whoever may assign gets `ref` and `name`. */
export interface PersonMark {
  /** Whether it is the signed-in person. */
  readonly me: boolean;
  readonly ref?: string;
  /** Empty when the directory no longer knows the person. */
  readonly name?: string;
}

/** One step in the history of an entry, recorded by the platform. */
export interface AssignmentStep {
  readonly kind: "assigned" | "withdrawn" | "changed" | "confirmed";
  /** Time of the platform (RFC 3339). */
  readonly at: string;
  readonly by: PersonMark;
  /** Only with `assigned`. */
  readonly to?: PersonMark;
  /** Columns written by `changed` and `confirmed`. */
  readonly columns?: readonly string[];
}

/** Whom an entry is assigned to and what happened to it (`studio.store.assignments`). */
export interface AssignmentState {
  readonly id: string;
  readonly assignee?: PersonMark;
  readonly createdBy?: PersonMark;
  readonly steps: readonly AssignmentStep[];
  /** Confirmations that went on to a process, by column (ADR-0113). */
  readonly handovers?: readonly StepHandoverState[];
}

/** The hand-over of one confirmation to a process (ADR-0113). */
export interface StepHandoverState {
  /** The confirmation column. */
  readonly step: string;
  /** Whether the signed-in person confirmed it; only they can hand it over again. */
  readonly mine: boolean;
  /**
   * `open` and `unclear` as in {@link SubmitResult}; `submitted`: handed over by
   * somebody else, whose run Flow shows only to them; for the person who
   * confirmed, the state of their run now, as in {@link EntryState}.
   */
  readonly status: FlowRunItem["status"] | "open" | "unclear" | "submitted";
  /** Only with `unclear`. */
  readonly repeatable?: boolean;
  /** Only for the person who confirmed. */
  readonly runId?: string;
  readonly decision?: string;
  /** Notes of the person's own run, as in {@link FlowRunState}. */
  readonly notes?: Readonly<Record<string, string>>;
  /** The step the person's own run waits at, as in {@link FlowRunState}. */
  readonly waitingStep?: WaitingStep;
}

/** Result of `store.update` and `store.delete`. */
export interface StoreCountResult {
  readonly count: number;
  /**
   * Only for an update that confirmed a step with a process (ADR-0113): what
   * became of each start. The confirmation is saved whatever it says.
   */
  readonly handovers?: readonly StepSubmitResult[];
}

/** What became of the hand-over of one confirmation. */
export type StepSubmitResult = SubmitResult & { readonly id: string; readonly step: string };

// ---------------------------------------------------------------------------
// LLM
// ---------------------------------------------------------------------------

/** One chat message. Roles follow the chat-completions convention. */
export interface ChatMessage {
  readonly role: "system" | "user" | "assistant";
  readonly content: string;
}

/** Request for `studio.llm.chat` / `studio.llm.stream`. */
export interface ChatRequest {
  /** Logical model alias from the LLM catalog, as declared in the manifest. */
  readonly model: string;
  readonly messages: readonly ChatMessage[];
  readonly temperature?: number;
  readonly maxTokens?: number;
  readonly stop?: readonly string[];
  /** Ask the model for a JSON object. The gateway does not validate the output. */
  readonly responseFormat?: "text" | "json";
}

/** Token accounting, when the backend reports it. */
export interface ChatUsage {
  readonly promptTokens: number;
  readonly completionTokens: number;
}

/** Final result of a chat completion. */
export interface ChatResult {
  readonly message: ChatMessage;
  /** Model alias that served the request. */
  readonly model: string;
  readonly finishReason: "stop" | "length" | "content_filter" | "error" | null;
  readonly usage: ChatUsage | null;
}

/** One streamed piece of assistant output. */
export interface ChatDelta {
  readonly delta: string;
}

// ---------------------------------------------------------------------------
// Export
// ---------------------------------------------------------------------------

/** Formats the platform exporter produces. */
export type ExportFormat = "xlsx" | "csv" | "pdf";

/** Metadata printed on the cover page or metadata sheet. */
export interface ExportMeta {
  readonly title?: string;
  readonly description?: string;
  /** Additional key/value pairs; values are rendered verbatim and escaped. */
  readonly fields?: Readonly<Record<string, string>>;
}

/** Whether the file goes to the person or stays for this app's `egress.send`. */
interface ExportDelivery {
  /**
   * `true`: the shell does not hand the file to the person; the result carries
   * `exportId`, which this app (and only this app, in this session) can attach
   * to a mail with `studio.egress.send`. The id is single use and expires with
   * the export. Default `false`: the person gets the file and no id is returned.
   */
  readonly attach?: boolean;
}

/** Date formats of an import file. */
export type CsvDateFormat = "yyyy-mm-dd" | "dd.mm.yyyy" | "dd/mm/yyyy" | "mm/dd/yyyy" | "yyyymmdd";

/** Encodings of an import file; `cp1252` is Windows-1252. */
export type CsvEncoding = "utf-8" | "utf-8-sig" | "cp1252";

/** How a column of an import file is written. */
export type CsvColumnType = "text" | "number" | "date" | "datetime";

/**
 * The layout of a CSV file that another system imports (ADR-0114). Numbers and
 * dates are written as `types` says; every text is still escaped.
 */
export interface CsvLayout {
  /** Default `,`. */
  readonly delimiter?: "," | ";" | "\t" | "|";
  /** Default `.`. */
  readonly decimal?: "," | ".";
  /** Default `yyyy-mm-dd`. */
  readonly date_format?: CsvDateFormat;
  /** Default `utf-8-sig` (UTF-8 with a byte order mark). */
  readonly encoding?: CsvEncoding;
  /** Default `true`. */
  readonly header?: boolean;
  /** Names in the header row, one per column, in the order of `columns`. */
  readonly headers?: readonly string[];
  readonly types?: Readonly<Record<string, CsvColumnType>>;
  /** What a person reads instead of a stored value, by column: `{ state: { ok: "Fine" } }`. Escaped like every text. */
  readonly labels?: Readonly<Record<string, Readonly<Record<string, string>>>>;
}

interface ExportBase extends ExportDelivery {
  readonly format: ExportFormat;
  /** Suggested file name without directory. The gateway sanitises it. */
  readonly filename?: string;
  readonly meta?: ExportMeta;
  /** Only with `format: "csv"`: the layout another system expects. */
  readonly csv?: CsvLayout;
}

/** Export rows the app already holds. */
export interface ExportRowsRequest extends ExportBase {
  readonly rows: readonly Row[];
  /** Column order; defaults to the keys of the first row. */
  readonly columns?: readonly string[];
  readonly table?: never;
}

/** Export (a filtered subset of) an app store table server-side. */
export interface ExportTableRequest extends ExportBase {
  readonly table: string;
  readonly where?: Where;
  readonly columns?: readonly string[];
  readonly rows?: never;
}

/** One label/value pair of a form report. */
export interface FormField {
  readonly label: string;
  readonly value: string;
}

/** One section of a form report. */
export interface FormSection {
  readonly heading: string;
  readonly fields: readonly FormField[];
}

/**
 * A PDF form report (`layout: "form"`): an A4 document with a cover naming
 * the app, version, time of generation and data class, one block per section
 * and the given photos (attachment ids of this app, see `studio.media`).
 */
export interface ExportFormRequest extends ExportDelivery {
  readonly format: "pdf";
  readonly layout: "form";
  readonly title?: string;
  readonly sections: readonly FormSection[];
  /** Attachment ids from `studio.media.capturePhoto`, at most 50. */
  readonly attachments?: readonly string[];
  readonly filename?: string;
  readonly rows?: never;
  readonly table?: never;
}

/** Request for `studio.export.create`: rows, a table, or a PDF form report. */
export type ExportRequest = ExportRowsRequest | ExportTableRequest | ExportFormRequest;

/**
 * Result of an export. The file itself is delivered to the user by the shell; the
 * app never sees a download URL because it could not use it anyway.
 */
export interface ExportResult {
  readonly filename: string;
  readonly format: ExportFormat;
  /** Size in bytes. */
  readonly size: number;
  /** Only with `attach: true`: the id to pass in `MailPayload.attachments`. */
  readonly exportId?: string;
  /** Characters the encoding of an import file cannot hold, written as `?`. */
  readonly replaced?: number;
}

/** Result of an export created with `attach: true`. */
export interface AttachableExportResult extends ExportResult {
  readonly exportId: string;
}

// ---------------------------------------------------------------------------
// Outbound mail and workflows (contract S12, ADR-0043)
// ---------------------------------------------------------------------------

/** Channel of an administrator-defined outbound target. */
export type EgressChannel = "mail" | "workflow" | "flow";

/**
 * A mail to a fixed target. The administrator chose the recipients; the app
 * only writes subject and plain text, and may attach this app's photos
 * (attachment ids from `media.capturePhoto`) and its own exports (`exportId`
 * of `export.create` with `attach: true`).
 */
export interface MailPayload {
  readonly subject: string;
  readonly text: string;
  readonly attachments?: readonly string[];
}

/** Result of `studio.egress.send`. */
export interface EgressResult {
  readonly delivered: boolean;
  /** Mail: number of fixed recipients. */
  readonly recipients?: number;
  /** Workflow: HTTP status the workflow answered with. */
  readonly status?: number;
}

/**
 * What an app learns from papaia Flow (ADR-0071): the started run, or how
 * many waiting runs a signal woke. Nothing else of Flow's answer reaches the app.
 */
export interface FlowResult {
  readonly delivered: boolean;
  /** Start: id of the new run. */
  readonly runId?: string;
  /** Start: state of the new run (for example `running`). */
  readonly state?: string;
  /** Signal: number of runs that were waiting and woke up. */
  readonly woken?: number;
}

/** What an app shows of a run the person started (S-17); nothing of its data. */
export interface FlowRunState {
  readonly runId: string;
  /** Flow's own state of the run (for example `running`, `waiting`, `succeeded`). */
  readonly state: string;
  /** The state in plain terms: running, waiting for approval, approved, rejected, completed or ended. */
  readonly status: "running" | "waiting" | "approved" | "rejected" | "completed" | "ended";
  /** The word of the last decision (an outcome the workflow names), once it is made. */
  readonly decision?: string;
  /**
   * The run's notes by name, as Flow returns them to the person who started it:
   * plain text, at most ten of at most 1000 characters (ADR-0113). Never markup.
   */
  readonly notes?: Readonly<Record<string, string>>;
  /** While the run waits: the step it waits at, when papaia Flow names it (ADR-0123). */
  readonly waitingStep?: WaitingStep;
}

/**
 * The step a waiting run waits at (ADR-0123): the step's name in the workflow,
 * one line of at most 120 characters, and what it waits for. Plain text, never markup.
 */
export interface WaitingStep {
  readonly title: string;
  /** `approval`, `form`, `signal` (a message), `timer`, `retry` (Flow tries again) or `other`. */
  readonly kind: "approval" | "form" | "signal" | "timer" | "retry" | "other";
}

/** One of the person's own runs of a start target (`studio.flow.runs`). */
export interface FlowRunItem {
  readonly runId: string;
  /** When the person started it from this app (RFC 3339). */
  readonly startedAt: string;
  /** As in {@link FlowRunState}; `unknown` when Flow gives no answer for this run. */
  readonly status: FlowRunState["status"] | "unknown";
  readonly decision?: string;
  /** As in {@link FlowRunState}. */
  readonly notes?: Readonly<Record<string, string>>;
  /** As in {@link FlowRunState}. */
  readonly waitingStep?: WaitingStep;
}

/**
 * The Flow step an app was opened for (S-18), read only. The app cannot
 * switch to another task; the gateway refuses any other task id.
 */
export interface TaskContext {
  readonly taskId: string;
  readonly runId: string;
  readonly workflow: string;
  /** `approval`: decide with one of `outcomes`; `form`: fill in `form`, or decide with one of `outcomes`. */
  readonly kind: "approval" | "form";
  /** `open` while the step waits; anything else means it is done. */
  readonly state: string;
  readonly title?: string;
  readonly outcomes: readonly string[];
  /** JSON schema of a form step. */
  readonly form?: JsonObject;
  /** The step's input as Flow shows it to the assignee (frozen). */
  readonly input: unknown;
  readonly dueAt?: string;
}

/**
 * `studio.task.complete`: a decision and/or form fields. A step of the kind
 * `form` may be decided too, with or without fields; with fields alone it goes
 * on with the first of its `outcomes`.
 */
export interface TaskCompletion {
  readonly decision?: string;
  readonly fields?: JsonObject;
}

/**
 * Result of `studio.task.complete`. A step that needs several votes is not
 * complete after the first one: `completed` is `false` then, `counted` is
 * `true` and others still have to decide.
 */
export interface TaskCompleted {
  readonly completed: boolean;
  readonly taskId: string;
  /** The person's vote counts, the step is still open. */
  readonly counted?: true;
  /** Votes for this outcome so far. */
  readonly votes?: number;
  /** Votes the step needs. */
  readonly quorum?: number;
}

// ---------------------------------------------------------------------------
// Media (photos captured by the shell, contract S6)
// ---------------------------------------------------------------------------

/** Options for `studio.media.capturePhoto`. */
export interface CapturePhotoOptions extends CallOptions {
  /** Longest edge of the stored photo in pixels, 640 to 4096. Default 2048. */
  readonly maxEdge?: number;
}

/**
 * A photo the shell captured and stored as an attachment of this app. The app
 * never sees the camera or the original file: the shell scaled the image and
 * re-encoded it as JPEG, which removes location and device data.
 */
export interface CapturedPhoto {
  /** Attachment id; store it in a column of type `attachment` or pass it to a PDF form report. */
  readonly attachmentId: string;
  readonly width: number;
  readonly height: number;
  /** Size of the stored JPEG in bytes. */
  readonly bytes: number;
  readonly mime: "image/jpeg";
}

/** Options for `studio.media.captureDocument`. */
export interface CaptureDocumentOptions extends CallOptions {
  /** Longest edge of a stored page in pixels, 640 to 4096. Default 2048. */
  readonly maxEdge?: number;
  /** Most pages the person can hand over, 1 to 8. Default 4. A longer PDF is refused, never shortened. */
  readonly maxPages?: number;
}

/** The pages of a document, photographed or taken from a PDF, in order. */
export interface CapturedDocument {
  readonly pages: readonly CapturedPhoto[];
}

// ---------------------------------------------------------------------------
// Files picked in the shell (ADR-0117)
// ---------------------------------------------------------------------------

/**
 * Kinds of file a person may pick. The shell's file chooser offers only
 * these; the gateway decides by content, never by name or browser type.
 */
export const FILE_KINDS = ["pdf", "image", "text", "office"] as const;

/** A kind of file, see {@link FILE_KINDS}. */
export type FileKind = (typeof FILE_KINDS)[number];

/** Options for `studio.files.pick`. */
export interface PickFileOptions extends CallOptions {
  /** Kinds the chooser offers; default all. */
  readonly accept?: readonly FileKind[];
}

/** Whether a stored file was checked: only `clean` files can be opened. */
export type FileStatus = "pending" | "clean" | "infected";

/**
 * A file the shell stored as an attachment of this app. The app never sees
 * the file system or the bytes: the gateway checked the content (allowed type,
 * no macros, no scripts, no archive tricks), re-encoded pictures without their
 * metadata and, where the platform has a scanner, scanned it for malware.
 */
export interface StoredFile {
  /** Attachment id; store it in a column of type `attachment`. */
  readonly attachmentId: string;
  /** File name as the person chose it (shown to people, never used as a path). */
  readonly name: string;
  /** Size of the stored file in bytes. */
  readonly bytes: number;
  /** Type found from the content, for example `application/pdf`. */
  readonly mime: string;
  readonly status: FileStatus;
}

/** What `studio.files.open` handed to the person's browser. */
export interface OpenedFile {
  readonly name: string;
  readonly bytes: number;
  readonly mime: string;
}

// ---------------------------------------------------------------------------
// Documents read by a model (ADR-0103)
// ---------------------------------------------------------------------------

export type DocumentFieldType = "text" | "longtext" | "integer" | "decimal" | "boolean" | "date" | "datetime" | "choice";

/** A field the app wants to have read. */
export interface DocumentFieldRequest {
  /** Lower-case letters, digits and `_`, starting with a letter. */
  readonly name: string;
  /** What the field is called for people; the model looks for it. */
  readonly label: string;
  readonly type: DocumentFieldType;
  /** Allowed values of a `choice` field. */
  readonly options?: readonly string[];
  /** Where the value usually stands or what it looks like (at most 300 characters). */
  readonly hint?: string;
}

/** A check of the app the model may give its own view on; a signal, never a result. */
export type DocumentCheckName = "dangerous_goods" | "hazardous_waste";

/** Request for `studio.documents.read`. */
export type DocumentReadRequest = {
  /** Alias of a model; for pages one that reads images. */
  readonly model: string;
  readonly fields: readonly DocumentFieldRequest[];
  /** Each name once. */
  readonly checks?: readonly DocumentCheckName[];
} & (
  | {
      /** Attachment ids of the pages, in order, 1 to 8; only the person's own photos of this app. */
      readonly pages: readonly string[];
      readonly text?: undefined;
    }
  | {
      /** A dictated or typed text instead of pages, at most 12,000 characters. */
      readonly text: string;
      readonly pages?: undefined;
    }
);

/**
 * What came out for a field. `not_read`: the document does not say it or it was
 * not legible. `unusable`: the model gave a value that does not fit the field;
 * it was dropped. In both cases the person fills the field in.
 */
export interface DocumentFieldReading {
  readonly status: "read" | "not_read" | "unusable";
  readonly value: Scalar;
  /** Whether the copied text holds the value; `null` where that says nothing. */
  readonly inText: boolean | null;
}

/** Result of `studio.documents.read`. It is model output: show it, let the person check it. */
export interface DocumentReading {
  /** The copied text, one entry per page; for a request with `text` that text. */
  readonly pages: readonly string[];
  /** Every page was copied in full, without a gap. */
  readonly complete: boolean;
  readonly fields: Readonly<Record<string, DocumentFieldReading>>;
  readonly opinions: Readonly<Partial<Record<DocumentCheckName, "yes" | "no" | "unclear">>>;
  readonly model: string;
}

/** Languages speech can be recognised and spoken in. */
export type SpeechLanguage = "de" | "en";

/** Options for `studio.media.listen`. */
export interface ListenOptions extends CallOptions {
  /** Spoken language; default: the person's language. */
  readonly language?: SpeechLanguage;
  /** Longest recording in seconds, 1 to 60. Default 15. */
  readonly maxSeconds?: number;
}

/**
 * What the person said, as text. The app never gets the microphone or the
 * recording; the shell records, the platform turns it into text and drops it.
 */
export interface SpokenText {
  readonly text: string;
  readonly language: string;
}

/** Options for `studio.ui.speak`. */
export interface SpeakOptions extends CallOptions {
  /** Language of the text; default: the person's language. */
  readonly language?: SpeechLanguage;
}

/** Result of `studio.ui.speak`; `spoken: false` is not an error. */
export interface SpeakResult {
  readonly spoken: boolean;
}

// ---------------------------------------------------------------------------
// UI, user, app
// ---------------------------------------------------------------------------

/** Severity of a shell notification. */
export type NotifyLevel = "info" | "success" | "warning" | "error";

/** Request for `studio.ui.notify`. */
export interface NotifyRequest {
  readonly message: string;
  readonly level?: NotifyLevel;
}

/** What an app may know about the current user (spec §9: display name and locale only). */
export interface UserInfo {
  readonly displayName: string;
  /** BCP 47 language tag, for example `de-DE`. */
  readonly locale: string;
}

/** Review status as shown in the frame bar. */
export type AppStatus = "draft" | "team" | "reviewed";

/** Information about the running app release. */
export interface AppInfo {
  readonly slug: string;
  readonly name: string;
  /** Release identifier. */
  readonly version: string;
  readonly status: AppStatus;
  /** Whether speech recognition is set up; absent when the platform does not say (ADR-0090). */
  readonly speech?: boolean;
  /** Models of this app that read images; absent when the platform does not say (ADR-0103). */
  readonly imageModels?: readonly string[];
  /**
   * Whether this session can assign entries and list assigned ones; `false` on a
   * shared terminal, which refuses both (ADR-0115). Absent when the platform does not say.
   */
  readonly assignments?: boolean;
  /**
   * What the signed-in person may do in each table of the app: `read`, `insert`,
   * `update`, `delete`, `assign`; absent when the platform does not say. For
   * leaving out what is of no use to them: the platform decides on every call.
   */
  readonly tables?: Readonly<Record<string, readonly string[]>>;
}

// ---------------------------------------------------------------------------
// Call options
// ---------------------------------------------------------------------------

/** Per-call options accepted by every SDK method. */
export interface CallOptions {
  /** Overrides the client's default timeout for this call. */
  readonly timeoutMs?: number;
  /** Aborting sends a `cancel` to the shell and rejects with a `cancelled` error. */
  readonly signal?: AbortSignal;
}

/** Options for `studio.ui.openLink`. */
export interface OpenLinkOptions extends CallOptions {
  /** Short explanation shown to the user next to the target (at most 200 characters). */
  readonly reason?: string;
}
