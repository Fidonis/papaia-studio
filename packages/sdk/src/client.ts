/**
 * Typed in-app API (`studio.data`, `studio.llm`, `studio.store`, ...).
 *
 * This layer translates between the camelCase public API and the snake_case wire
 * format, applies per-method default timeouts and optional retry on rate limits,
 * and validates the shape of results so that app code can rely on the declared
 * types for platform-defined results. Results of `data.call` and `data.view` are
 * connector-defined and therefore passed through unvalidated.
 */
import { Connection, type ConnectionOptions, type EventHandler } from "./connection.js";
import { BridgeError, RateLimitedError, errorPayload } from "./errors.js";
import { ERROR_CODES, fieldErrors, isPlainObject, type ShellEventName } from "./protocol.js";
import { ChatStream } from "./stream.js";
import type {
  AppInfo,
  CallOptions,
  CapturedDocument,
  CapturedPhoto,
  CaptureDocumentOptions,
  CapturePhotoOptions,
  FileStatus,
  OpenedFile,
  PickFileOptions,
  StoredFile,
  ChatDelta,
  ChatMessage,
  ChatRequest,
  ChatResult,
  DataMetricColumn,
  DataMetricRequest,
  DataMetricResult,
  DataMetricStatus,
  DocumentFieldReading,
  DocumentReading,
  DocumentReadRequest,
  EgressChannel,
  EgressResult,
  Assignee,
  AssignmentState,
  AssignmentStep,
  EntryState,
  PersonMark,
  FlowResult,
  FlowRunItem,
  FlowRunState,
  ExportFormat,
  AttachableExportResult,
  ExportRequest,
  ExportResult,
  InsertProcess,
  JsonObject,
  JsonValue,
  ListenOptions,
  MailPayload,
  NotifyRequest,
  OpenLinkOptions,
  ProcessRequest,
  Row,
  SpeakOptions,
  SpeakResult,
  SpokenText,
  StoreAggregateQuery,
  StoreAggregateResult,
  StepHandoverState,
  StepSubmitResult,
  StoreCountResult,
  StoreFigures,
  StoreInsertResult,
  StoreQueryOptions,
  StoreQueryResult,
  SubmitResult,
  TaskCompleted,
  TaskCompletion,
  TaskContext,
  UserInfo,
  WaitingStep,
  Where,
} from "./types.js";
import { isScalar } from "./where.js";

/** Automatic retry policy for `rate_limited` responses. */
export interface RetryOptions {
  /** Additional attempts after the first one. `0` disables retries. */
  readonly maxRetries: number;
  /** Retry only when the platform asks to wait at most this long. */
  readonly maxDelayMs: number;
}

/** Options for {@link createClient}. */
export interface ClientOptions extends ConnectionOptions {
  /** Default timeout for calls. Default 30 s. */
  readonly timeoutMs?: number;
  /** Default timeout for LLM calls, which are slow by nature. Default 120 s. */
  readonly llmTimeoutMs?: number;
  /** Retry on `rate_limited`. Default: no retries, so apps decide explicitly. */
  readonly retry?: RetryOptions;
}

/** The `studio` object available to app code. */
export interface StudioClient {
  /** Connector tools and admin-curated data views. */
  readonly data: {
    /**
     * Calls a tool on a registered connector. The scope `tool:<connector>/<tool>:<access>`
     * must be declared in the manifest. The result shape is defined by the connector.
     */
    call<T = unknown>(connector: string, tool: string, args?: JsonObject, options?: CallOptions): Promise<T>;
    /** Reads an admin-curated data view. Requires `view:<name>`. */
    view<T = unknown>(name: string, params?: JsonObject, options?: CallOptions): Promise<T>;
    /**
     * Reads one version of a papaia Data metric with the identity of the person
     * viewing the app. Only a selection the app's screens bind is answered.
     */
    metric(request: DataMetricRequest, options?: CallOptions): Promise<DataMetricResult>;
  };
  /** Chat completions routed by the gateway according to data class and catalog. */
  readonly llm: {
    /** Runs a chat completion and resolves with the full answer. */
    chat(request: ChatRequest, options?: CallOptions): Promise<ChatResult>;
    /**
     * Runs a chat completion and yields partial output as it arrives. Breaking out
     * of the loop cancels the request. `final()` resolves with the complete result.
     */
    stream(request: ChatRequest, options?: CallOptions): ChatStream;
  };
  /** The app's own tables declared under `spec.store.tables`. */
  readonly store: {
    query<R extends Row = Row>(table: string, options?: StoreQueryOptions, call?: CallOptions): Promise<StoreQueryResult<R>>;
    /**
     * Counts, sums, smallest and largest values over every entry the person may
     * read, calculated by the platform; one result per query, at most 8 queries,
     * all from the same state of the table. `timeZone` (IANA name, default `UTC`)
     * decides to which day a `datetime` belongs.
     */
    aggregate(table: string, queries: readonly StoreAggregateQuery[], options?: { readonly timeZone?: string }, call?: CallOptions): Promise<readonly StoreAggregateResult[]>;
    /**
     * Adds rows. With `process`, the one row is handed over to a papaia Flow
     * process in the same step (ADR-0104): the row is saved whatever becomes of
     * the start, and `process` of the result says what did.
     */
    insert(table: string, rows: Row | readonly Row[], call?: CallOptions & { readonly process?: InsertProcess }): Promise<StoreInsertResult>;
    /** Updates matching rows. `where` must contain at least one condition. */
    update(table: string, where: Where, set: Row, call?: CallOptions): Promise<StoreCountResult>;
    /** Deletes matching rows. `where` must contain at least one condition. */
    delete(table: string, where: Where, call?: CallOptions): Promise<StoreCountResult>;
    /**
     * Assigns an entry to a person, or takes it back with `null` (ADR-0104). Needs
     * the right to assign; the table declares `assignment`. The person then reads
     * the entry and may write its confirmation columns, nobody else but holders of
     * rights on all rows may. Naming somebody else empties these columns.
     */
    assign(table: string, id: string, assignee: string | null, call?: CallOptions): Promise<StoreCountResult>;
    /** People an entry can be assigned to, for whoever may assign. `more`: narrow it with `search`. */
    assignees(table: string, search?: string, call?: CallOptions): Promise<{ readonly people: readonly Assignee[]; readonly more: boolean }>;
    /**
     * Whom entries are assigned to and who did what when, at most 50 at a time.
     * Entries the person may not read are left out. The filter
     * `{_assigned: "me" | "nobody" | "somebody"}` of `query` finds them.
     */
    assignments(table: string, ids: readonly string[], call?: CallOptions): Promise<AssignmentState[]>;
  };
  /** Server-generated files (XLSX/CSV/PDF), delivered to the user by the shell. */
  readonly export: {
    /** With `attach: true` the file stays for `egress.send` and the result carries `exportId`. */
    create(request: ExportRequest & { readonly attach: true }, options?: CallOptions): Promise<AttachableExportResult>;
    create(request: ExportRequest, options?: CallOptions): Promise<ExportResult>;
  };
  /**
   * Outbound mail and workflow webhooks to targets an administrator defined
   * (contract S12, ADR-0043). Requires `{kind: egress, channel, targets: [...]}`
   * in the manifest. The gateway compares the data this frame has read with
   * what the target may receive and refuses the send otherwise.
   */
  readonly egress: {
    /** Sends a mail (`MailPayload`) or a JSON payload to a workflow target. */
    send(channel: EgressChannel, target: string, payload: MailPayload | JsonObject, options?: CallOptions): Promise<EgressResult>;
  };
  /**
   * papaia Flow workflows (ADR-0071), through administrator-defined `flow`
   * egress targets: `{kind: egress, channel: flow, targets: [...]}` in the
   * manifest. The target fixes workflow and signal; the run starts as the
   * signed-in person, and the frame's data label must fit the target.
   */
  readonly flow: {
    /** Starts a run of the target's workflow with `input`. */
    start(target: string, input?: JsonObject, options?: CallOptions): Promise<FlowResult>;
    /** Sends the target's signal to the runs waiting for `correlation`. */
    signal(target: string, correlation: string, payload?: JsonObject, options?: CallOptions): Promise<FlowResult>;
    /**
     * State of a run the signed-in person started from this start target
     * (S-17). Runs of other people are `NotFoundError`.
     */
    run(target: string, runId: string, options?: CallOptions): Promise<FlowRunState>;
    /**
     * The runs the signed-in person started from this app and target in the
     * last 90 days, newest first, at most 20, with their state in Flow now.
     */
    runs(target: string, options?: CallOptions): Promise<FlowRunItem[]>;
    /**
     * Hands a saved row of the signed-in person over to a process, also again:
     * one row starts at most one process, however often this is called. Fails
     * with the reason when nothing was started; the row stays as it is.
     */
    submit(table: string, id: string, process: ProcessRequest, options?: CallOptions): Promise<SubmitResult>;
    /**
     * Hands the confirmation of `step` over to the process the release declares
     * for it (ADR-0113), also again: one confirmation starts at most one
     * process. Only the person who confirmed can.
     */
    submitStep(table: string, id: string, step: string, options?: CallOptions): Promise<SubmitResult>;
    /** Hand-over state of up to 50 rows, in the order asked; rows the person may not read are left out. */
    entries(table: string, ids: readonly string[], target: string, options?: CallOptions): Promise<EntryState[]>;
  };
  /**
   * The Flow step this app was opened for (S-18): an approval or a form step
   * that names the app. The shell binds the app's frame to that one task;
   * calls outside a task fail with `method_not_allowed`.
   */
  readonly task: {
    /** The step's context, read only. */
    context(options?: CallOptions): Promise<TaskContext>;
    /**
     * Sends the decision (approval step, one of `outcomes`) or the form fields
     * (form step) to Flow, once; a second attempt fails with `conflict`
     * ("already done"). A step that needs several votes answers
     * `completed: false` until enough people have decided.
     */
    complete(completion: TaskCompletion, options?: CallOptions): Promise<TaskCompleted>;
  };
  /**
   * Photos and speech captured by the shell (ADR-0042, ADR-0090). Requires the
   * manifest permission `{kind: media, capture: [photo], class: <class>}`,
   * for speech `capture: [speech]`. The app frame never gets the camera or the
   * microphone.
   */
  readonly media: {
    /**
     * Asks the shell to open its photo dialog (live camera where the device
     * allows it, otherwise a file chooser). Resolves with the stored
     * attachment; rejects with `MediaCancelledError` when the person closes
     * the dialog, `KilledError` under a kill switch and `ScopeMissingError`
     * when the permission is missing.
     */
    capturePhoto(options?: CapturePhotoOptions): Promise<CapturedPhoto>;
    /**
     * Asks the shell for a document: one or more photos, or a PDF whose pages
     * the shell turns into photos. Needs the same permission as a photo and
     * rejects like `capturePhoto`. Every page is an attachment of its own.
     */
    captureDocument(options?: CaptureDocumentOptions): Promise<CapturedDocument>;
    /**
     * Reads one of this app's photos as a JPEG `Blob` (show it with
     * `URL.createObjectURL`). Reading raises the frame's data label to the
     * class of the `media` permission.
     */
    read(attachmentId: string, options?: CallOptions): Promise<Blob>;
    /**
     * Asks the shell to record the person and resolves with the spoken text.
     * The recording is dropped after recognition. Receiving the text raises the
     * frame's data label to the class of the `media` permission. Rejects with
     * `MediaCancelledError` when the person closes the dialog, and with code
     * `unsupported` and `messageKey` `error.speech_not_set_up` when the platform
     * has no speech recognition: offer typing then.
     */
    listen(options?: ListenOptions): Promise<SpokenText>;
  };
  /**
   * Files a person picks in the shell (ADR-0117): PDF, pictures, plain text and
   * CSV, Word, Excel and PowerPoint files. Needs the manifest permission
   * `{kind: media, capture: [file], class: <class>}`. The frame never gets a
   * file chooser or the bytes; it keeps the attachment id in a column of type
   * `attachment`.
   */
  readonly files: {
    /**
     * Opens the shell's file dialog. Resolves with the stored file; rejects with
     * `MediaCancelledError` when the person closes the dialog, `KilledError`
     * under a kill switch, `ScopeMissingError` without the permission and a
     * `ValidationError` (`messageKey` `gateway.file_*`) when the gateway refused
     * the file, for example because of its type, a macro or its size.
     */
    pick(options?: PickFileOptions): Promise<StoredFile>;
    /** Name, size, type and check status of one of this app's files; raises the frame's label. */
    info(attachmentId: string, options?: CallOptions): Promise<StoredFile>;
    /**
     * Hands the file to the person's browser as a download; raises the frame's
     * label. Only `clean` files open.
     */
    open(attachmentId: string, options?: CallOptions): Promise<OpenedFile>;
  };
  /** Documents read by a model that sees images (ADR-0103). */
  readonly documents: {
    /**
     * Has a model copy the pages and fill in the declared fields. Needs the
     * manifest permissions for photos and `{kind: llm, models: [<alias>], with_data: true}`.
     * The result is model output: from then on changes, deletions and sends of
     * this frame wait for the person, new rows do not. Rejects with code
     * `method_not_allowed` and `messageKey` {@link NO_IMAGE_MODEL_KEY} when no
     * backend of the model reads images.
     */
    read(request: DocumentReadRequest, options?: CallOptions): Promise<DocumentReading>;
  };
  /** Shell user-interface services. */
  readonly ui: {
    /** Copies text to the clipboard through the shell. */
    copy(text: string, options?: CallOptions): Promise<void>;
    /** Shows a notification in the shell. */
    notify(request: NotifyRequest | string, options?: CallOptions): Promise<void>;
    /** Sets the title shown in the frame bar and the browser tab. */
    setTitle(title: string, options?: CallOptions): Promise<void>;
    /**
     * Updates the inner path of the deep link (`/a/<slug><innerPath>`), so that the
     * current view can be bookmarked and shared. `innerPath` must start with `/`.
     */
    navigate(innerPath: string, options?: CallOptions): Promise<void>;
    /**
     * Asks the shell to open an external `https` link in a new browser tab.
     *
     * Apps cannot open windows or navigate away themselves (ADR-0010). The shell
     * shows the full target to the user, applies the tenant's link allowlist, opens
     * confirmed links without opener or referrer, and logs the host. Resolves with
     * `true` when the user opened the link, `false` when they declined or policy
     * does not allow the host.
     */
    openLink(url: string, options?: OpenLinkOptions): Promise<boolean>;
    /**
     * Reads a short text (at most 500 characters) aloud with a voice installed
     * on the device. Works only within 60 seconds after a successful
     * `media.listen` of this app; otherwise, or without such a voice, nothing
     * happens and `spoken` is `false`. Always show the text as well.
     */
    speak(text: string, options?: SpeakOptions): Promise<SpeakResult>;
  };
  /** The current user. */
  readonly user: {
    me(options?: CallOptions): Promise<UserInfo>;
  };
  /** The running app release. */
  readonly app: {
    info(options?: CallOptions): Promise<AppInfo>;
  };
  /**
   * Subscribes to shell events: `navigate` (the user moved through history; data is
   * the new inner path) and `killed` (a kill switch now covers this app).
   */
  on(event: ShellEventName, handler: EventHandler): () => void;
  /** Closes the connection; in-flight calls reject with `cancelled`. */
  close(): void;
}

const DEFAULT_TIMEOUT_MS = 30_000;
const DEFAULT_LLM_TIMEOUT_MS = 120_000;
const NO_RETRY: RetryOptions = { maxRetries: 0, maxDelayMs: 0 };

/** Removes `undefined` members so they are not sent over the wire. */
function compact(record: Record<string, unknown>): Record<string, unknown> {
  return Object.fromEntries(Object.entries(record).filter(([, v]) => v !== undefined));
}

function protocolError(): BridgeError {
  return new BridgeError(errorPayload(ERROR_CODES.protocolError));
}

function asRecord(value: unknown): Record<string, unknown> {
  if (!isPlainObject(value)) {
    throw protocolError();
  }
  return value;
}

function asString(value: unknown): string {
  if (typeof value !== "string") {
    throw protocolError();
  }
  return value;
}

function asCount(value: unknown): number {
  if (typeof value !== "number" || !Number.isInteger(value) || value < 0) {
    throw protocolError();
  }
  return value;
}

function asChatMessage(value: unknown): ChatMessage {
  const m = asRecord(value);
  const role = m["role"];
  if (role !== "system" && role !== "user" && role !== "assistant") {
    throw protocolError();
  }
  return { role, content: asString(m["content"]) };
}

const FINISH_REASONS = new Set(["stop", "length", "content_filter", "error"]);

/** Maps a wire `llm.chat` result to {@link ChatResult}. */
export function toChatResult(value: unknown): ChatResult {
  const r = asRecord(value);
  const finish = r["finish_reason"];
  const usage = r["usage"];
  let mappedUsage: ChatResult["usage"] = null;
  if (usage !== null && usage !== undefined) {
    const u = asRecord(usage);
    mappedUsage = {
      promptTokens: asCount(u["prompt_tokens"]),
      completionTokens: asCount(u["completion_tokens"]),
    };
  }
  return {
    message: asChatMessage(r["message"]),
    model: asString(r["model"]),
    finishReason:
      typeof finish === "string" && FINISH_REASONS.has(finish)
        ? (finish as ChatResult["finishReason"])
        : null,
    usage: mappedUsage,
  };
}

/** Maps a streamed chunk to {@link ChatDelta}; malformed chunks are dropped. */
function toChatDelta(value: unknown): ChatDelta | undefined {
  return isPlainObject(value) && typeof value["delta"] === "string" ? { delta: value["delta"] } : undefined;
}

const EXPORT_FORMATS = new Set<string>(["xlsx", "csv", "pdf"]);

/** Export ids are opaque URL-safe tokens of the gateway (contract S12). */
const EXPORT_ID = /^[A-Za-z0-9_-]{16,128}$/u;

function asExportId(value: unknown): string {
  if (typeof value !== "string" || !EXPORT_ID.test(value)) {
    throw protocolError();
  }
  return value;
}

/** Bounds of `maxEdge` (contract S6). */
export const MEDIA_MAX_EDGE = { min: 640, max: 4096, default: 2048 } as const;

/** Maps a wire `media.capture` result to {@link CapturedPhoto}. */
const FLOW_ID = /^[A-Za-z0-9_.:-]{1,128}$/u;

/** Only the typed fields of a flow answer; anything else is dropped. */
function toFlowResult(value: unknown): FlowResult {
  const r = asRecord(value);
  const runId = r["run_id"];
  const state = r["state"];
  const woken = r["woken"];
  return {
    delivered: r["delivered"] === true,
    ...(typeof runId === "string" && FLOW_ID.test(runId) ? { runId } : {}),
    ...(typeof state === "string" && FLOW_ID.test(state) ? { state } : {}),
    ...(typeof woken === "number" && Number.isInteger(woken) && woken >= 0 ? { woken } : {}),
  };
}

function asFigure(value: unknown): string | number | null {
  if (value === null || typeof value === "string" || (typeof value === "number" && Number.isFinite(value))) {
    return value;
  }
  throw protocolError();
}

function toFigures(r: Record<string, unknown>): StoreFigures {
  return { rows: asCount(r["rows"]), n: asCount(r["n"]), sum: asFigure(r["sum"]), min: asFigure(r["min"]), max: asFigure(r["max"]) };
}

function toAggregateResult(value: unknown): StoreAggregateResult {
  const r = asRecord(value);
  const groups = r["groups"];
  if (!Array.isArray(groups) || typeof r["truncated"] !== "boolean") {
    throw protocolError();
  }
  return {
    groups: groups.map((group: unknown) => {
      const g = asRecord(group);
      const keys = g["keys"];
      if (!Array.isArray(keys) || !keys.every(isScalar)) {
        throw protocolError();
      }
      return { keys, ...toFigures(g) };
    }),
    truncated: r["truncated"],
    total: toFigures(asRecord(r["total"])),
  };
}

const RUN_STATUS = new Set(["running", "waiting", "approved", "rejected", "completed", "ended"]);
const DECISION = /^[A-Za-z0-9_.:-]{1,64}$/u;

function decisionOf(value: unknown): { readonly decision?: string } {
  return typeof value === "string" && DECISION.test(value) ? { decision: value } : {};
}

const NOTE_NAME = /^[a-z][a-z0-9_-]{0,62}$/u;
const NOTES_MAX = 10;
const NOTE_MAX = 1000;

/** The notes of a run (ADR-0113): plain text by name, bounded; anything else is left out. */
function notesOf(value: unknown): { readonly notes?: Readonly<Record<string, string>> } {
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    return {};
  }
  const notes: Record<string, string> = {};
  for (const [name, text] of Object.entries(value as Record<string, unknown>).slice(0, NOTES_MAX)) {
    if (NOTE_NAME.test(name) && typeof text === "string" && text.length > 0) {
      notes[name] = text.slice(0, NOTE_MAX);
    }
  }
  return Object.keys(notes).length > 0 ? { notes } : {};
}

const WAIT_KINDS: ReadonlySet<string> = new Set(["approval", "form", "signal", "timer", "retry", "other"]);
const STEP_TITLE_MAX = 120;
// Control characters and the marks that turn the direction of text.
// eslint-disable-next-line no-control-regex -- matching control characters is the point.
const NOT_SHOWN = /[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2066-\u2069]+/gu;

/** The step a waiting run waits at (ADR-0123): one line of plain text; anything else is none. */
function waitingStepOf(value: unknown): { readonly waitingStep?: WaitingStep } {
  if (value === null || typeof value !== "object" || Array.isArray(value)) return {};
  const r = value as Record<string, unknown>;
  const title = typeof r["title"] === "string" ? r["title"].replace(NOT_SHOWN, " ").replace(/\s+/gu, " ").trim().slice(0, STEP_TITLE_MAX).trim() : "";
  if (title === "") return {};
  const kind = typeof r["kind"] === "string" && WAIT_KINDS.has(r["kind"]) ? (r["kind"] as WaitingStep["kind"]) : "other";
  return { waitingStep: { title, kind } };
}

function toFlowRunItems(value: unknown): FlowRunItem[] {
  const items = asRecord(value)["items"];
  if (!Array.isArray(items)) {
    throw protocolError();
  }
  return items.map((item: unknown): FlowRunItem => {
    const r = asRecord(item);
    const runId = asString(r["run_id"]);
    const startedAt = asString(r["started_at"]);
    if (!FLOW_ID.test(runId) || Number.isNaN(Date.parse(startedAt))) {
      throw protocolError();
    }
    // A status this version does not know is as good as none.
    const status = typeof r["status"] === "string" && RUN_STATUS.has(r["status"]) ? (r["status"] as FlowRunState["status"]) : "unknown";
    return { runId, startedAt, status, ...decisionOf(r["decision"]), ...notesOf(r["notes"]), ...(status === "waiting" ? waitingStepOf(r["waiting_step"]) : {}) };
  });
}

function toSubmitResult(value: unknown): SubmitResult {
  const r = asRecord(value);
  if (r["status"] === "started" && typeof r["run_id"] === "string" && FLOW_ID.test(r["run_id"])) {
    return { status: "started", runId: r["run_id"] };
  }
  if (r["status"] === "open") {
    const fields = fieldErrors(r["fields"]);
    return { status: "open", code: asString(r["code"]), messageKey: asString(r["message_key"]), ...(fields === undefined ? {} : { fields }) };
  }
  // Anything this version does not know may have started something.
  return { status: "unclear", repeatable: r["status"] === "unclear" && r["repeatable"] === true };
}

const ENTRY_STATUS: ReadonlySet<string> = new Set(["open", "unclear", "submitted"]);

function toEntryStates(value: unknown): EntryState[] {
  const items = asRecord(value)["items"];
  if (!Array.isArray(items)) {
    throw protocolError();
  }
  return items.map((item: unknown): EntryState => {
    const r = asRecord(item);
    const status = r["status"];
    const known = typeof status === "string" && (ENTRY_STATUS.has(status) || RUN_STATUS.has(status));
    const runId = r["run_id"];
    const at = r["at"];
    return {
      id: asString(r["id"]),
      own: r["own"] === true,
      status: known ? (status as EntryState["status"]) : "unknown",
      ...(status === "unclear" ? { repeatable: r["repeatable"] === true } : {}),
      ...(typeof runId === "string" && FLOW_ID.test(runId) ? { runId } : {}),
      ...(typeof at === "string" && !Number.isNaN(Date.parse(at)) ? { at } : {}),
      ...decisionOf(r["decision"]),
      ...notesOf(r["notes"]),
      ...(status === "waiting" ? waitingStepOf(r["waiting_step"]) : {}),
    };
  });
}

function toStepSubmitResult(value: unknown): StepSubmitResult {
  const r = asRecord(value);
  return { ...toSubmitResult(r), id: asString(r["id"]), step: asString(r["step"]) };
}

const HANDOVER_STATUS: ReadonlySet<string> = new Set(["open", "unclear", "submitted", "unknown"]);

function toStepHandovers(value: unknown): { handovers?: StepHandoverState[] } {
  if (!Array.isArray(value)) return {};
  return {
    handovers: value.map(asRecord).flatMap((r): StepHandoverState[] => {
      const status = asString(r["status"]);
      // Anything this version does not know may have started something.
      const known = HANDOVER_STATUS.has(status) || RUN_STATUS.has(status) ? (status as StepHandoverState["status"]) : "unclear";
      const mine = r["mine"] === true;
      const runId = r["run_id"];
      return [
        {
          step: asString(r["step"]),
          mine,
          status: known,
          ...(known === "unclear" ? { repeatable: r["repeatable"] === true } : {}),
          // What Flow says about a run is only ever the confirming person's.
          ...(mine && typeof runId === "string" && FLOW_ID.test(runId) ? { runId } : {}),
          ...(mine ? decisionOf(r["decision"]) : {}),
          ...(mine ? notesOf(r["notes"]) : {}),
          ...(mine && known === "waiting" ? waitingStepOf(r["waiting_step"]) : {}),
        },
      ];
    }),
  };
}

function toPersonMark(value: unknown): PersonMark {
  const r = asRecord(value);
  return {
    me: r["me"] === true,
    ...(typeof r["ref"] === "string" ? { ref: r["ref"] } : {}),
    ...(typeof r["name"] === "string" ? { name: r["name"] } : {}),
  };
}

const STEP_KINDS: ReadonlySet<string> = new Set(["assigned", "withdrawn", "changed", "confirmed"]);

function toAssignmentStates(value: unknown): AssignmentState[] {
  const items = asRecord(value)["items"];
  if (!Array.isArray(items)) {
    throw protocolError();
  }
  return items.map((item: unknown): AssignmentState => {
    const r = asRecord(item);
    const steps = r["steps"];
    if (!Array.isArray(steps)) {
      throw protocolError();
    }
    return {
      id: asString(r["id"]),
      ...(r["assignee"] === null ? {} : { assignee: toPersonMark(r["assignee"]) }),
      ...(r["created_by"] === null ? {} : { createdBy: toPersonMark(r["created_by"]) }),
      // A kind this version does not know is left out, not shown as something else.
      steps: steps.map(asRecord).flatMap((step) => {
        const kind = asString(step["kind"]);
        if (!STEP_KINDS.has(kind)) return [];
        const columns = step["columns"];
        return [
          {
            kind: kind as AssignmentStep["kind"],
            at: asString(step["at"]),
            by: toPersonMark(step["by"]),
            ...(step["to"] === undefined ? {} : { to: toPersonMark(step["to"]) }),
            ...(Array.isArray(columns) ? { columns: columns.map(String) } : {}),
          },
        ];
      }),
      ...toStepHandovers(r["handovers"]),
    };
  });
}

function toTaskCompleted(value: unknown): TaskCompleted {
  const r = asRecord(value);
  const taskId = asString(r["task_id"]);
  if (r["completed"] === true) {
    return { completed: true, taskId };
  }
  if (r["completed"] !== false || r["counted"] !== true) {
    throw protocolError();
  }
  const count = (name: "votes" | "quorum"): Partial<Record<"votes" | "quorum", number>> => {
    const n = r[name];
    return typeof n === "number" && Number.isInteger(n) && n >= 0 ? { [name]: n } : {};
  };
  return { completed: false, taskId, counted: true, ...count("votes"), ...count("quorum") };
}

function toFlowRunState(value: unknown): FlowRunState {
  const r = asRecord(value);
  const status = asString(r["status"]);
  const runId = asString(r["run_id"]);
  const state = asString(r["state"]);
  if (!RUN_STATUS.has(status) || !FLOW_ID.test(runId) || !FLOW_ID.test(state)) {
    throw protocolError();
  }
  return {
    runId,
    state,
    status: status as FlowRunState["status"],
    ...decisionOf(r["decision"]),
    ...notesOf(r["notes"]),
    ...(status === "waiting" ? waitingStepOf(r["waiting_step"]) : {}),
  };
}

function deepFreeze<T>(value: T): T {
  if (value !== null && typeof value === "object" && !Object.isFrozen(value)) {
    Object.freeze(value);
    for (const inner of Object.values(value as Record<string, unknown>)) {
      deepFreeze(inner);
    }
  }
  return value;
}

function optionalText(value: unknown): string | undefined {
  return typeof value === "string" ? value : undefined;
}

function toTaskContext(value: unknown): TaskContext {
  const r = asRecord(value);
  const kind = r["kind"];
  const outcomes = r["outcomes"];
  if ((kind !== "approval" && kind !== "form") || !Array.isArray(outcomes) || !outcomes.every((o) => typeof o === "string")) {
    throw protocolError();
  }
  const title = optionalText(r["title"]);
  const dueAt = optionalText(r["due_at"]);
  const form = r["form"];
  return deepFreeze({
    taskId: asString(r["task_id"]),
    runId: asString(r["run_id"]),
    workflow: asString(r["workflow"]),
    kind,
    state: asString(r["state"]),
    outcomes,
    input: r["input"] ?? null,
    ...(title === undefined ? {} : { title }),
    ...(dueAt === undefined ? {} : { dueAt }),
    ...(isPlainObject(form) ? { form: form as JsonObject } : {}),
  });
}

const METRIC_STATUS: readonly string[] = ["geprueft", "ungeprueft", "veraltet"];

function asColumn(value: unknown): DataMetricColumn {
  const r = asRecord(value);
  const name = asString(r["name"]);
  const role = r["role"];
  if (role !== "dimension" && role !== "measure") throw protocolError();
  const unit = r["unit"];
  const aggregate = r["aggregate"];
  return {
    name,
    role,
    ...(typeof unit === "string" ? { unit } : {}),
    ...(typeof aggregate === "string" ? { aggregate } : {}),
  };
}

/** Maps the wire answer of `data.metric`; rows become objects keyed by column name. */
function toMetricResult(value: unknown): DataMetricResult {
  const r = asRecord(value);
  const metric = asRecord(r["metric"]);
  const dataset = asRecord(r["dataset"]);
  const status = metric["status"];
  if (typeof status !== "string" || !METRIC_STATUS.includes(status)) throw protocolError();
  if (!Array.isArray(r["columns"]) || !Array.isArray(r["rows"]) || !Array.isArray(r["notices"])) throw protocolError();
  const columns = r["columns"].map(asColumn);
  const rows = r["rows"].map((row: unknown): Row => {
    if (!Array.isArray(row) || row.length !== columns.length) throw protocolError();
    return Object.fromEntries(columns.map((c, i) => [c.name, row[i] as JsonValue]));
  });
  const evidence = r["evidence_url"];
  return {
    metric: { id: asString(metric["id"]), version: asCount(metric["version"]), title: asString(metric["title"]), status: status as DataMetricStatus },
    dataset: { id: asString(dataset["id"]), version: asCount(dataset["version"]) },
    dataClass: asString(r["data_class"]),
    asOf: asString(r["as_of"]),
    columns,
    rows,
    evidenceUrl: typeof evidence === "string" ? evidence : undefined,
    latestVersion: asCount(r["latest_version"]),
    notices: r["notices"].map(asString),
    exportAllowed: r["export"] === true,
  };
}

function toCapturedPhoto(value: unknown): CapturedPhoto {
  const r = asRecord(value);
  if (r["mime"] !== "image/jpeg") {
    throw protocolError();
  }
  return {
    attachmentId: asString(r["attachment_id"]),
    width: asCount(r["width"]),
    height: asCount(r["height"]),
    bytes: asCount(r["bytes"]),
    mime: "image/jpeg",
  };
}

const FILE_STATES: ReadonlySet<unknown> = new Set<FileStatus>(["pending", "clean", "infected"]);

/** Maps a wire `files.pick` or `files.info` result to {@link StoredFile}. */
function toStoredFile(value: unknown): StoredFile {
  const r = asRecord(value);
  if (!FILE_STATES.has(r["status"])) {
    throw protocolError();
  }
  return {
    attachmentId: asString(r["attachment_id"]),
    name: asString(r["name"]),
    bytes: asCount(r["bytes"]),
    mime: asString(r["mime"]),
    status: r["status"] as FileStatus,
  };
}

const FIELD_STATES: ReadonlySet<unknown> = new Set(["read", "not_read", "unusable"]);
const DOCUMENT_CHECKS: ReadonlySet<unknown> = new Set(["dangerous_goods", "hazardous_waste"]);
const OPINIONS: ReadonlySet<unknown> = new Set(["yes", "no", "unclear"]);

function toFieldReading(value: unknown): DocumentFieldReading {
  const r = asRecord(value);
  const found = r["value"];
  const inText = r["in_text"];
  if (!FIELD_STATES.has(r["status"]) || !isScalar(found) || (inText !== null && typeof inText !== "boolean")) {
    throw protocolError();
  }
  return { status: r["status"] as DocumentFieldReading["status"], value: found, inText };
}

/** Maps a wire `document.read` result to {@link DocumentReading}. */
function toDocumentReading(value: unknown): DocumentReading {
  const r = asRecord(value);
  const { pages, complete } = r;
  const opinions = Object.entries(asRecord(r["opinions"]));
  if (!Array.isArray(pages) || typeof complete !== "boolean" || !opinions.every(([name, said]) => DOCUMENT_CHECKS.has(name) && OPINIONS.has(said))) {
    throw protocolError();
  }
  return {
    pages: pages.map(asString),
    complete,
    fields: Object.fromEntries(Object.entries(asRecord(r["fields"])).map(([name, field]) => [name, toFieldReading(field)])),
    opinions: Object.fromEntries(opinions),
    model: asString(r["model"]),
  };
}

/** Decodes the base64 payload of `media.read` into a JPEG blob. */
/** Value of one base64 character (`A-Z`, `a-z`, `0-9`, `+`, `/`), or -1. */
function sextet(code: number): number {
  if (code >= 65 && code <= 90) return code - 65;
  if (code >= 97 && code <= 122) return code - 71;
  if (code >= 48 && code <= 57) return code + 4;
  if (code === 43) return 62;
  if (code === 47) return 63;
  return -1;
}

/**
 * Decodes standard base64 (with padding). Written out instead of `atob`: the
 * platform's code checks flag `atob` in app bundles as possible obfuscation
 * (and a literal alphabet as a possible secret), and every app vendors this SDK.
 */
export function decodeBase64(text: string): Uint8Array<ArrayBuffer> {
  if (text.length % 4 !== 0 || !/^[A-Za-z0-9+/]*={0,2}$/u.test(text)) {
    throw protocolError();
  }
  const padding = text.endsWith("==") ? 2 : text.endsWith("=") ? 1 : 0;
  const bytes = new Uint8Array((text.length / 4) * 3 - padding);
  let out = 0;
  for (let i = 0; i < text.length; i += 4) {
    let chunk = 0;
    for (let j = 0; j < 4; j += 1) {
      const value = sextet(text.charCodeAt(i + j));
      chunk = (chunk << 6) | (value < 0 ? 0 : value);
    }
    for (const shift of [16, 8, 0]) {
      if (out < bytes.length) {
        bytes[out] = (chunk >> shift) & 0xff;
        out += 1;
      }
    }
  }
  return bytes;
}

function toPhotoBlob(value: unknown): Blob {
  const r = asRecord(value);
  return new Blob([decodeBase64(asString(r["data"]))], { type: "image/jpeg" });
}

function chatParams(request: ChatRequest, stream: boolean): Record<string, unknown> {
  return compact({
    model: request.model,
    messages: request.messages,
    opts: compact({
      temperature: request.temperature,
      max_tokens: request.maxTokens,
      stop: request.stop,
      response_format: request.responseFormat,
    }),
    stream: stream ? true : undefined,
  });
}

function sleep(ms: number, signal: AbortSignal | undefined): Promise<void> {
  return new Promise((resolve, reject) => {
    const onAbort = (): void => {
      clearTimeout(timer);
      reject(new BridgeError(errorPayload(ERROR_CODES.cancelled)));
    };
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

/**
 * Creates a client. Nothing touches the window until the first call, so creating a
 * client at module load is free of side effects.
 */
export function createClient(options: ClientOptions = {}): StudioClient {
  const connection = new Connection(options);
  const defaultTimeout = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  const OPEN_LINK_TIMEOUT_MS = 10 * 60_000;
  /** The shell may ask the person first; each request itself is limited in the bridge. */
  const asking = (o?: CallOptions): CallOptions => ({
    timeoutMs: o?.timeoutMs ?? OPEN_LINK_TIMEOUT_MS,
    ...(o?.signal === undefined ? {} : { signal: o.signal }),
  });
  const llmTimeout = options.llmTimeoutMs ?? DEFAULT_LLM_TIMEOUT_MS;
  // The gateway ends a reading after 125 s at the latest; its answer should still arrive.
  const documentTimeout = Math.max(llmTimeout, 130_000);
  const retry = options.retry ?? NO_RETRY;

  async function call(
    method: string,
    params: Record<string, unknown>,
    callOptions: CallOptions | undefined,
    timeout: number = defaultTimeout,
    onChunk?: (data: unknown) => void,
  ): Promise<unknown> {
    const send = {
      timeoutMs: callOptions?.timeoutMs ?? timeout,
      signal: callOptions?.signal,
      ...(onChunk === undefined ? {} : { onChunk }),
    };
    for (let attempt = 0; ; attempt += 1) {
      try {
        return await connection.send(method, params, send);
      } catch (error) {
        const wait = error instanceof RateLimitedError ? (error.retryAfter ?? 0) * 1000 : undefined;
        // Streaming calls are never retried: chunks already delivered cannot be undone.
        if (wait === undefined || onChunk !== undefined || attempt >= retry.maxRetries || wait > retry.maxDelayMs) {
          throw error;
        }
        await sleep(wait, callOptions?.signal);
      }
    }
  }

  async function callVoid(method: string, params: Record<string, unknown>, o?: CallOptions): Promise<void> {
    await call(method, params, o);
  }

  return {
    data: {
      async call<T>(connector: string, tool: string, args: JsonObject = {}, o?: CallOptions): Promise<T> {
        return (await call("data.call", { connector, tool, args }, o)) as T;
      },
      async view<T>(name: string, params: JsonObject = {}, o?: CallOptions): Promise<T> {
        return (await call("data.view", { view: name, params }, o)) as T;
      },
      async metric(request: DataMetricRequest, o?: CallOptions): Promise<DataMetricResult> {
        const params = {
          metric: { id: request.metric.id, version: request.metric.version },
          dimensions: [...(request.dimensions ?? [])],
          filters: (request.filters ?? []).map((f) => ({ ...f })),
        };
        return toMetricResult(await call("data.metric", params, o));
      },
    },
    llm: {
      async chat(request: ChatRequest, o?: CallOptions): Promise<ChatResult> {
        return toChatResult(await call("llm.chat", chatParams(request, false), o, llmTimeout));
      },
      stream(request: ChatRequest, o?: CallOptions): ChatStream {
        return new ChatStream((push, signal) => {
          const merged = o?.signal === undefined ? signal : AbortSignal.any([signal, o.signal]);
          return call(
            "llm.chat",
            chatParams(request, true),
            { ...(o?.timeoutMs === undefined ? {} : { timeoutMs: o.timeoutMs }), signal: merged },
            llmTimeout,
            (data) => {
              const delta = toChatDelta(data);
              if (delta !== undefined) {
                push(delta);
              }
            },
          ).then(toChatResult);
        });
      },
    },
    store: {
      async query<R extends Row>(table: string, q: StoreQueryOptions = {}, o?: CallOptions): Promise<StoreQueryResult<R>> {
        const r = asRecord(
          await call(
            "store.query",
            compact({ table, where: q.where, order_by: q.orderBy, newest_first: q.newestFirst === true ? true : undefined, limit: q.limit, page_token: q.pageToken }),
            o,
          ),
        );
        const rows = r["rows"];
        const next = r["next_page_token"];
        if (!Array.isArray(rows) || !rows.every(isPlainObject) || (next !== null && typeof next !== "string")) {
          throw protocolError();
        }
        return { rows: rows as R[], nextPageToken: next };
      },
      async aggregate(
        table: string,
        queries: readonly StoreAggregateQuery[],
        options: { readonly timeZone?: string } = {},
        o?: CallOptions,
      ): Promise<readonly StoreAggregateResult[]> {
        const r = asRecord(
          await call(
            "store.aggregate",
            compact({
              table,
              time_zone: options.timeZone,
              // What this version does not know goes along, so that the bridge refuses it
              // instead of a figure that silently leaves a part of the question out.
              queries: queries.map(({ groupBy, ...query }) =>
                compact({ ...query, ...(groupBy === undefined ? {} : { group_by: groupBy.map((g) => compact({ ...g })) }) }),
              ),
            }),
            o,
          ),
        );
        const results = r["results"];
        if (!Array.isArray(results) || results.length !== queries.length) {
          throw protocolError();
        }
        return results.map(toAggregateResult);
      },
      async insert(table: string, rows: Row | readonly Row[], o?: CallOptions & { readonly process?: InsertProcess }): Promise<StoreInsertResult> {
        const list: readonly Row[] = Array.isArray(rows) ? rows : [rows as Row];
        const process = o?.process;
        const r = asRecord(await call("store.insert", compact({ table, rows: list, process }), process === undefined ? o : asking(o)));
        const ids = r["ids"];
        if (!Array.isArray(ids) || !ids.every((id) => typeof id === "string")) {
          throw protocolError();
        }
        // Only the shell's offline queue answers `queued: true` (contract C2).
        if (r["queued"] === true) return { ids, queued: true };
        return r["process"] === undefined ? { ids } : { ids, process: toSubmitResult(r["process"]) };
      },
      async update(table: string, where: Where, set: Row, o?: CallOptions): Promise<StoreCountResult> {
        const r = asRecord(await call("store.update", { table, where, set }, asking(o)));
        const handovers = r["handovers"];
        return Array.isArray(handovers) ? { count: asCount(r["count"]), handovers: handovers.map(toStepSubmitResult) } : { count: asCount(r["count"]) };
      },
      async delete(table: string, where: Where, o?: CallOptions): Promise<StoreCountResult> {
        const r = asRecord(await call("store.delete", { table, where }, asking(o)));
        return { count: asCount(r["count"]) };
      },
      async assign(table: string, id: string, assignee: string | null, o?: CallOptions): Promise<StoreCountResult> {
        const r = asRecord(await call("store.assign", { table, id, assignee }, asking(o)));
        return { count: asCount(r["count"]) };
      },
      async assignees(table: string, search?: string, o?: CallOptions): Promise<{ readonly people: readonly Assignee[]; readonly more: boolean }> {
        const r = asRecord(await call("store.assignees", compact({ table, search: search === "" ? undefined : search }), o));
        const people = r["people"];
        if (!Array.isArray(people)) {
          throw protocolError();
        }
        return { people: people.map(asRecord).map((p) => ({ ref: asString(p["ref"]), name: asString(p["name"]) })), more: r["more"] === true };
      },
      async assignments(table: string, ids: readonly string[], o?: CallOptions): Promise<AssignmentState[]> {
        return ids.length === 0 ? [] : toAssignmentStates(await call("store.assignments", { table, ids }, o));
      },
    },
    export: {
      // The overloads only narrow the result type; one implementation serves both.
      create: (async (request: ExportRequest, o?: CallOptions): Promise<ExportResult> => {
        const r = asRecord(
          await call(
            "export.create",
            "layout" in request
              ? compact({
                  format: request.format,
                  layout: request.layout,
                  title: request.title,
                  sections: request.sections,
                  attachments: request.attachments,
                  filename: request.filename,
                  attach: request.attach === true ? true : undefined,
                })
              : compact({
                  format: request.format,
                  rows: request.rows,
                  table: request.table,
                  where: "where" in request ? request.where : undefined,
                  columns: request.columns,
                  filename: request.filename,
                  meta: request.meta,
                  csv: request.csv,
                  attach: request.attach === true ? true : undefined,
                }),
            o,
          ),
        );
        const format = asString(r["format"]);
        if (!EXPORT_FORMATS.has(format)) {
          throw protocolError();
        }
        const replaced = typeof r["replaced"] === "number" && r["replaced"] > 0 ? asCount(r["replaced"]) : undefined;
        const result = { filename: asString(r["filename"]), format: format as ExportFormat, size: asCount(r["size"]), ...(replaced === undefined ? {} : { replaced }) };
        if (request.attach !== true) {
          return result;
        }
        // An attachable export must come back with its id; anything else is a broken shell.
        return { ...result, exportId: asExportId(r["export_id"]) };
      }) as StudioClient["export"]["create"],
    },
    egress: {
      async send(channel: EgressChannel, target: string, payload: MailPayload | JsonObject, o?: CallOptions): Promise<EgressResult> {
        const r = asRecord(await call("egress.send", { channel, target, payload }, asking(o)));
        return {
          delivered: r["delivered"] === true,
          ...(typeof r["recipients"] === "number" ? { recipients: r["recipients"] } : {}),
          ...(typeof r["status"] === "number" ? { status: r["status"] } : {}),
        };
      },
    },
    flow: {
      async start(target: string, input?: JsonObject, o?: CallOptions): Promise<FlowResult> {
        return toFlowResult(await call("egress.send", { channel: "flow", target, payload: input ?? {} }, asking(o)));
      },
      async signal(target: string, correlation: string, payload?: JsonObject, o?: CallOptions): Promise<FlowResult> {
        return toFlowResult(await call("egress.send", { channel: "flow", target, payload: { correlation, payload: payload ?? {} } }, asking(o)));
      },
      async run(target: string, runId: string, o?: CallOptions): Promise<FlowRunState> {
        return toFlowRunState(await call("flow.run", { target, run_id: runId }, o));
      },
      async runs(target: string, o?: CallOptions): Promise<FlowRunItem[]> {
        return toFlowRunItems(await call("flow.runs", { target }, o));
      },
      async submit(table: string, id: string, process: ProcessRequest, o?: CallOptions): Promise<SubmitResult> {
        return toSubmitResult(await call("flow.submit", compact({ table, id, target: process.target, fields: process.fields, link: process.link }), asking(o)));
      },
      async submitStep(table: string, id: string, step: string, o?: CallOptions): Promise<SubmitResult> {
        return toSubmitResult(await call("flow.submit", { table, id, step }, asking(o)));
      },
      async entries(table: string, ids: readonly string[], target: string, o?: CallOptions): Promise<EntryState[]> {
        return ids.length === 0 ? [] : toEntryStates(await call("flow.entries", { table, ids, target }, o));
      },
    },
    task: {
      async context(o?: CallOptions): Promise<TaskContext> {
        return toTaskContext(await call("task.context", {}, o));
      },
      async complete(completion: TaskCompletion, o?: CallOptions): Promise<TaskCompleted> {
        return toTaskCompleted(await call("task.complete", compact({ decision: completion.decision, fields: completion.fields }), asking(o)));
      },
    },
    media: {
      async capturePhoto(o?: CapturePhotoOptions): Promise<CapturedPhoto> {
        // The person takes the photo in a dialog; allow as much time as for a link.
        const options: CallOptions = {
          timeoutMs: o?.timeoutMs ?? OPEN_LINK_TIMEOUT_MS,
          ...(o?.signal === undefined ? {} : { signal: o.signal }),
        };
        return toCapturedPhoto(await call("media.capture", compact({ max_edge: o?.maxEdge }), options));
      },
      async captureDocument(o?: CaptureDocumentOptions): Promise<CapturedDocument> {
        const options: CallOptions = {
          timeoutMs: o?.timeoutMs ?? OPEN_LINK_TIMEOUT_MS,
          ...(o?.signal === undefined ? {} : { signal: o.signal }),
        };
        const r = asRecord(await call("media.document", compact({ max_edge: o?.maxEdge, max_pages: o?.maxPages }), options));
        if (!Array.isArray(r["pages"]) || r["pages"].length === 0) {
          throw protocolError();
        }
        return { pages: r["pages"].map(toCapturedPhoto) };
      },
      async read(attachmentId: string, o?: CallOptions): Promise<Blob> {
        return toPhotoBlob(await call("media.read", { attachment_id: attachmentId }, o));
      },
      async listen(o?: ListenOptions): Promise<SpokenText> {
        // The person speaks in a dialog; allow as much time as for a photo.
        const options: CallOptions = {
          timeoutMs: o?.timeoutMs ?? OPEN_LINK_TIMEOUT_MS,
          ...(o?.signal === undefined ? {} : { signal: o.signal }),
        };
        const r = asRecord(await call("media.listen", compact({ language: o?.language, max_seconds: o?.maxSeconds }), options));
        return { text: asString(r["text"]), language: asString(r["language"]) };
      },
    },
    files: {
      async pick(o?: PickFileOptions): Promise<StoredFile> {
        // The person chooses and uploads in a dialog; allow as much time as for a photo.
        const options: CallOptions = {
          timeoutMs: o?.timeoutMs ?? OPEN_LINK_TIMEOUT_MS,
          ...(o?.signal === undefined ? {} : { signal: o.signal }),
        };
        return toStoredFile(await call("files.pick", compact({ accept: o?.accept }), options));
      },
      async info(attachmentId: string, o?: CallOptions): Promise<StoredFile> {
        return toStoredFile(await call("files.info", { attachment_id: attachmentId }, o));
      },
      async open(attachmentId: string, o?: CallOptions): Promise<OpenedFile> {
        const r = asRecord(await call("files.open", { attachment_id: attachmentId }, o));
        return { name: asString(r["name"]), bytes: asCount(r["bytes"]), mime: asString(r["mime"]) };
      },
    },
    documents: {
      async read(request: DocumentReadRequest, o?: CallOptions): Promise<DocumentReading> {
        const params = {
          model: request.model,
          ...(request.text === undefined ? { attachments: request.pages } : { text: request.text }),
          fields: request.fields.map((f) => compact({ name: f.name, label: f.label, type: f.type, options: f.options, hint: f.hint })),
          ...(request.checks === undefined ? {} : { checks: request.checks }),
        };
        return toDocumentReading(await call("document.read", params, o, documentTimeout));
      },
    },
    ui: {
      copy: (text: string, o?: CallOptions) => callVoid("ui.copy", { text }, o),
      notify: (request: NotifyRequest | string, o?: CallOptions) => {
        const n = typeof request === "string" ? { message: request } : request;
        return callVoid("ui.notify", { message: n.message, level: n.level ?? "info" }, o);
      },
      setTitle: (title: string, o?: CallOptions) => callVoid("ui.setTitle", { title }, o),
      navigate: (innerPath: string, o?: CallOptions) => callVoid("ui.navigate", { path: innerPath }, o),
      async openLink(url: string, o?: OpenLinkOptions): Promise<boolean> {
        // The user decides in a dialog; allow more time than for ordinary calls.
        const options: CallOptions = { timeoutMs: o?.timeoutMs ?? OPEN_LINK_TIMEOUT_MS, ...(o?.signal === undefined ? {} : { signal: o.signal }) };
        const r = asRecord(await call("ui.openLink", compact({ url, reason: o?.reason }), options));
        if (typeof r["opened"] !== "boolean") {
          throw protocolError();
        }
        return r["opened"];
      },
      async speak(text: string, o?: SpeakOptions): Promise<SpeakResult> {
        const r = asRecord(await call("ui.speak", compact({ text, language: o?.language }), o));
        if (typeof r["spoken"] !== "boolean") {
          throw protocolError();
        }
        return { spoken: r["spoken"] };
      },
    },
    user: {
      async me(o?: CallOptions): Promise<UserInfo> {
        const r = asRecord(await call("user.me", {}, o));
        return { displayName: asString(r["display_name"]), locale: asString(r["locale"]) };
      },
    },
    app: {
      async info(o?: CallOptions): Promise<AppInfo> {
        const r = asRecord(await call("app.info", {}, o));
        const status = r["status"];
        if (status !== "draft" && status !== "team" && status !== "reviewed") {
          throw protocolError();
        }
        return { slug: asString(r["slug"]), name: asString(r["name"]), version: asString(r["version"]), status, ...(typeof r["speech"] === "boolean" ? { speech: r["speech"] } : {}), ...(typeof r["assignments"] === "boolean" ? { assignments: r["assignments"] } : {}), ...(Array.isArray(r["image_models"]) ? { imageModels: r["image_models"].map(asString) } : {}), ...(isPlainObject(r["tables"]) ? { tables: Object.fromEntries(Object.entries(r["tables"]).map(([name, rights]) => [name, Array.isArray(rights) ? rights.map(asString) : []])) } : {}) };
      },
    },
    on: (event, handler) => connection.on(event, handler),
    close: () => {
      connection.close();
    },
  };
}
