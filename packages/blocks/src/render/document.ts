/**
 * Document block (ADR-0103): photograph a document, choose a PDF or dictate a
 * sentence, have a model fill in the fields, compare, correct, save.
 *
 * Nothing is saved before the person says so. A value the model did not read is
 * an empty field with a note, never a guess; a value that the copied text does
 * not hold is marked. The checks and the customer's limits run here, on the
 * copied text and on what stands in the fields right now, so a correction changes it at
 * once. Saving adds a new row and changes none.
 *
 * With `process` the entry goes on to papaia Flow in the same step, with the
 * rules of a form (ADR-0104). The page asks the shell's dialog first, because
 * a model has read: whoever declines has saved and sent nothing.
 */
import type { CapturedPhoto, DocumentFieldReading, DocumentFieldRequest, DocumentFieldType, DocumentReading, Row, SubmitResult } from "@papaia-studio/sdk";
import { Component, createRef, type ComponentChild } from "preact";

import type { CheckArticle, CheckResult, CheckSign, CheckState } from "../checks/engine.js";
import { wasteCode } from "../checks/hazardous-waste.js";
import { CHECKS } from "../checks/index.js";
import { judge, type LimitGap, type LimitResult, type LimitValue } from "../checks/limits.js";
import { judgeRoutes, type RouteCheck, type RoutesResult } from "../checks/routes.js";
import type { Column, DocumentBlock, DocumentCheck, DocumentCheckKind, DocumentField, LimitRule, RouteLimit, StatusTone } from "../types.js";
import { isUnanswered, outcomeText, processRequest, refusedOutcome } from "./entries.js";
import { html, tableByName, uid, type Env } from "./env.js";
import { errorKey, isKilled, type Value } from "./format.js";
import { localeTag, type MessageKey, type Translate } from "./i18n.js";
import { columnInput, parseDraft, toDraft, type Draft } from "./inputs.js";
import { candidates, suggest, type Candidate } from "./lookup.js";
import { MicMark, ToneMark } from "./marks.js";
import { problemText } from "./workflow.js";

export const DEFAULT_PAGES = 4;
/** Pause after the last key before changed results are said, in milliseconds. */
const SAY_AFTER = 800;
/** Longest text that is read at once, as in the gateway. */
export const MAX_TEXT = 12_000;
/** Rows of the customer's list read at most, in pages of a thousand. */
const LIST_PAGES = 10;
const LIST_PAGE = 1000;

interface BoundField {
  readonly field: DocumentField;
  readonly column: Column;
  readonly label: string;
}

/** The rows a field is matched against (ADR-0114). */
interface LookupList {
  readonly status: "loading" | "ready" | "failed";
  readonly rows: readonly Readonly<Record<string, unknown>>[];
  /** The source has more rows than were read: not every row can be suggested. */
  readonly cut: boolean;
}

interface Articles {
  readonly rows: readonly CheckArticle[];
  readonly missing: boolean;
}

/** One result, for the line above the fields, the box below them and the note at the button. */
interface Finding {
  readonly name: string;
  readonly state: string;
  readonly tone: StatusTone;
  /** Nobody should save without knowing it. */
  readonly heed: boolean;
  readonly title: string;
  readonly text: string;
  readonly lines: readonly string[];
  readonly advice: string;
}

/** One entry on its way, with the key the platform recognises it by. */
interface Attempt {
  readonly key: string;
  readonly values: Row;
}

interface State {
  readonly phase: "start" | "reading" | "review";
  readonly pages: readonly CapturedPhoto[];
  /** The dictated or typed text; kept while the person checks the fields. */
  readonly words: string;
  readonly dictating: boolean;
  /** Object URLs of the pages; `null` when a page cannot be shown. */
  readonly images: readonly (string | null | undefined)[];
  readonly shown: number;
  readonly large: boolean;
  readonly reading: DocumentReading | undefined;
  readonly articles: Articles;
  readonly drafts: Readonly<Record<string, Draft>>;
  /** Rows to match against, by the source they come from. */
  readonly lists: Readonly<Record<string, LookupList>>;
  /** The row the person picked for a field that is looked up, by column. Nothing is picked for them. */
  readonly chosen: Readonly<Record<string, Candidate>>;
  /** Fields the person has changed: the notes about the reading no longer apply. */
  readonly touched: Readonly<Record<string, true>>;
  readonly errors: Readonly<Record<string, MessageKey>>;
  readonly saving: boolean;
  readonly failure: MessageKey | undefined;
  /** Why the document or the text was not read: said where the fields begin, instead of a plain "fill in". */
  readonly unread: MessageKey | undefined;
  /** What became of a hand-over that did not go all the way. */
  readonly notice: string;
  /** What the process says about single fields of the saved entry. */
  readonly problems: Readonly<Record<string, string>>;
  /** An entry sent without an answer: it is sent again as it is, or given up. */
  readonly unknown: Attempt | undefined;
  /** A saved entry that is not handed over yet and can be, from here. */
  readonly waiting: { readonly id: string; readonly check: boolean } | undefined;
  readonly success: string;
  /** False once the platform said that the model of the block reads no images. */
  readonly canRead: boolean;
}

const EMPTY: Pick<State, "phase" | "pages" | "words" | "dictating" | "images" | "shown" | "large" | "reading" | "articles" | "drafts" | "lists" | "chosen" | "touched" | "errors" | "saving" | "failure" | "unread" | "notice" | "problems" | "unknown" | "waiting"> = {
  phase: "start",
  pages: [],
  words: "",
  dictating: false,
  images: [],
  shown: 0,
  large: false,
  reading: undefined,
  articles: { rows: [], missing: false },
  drafts: {},
  lists: {},
  chosen: {},
  touched: {},
  errors: {},
  saving: false,
  failure: undefined,
  unread: undefined,
  notice: "",
  problems: {},
  unknown: undefined,
  waiting: undefined,
};

const PARSE_ERRORS = { missing: "form.missing", number: "form.number", integer: "form.integer" } as const;

/**
 * Why a reading failed, in one short sentence that ends with what to do. The
 * data class of the app is above what the model may receive: that is no
 * fault of the person, and "not allowed to do this" would not tell them so.
 */
export function readFailure(error: unknown): MessageKey {
  const code = typeof error === "object" && error !== null && "code" in error ? error.code : undefined;
  return code === "data_class" ? "document.class_refused" : errorKey(error, "document.failed");
}

/** Notes about a value nobody has confirmed yet: no limit is decided on it, and a button confirms it. */
const UNCONFIRMED: ReadonlySet<MessageKey | undefined> = new Set<MessageKey>(["document.not_in_text", "document.not_checkable"]);

/** `none` is no green light: it gets the neutral mark. */
const TONES: Readonly<Record<CheckState, StatusTone>> = { found: "bad", possible: "warn", none: "neutral", unreadable: "warn" };
const LIMIT_TONES: Readonly<Record<LimitResult["state"], StatusTone>> = { good: "good", warn: "warn", bad: "bad", undecided: "neutral" };

/** Yes/no is asked in words: an empty box would look like a "no" that nobody read. */
function askedAs(column: Column, t: Translate): Column {
  return column.type === "boolean" ? { ...column, type: "choice", options: [t("value.yes"), t("value.no")] } : column;
}

/** A list cell as text; a list holds texts and numbers. */
function cell(value: unknown): string {
  return typeof value === "string" || typeof value === "number" ? String(value) : "";
}

/** The number behind a sign, where its words do not already say it. */
function codeText({ rule, code }: CheckSign, t: Translate): string {
  if (code === undefined || rule === "un_number" || rule === "waste_code") return "";
  return ` (${code.length === 6 ? wasteCode(code) : t("check.un", { code })})`;
}

export function signText(kind: DocumentCheckKind, sign: CheckSign, t: Translate): string {
  if (sign.rule === "model") return t(sign.text === "yes" ? `check.${kind}.model_yes` : `check.${kind}.model_unclear`);
  const rule = sign.rule === "declaration" || sign.rule === "open_question" ? (`check.${kind}.${sign.rule}` as const) : (`check.rule.${sign.rule}` as const);
  const place = sign.field !== undefined ? t("check.in_field", { field: sign.field }) : sign.page !== undefined ? t("check.on_page", { page: sign.page }) : "";
  return `${t(rule)}${codeText(sign, t)}: ${t("check.quote", { text: sign.text })}${place === "" ? "" : ` (${place})`}`;
}

export class DocumentReader extends Component<{ readonly block: DocumentBlock; readonly env: Env }, State> {
  private readonly prefix = uid("document");
  private readonly reviewRef = createRef<HTMLElement>();
  private readonly formRef = createRef<HTMLFormElement>();
  private readonly rootRef = createRef<HTMLElement>();
  private abort: AbortController | undefined;
  private mounted = false;
  /** Counts documents: an answer that belongs to an earlier one is dropped. */
  private generation = 0;
  private found: { readonly from: readonly unknown[]; readonly all: readonly Finding[] } | undefined;
  /** Results a screen reader has been told. */
  private said: readonly string[] = [];
  /** The saved entry whose content the process refused; the next "save" corrects it. */
  private correcting: string | undefined;
  private sayTimer: ReturnType<typeof setTimeout> | undefined;

  override state: State = { ...EMPTY, success: "", canRead: true };

  override componentDidMount(): void {
    this.mounted = true;
    void this.askForModel();
  }

  override componentDidUpdate(previous: { readonly block: DocumentBlock }, before: State): void {
    if (this.state.phase === "review" && before.phase === "review" && before.drafts !== this.state.drafts) {
      this.stopSaying();
      this.sayTimer = setTimeout(this.sayFindings, SAY_AFTER);
    }
    if (previous.block.model !== this.props.block.model) void this.askForModel();
    if (previous.block.table !== this.props.block.table) this.reset();
  }

  override componentWillUnmount(): void {
    this.mounted = false;
    this.reset();
  }

  /** Whether the model reads images, so that nobody photographs three pages in vain. */
  private async askForModel(): Promise<void> {
    const { block, env } = this.props;
    try {
      const { imageModels } = await env.hub.client.app.info();
      if (this.mounted) this.setState({ canRead: imageModels === undefined || imageModels.includes(block.model) });
    } catch {
      // Not known: the reading itself will say it.
    }
  }

  private reset(success = ""): void {
    this.generation += 1;
    this.correcting = undefined;
    this.stopSaying();
    this.abort?.abort();
    this.abort = undefined;
    for (const url of this.state.images) if (typeof url === "string") URL.revokeObjectURL(url);
    if (this.mounted) this.setState({ ...EMPTY, success });
  }

  private fields(): BoundField[] {
    const table = tableByName(this.props.env.screens, this.props.block.table);
    return this.props.block.fields.flatMap((field) => {
      const column = table?.columns.find((c) => c.name === field.column);
      return column === undefined ? [] : [{ field, column, label: field.label ?? column.label ?? column.name }];
    });
  }

  private fieldId(column: string): string {
    return `${this.prefix}-${column}`;
  }

  // ---------------------------------------------------------------- reading
  private readonly start = async (): Promise<void> => {
    const { block, env } = this.props;
    if (this.state.phase === "reading" || env.isKilled) return;
    this.setState({ failure: undefined, success: "" });
    const generation = this.generation;
    let pages: readonly CapturedPhoto[];
    try {
      ({ pages } = await env.hub.client.media.captureDocument({ maxPages: block.maxPages ?? DEFAULT_PAGES }));
    } catch (error) {
      const code = typeof error === "object" && error !== null && "code" in error ? error.code : undefined;
      if (code === "media_cancelled" || code === "cancelled" || generation !== this.generation) return;
      this.fail(error);
      return;
    }
    if (generation !== this.generation) return;
    this.reset();
    this.setState({ pages, images: pages.map(() => undefined), success: "" });
    await this.read({ pages });
  };

  private readonly startText = async (event: Event): Promise<void> => {
    event.preventDefault();
    const words = this.state.words.trim();
    if (this.state.phase !== "start" || this.state.dictating || this.props.env.isKilled) return;
    if (words === "") {
      this.setState({ failure: "document.text_missing" });
      this.focusWords();
      return;
    }
    this.reset();
    this.setState({ words });
    await this.read({ words });
  };

  private focusWords(): void {
    this.rootRef.current?.querySelector<HTMLElement>(`#${this.prefix}-words`)?.focus();
  }

  /** What was said is added to the text; nothing is read before the person asks for it. */
  private readonly dictate = async (): Promise<void> => {
    const { env } = this.props;
    if (this.state.dictating || env.isKilled) return;
    this.setState({ dictating: true, failure: undefined, success: "" });
    const heard = await env.voice.listen();
    if (!this.mounted) return;
    this.setState({ dictating: false });
    if (heard.status === "nothing") return;
    if (heard.status === "failed") {
      this.setState({ failure: heard.error });
      if (!this.props.env.voice.canListen) this.focusWords();
      return;
    }
    const before = this.state.words.trimEnd();
    const words = before === "" ? heard.text : `${before} ${heard.text}`;
    if (words.length > MAX_TEXT) {
      this.setState({ failure: "document.text_too_long" });
      return;
    }
    this.setState({ words });
    env.announce(env.t("form.dictated", { field: env.t("document.words") }));
    this.focusWords();
  };

  private async read({ pages = [], words }: { readonly pages?: readonly CapturedPhoto[]; readonly words?: string }): Promise<void> {
    const { block, env } = this.props;
    const generation = this.generation;
    const abort = new AbortController();
    this.abort = abort;
    this.setState({ phase: "reading", failure: undefined });
    env.announce(env.t(words === undefined ? "document.reading" : "document.reading_text"));
    void this.loadImages(pages, generation);
    const articles = this.loadArticles();
    let reading: DocumentReading | undefined;
    let failure: MessageKey | undefined;
    try {
      reading = await env.hub.client.documents.read(
        {
          model: block.model,
          ...(words === undefined ? { pages: pages.map((p) => p.attachmentId) } : { text: words }),
          fields: this.requests(),
          ...(block.checks === undefined ? {} : { checks: block.checks.map((c) => c.kind) }),
        },
        { signal: abort.signal },
      );
    } catch (error) {
      if (generation !== this.generation) return;
      if (isKilled(error)) env.killed();
      failure = abort.signal.aborted ? undefined : readFailure(error);
    }
    const list = await articles;
    if (generation !== this.generation) return;
    this.review(reading, list, failure);
  }

  /** Opens the fields: filled from a reading, or empty when there is none. */
  private review(reading: DocumentReading | undefined, articles: Articles, failure: MessageKey | undefined): void {
    const drafts = Object.fromEntries(this.fields().map(({ column }) => [column.name, this.draftOf(column, reading?.fields[column.name])]));
    this.abort = undefined;
    void this.loadLists(this.generation);
    // "The fields are being filled in" is over; it must not stay behind in the live region.
    this.props.env.announce("");
    this.setState({ phase: "review", reading, articles, drafts, touched: {}, errors: {}, failure: undefined, unread: failure }, () => {
      // The sentence that gets the focus is read anyway; the results are said once after it.
      this.reviewRef.current?.focus();
      this.said = [];
      this.sayFindings();
    });
  }

  private leadKey(reading: DocumentReading | undefined): MessageKey {
    if (reading === undefined) return this.state.unread ?? "document.fill_in";
    return this.state.words === "" ? "document.compare" : "document.compare_text";
  }

  private readonly byHand = async (): Promise<void> => {
    if (this.props.env.isKilled) return;
    this.reset();
    const generation = this.generation;
    const articles = await this.loadArticles();
    if (generation === this.generation) this.review(undefined, articles, undefined);
  };

  private requests(): DocumentFieldRequest[] {
    return this.fields().flatMap(({ field, column, label }) =>
      column.type === "photo" || column.type === "file"
        ? []
        : [{ name: column.name, label, type: column.type satisfies DocumentFieldType, ...(column.type === "choice" ? { options: column.options ?? [] } : {}), ...(field.hint === undefined || field.hint === "" ? {} : { hint: field.hint }) }],
    );
  }

  private draftOf(column: Column, read: DocumentFieldReading | undefined): Draft {
    const { env } = this.props;
    if (read?.status !== "read" || read.value === null) return "";
    if (column.type === "boolean") return env.t(read.value === true ? "value.yes" : "value.no");
    // The model names a time as printed: it is the local one, as the input shows it.
    if (column.type === "datetime") return String(read.value).slice(0, 16);
    return toDraft(column, read.value, env.locale);
  }

  private async loadImages(pages: readonly CapturedPhoto[], generation: number): Promise<void> {
    const { env } = this.props;
    for (const [index, page] of pages.entries()) {
      let url: string | null = null;
      try {
        const blob = await env.hub.client.media.read(page.attachmentId);
        if (blob.size > 0) url = URL.createObjectURL(blob);
      } catch {
        // The page is stored; only its picture is missing here, and the block says so.
      }
      if (generation !== this.generation) {
        if (url !== null) URL.revokeObjectURL(url);
        return;
      }
      this.setState((state) => ({ images: state.images.map((old, i) => (i === index ? url : old)) }));
    }
  }

  /** The customer's list. A list that is only partly known must not look complete. */
  private async loadArticles(): Promise<Articles> {
    const { block, env } = this.props;
    const list = block.checks?.find((c) => c.articles !== undefined)?.articles;
    if (list === undefined) return { rows: [], missing: false };
    const rows: CheckArticle[] = [];
    try {
      let pageToken: string | undefined;
      for (let page = 0; page < LIST_PAGES; page += 1) {
        const found = await env.hub.client.store.query(list.table, { limit: LIST_PAGE, ...(pageToken === undefined ? {} : { pageToken }) });
        for (const row of found.rows) rows.push({ article: cell(row[list.articleColumn]), un: cell(row[list.unColumn]) });
        if (found.nextPageToken === null) return { rows, missing: false };
        pageToken = found.nextPageToken;
      }
    } catch (error) {
      if (isKilled(error)) env.killed();
    }
    return { rows, missing: true };
  }

  /**
   * The rows of every source a field is matched against, read as the person.
   * They stay on this page; the model never sees them.
   */
  private async loadLists(generation: number): Promise<void> {
    const { env } = this.props;
    const ids = [...new Set(this.fields().flatMap(({ field }) => (field.lookup === undefined ? [] : [field.lookup.source])))];
    if (ids.length === 0) return;
    this.setState({ lists: Object.fromEntries(ids.map((id) => [id, { status: "loading", rows: [], cut: false }])) });
    await Promise.all(
      ids.map(async (id) => {
        let list: LookupList;
        try {
          const loaded = await env.hub.load(id);
          list = { status: "ready", rows: loaded.rows, cut: loaded.cut };
        } catch (error) {
          if (isKilled(error)) env.killed();
          list = { status: "failed", rows: [], cut: false };
        }
        if (generation === this.generation && this.mounted) this.setState((state) => ({ lists: { ...state.lists, [id]: list } }));
      }),
    );
  }

  /** The key another field puts into `column`, once the person picked its row. */
  private keyIn(column: string): string | undefined {
    const owner = this.fields().find(({ field }) => field.lookup?.keyColumn === column);
    return owner === undefined ? undefined : this.state.chosen[owner.column.name]?.key;
  }

  /** Rows of the list of a field, narrowed by the row picked in the field it depends on. */
  private candidatesOf(field: DocumentField): Candidate[] {
    const { lookup } = field;
    if (lookup === undefined) return [];
    const rows = this.state.lists[lookup.source]?.rows ?? [];
    const parent = lookup.within === undefined ? undefined : this.keyIn(lookup.within.column);
    return candidates(rows, lookup.labelField, lookup.keyField, lookup.within === undefined || parent === undefined ? undefined : { field: lookup.within.field, value: parent });
  }

  /** The person picks a row: the field shows its label. Rows that depended on another pick are given up. */
  private choose(column: string, candidate: Candidate | undefined): void {
    const keyColumn = this.fields().find((f) => f.column.name === column)?.field.lookup?.keyColumn;
    const dependent = this.fields().filter(({ field }) => keyColumn !== undefined && field.lookup?.within?.column === keyColumn).map((f) => f.column.name);
    this.setState((state) => {
      const chosen: Record<string, Candidate> = Object.fromEntries(Object.entries(state.chosen).filter(([key]) => key !== column && !dependent.includes(key)));
      if (candidate !== undefined) chosen[column] = candidate;
      return {
        chosen,
        drafts: candidate === undefined ? state.drafts : { ...state.drafts, [column]: candidate.label },
        touched: { ...state.touched, [column]: true },
        errors: Object.fromEntries(Object.entries(state.errors).filter(([key]) => key !== column)),
      };
    });
  }

  /** Fields with words that nobody matched to a row. */
  private unmatched(): BoundField[] {
    return this.fields().filter(({ field, column }) => field.lookup !== undefined && this.state.chosen[column.name] === undefined && String(this.state.drafts[column.name] ?? "").trim() !== "");
  }

  private fail(error: unknown): void {
    const { env } = this.props;
    if (isKilled(error)) env.killed();
    this.setState({ failure: errorKey(error, "document.failed") });
  }

  // ----------------------------------------------------------------- saving
  private check(check: DocumentCheck): CheckResult {
    const { reading, articles, drafts } = this.state;
    return CHECKS[check.kind]({
      pages: reading?.pages ?? [],
      complete: reading?.complete ?? false,
      fields: this.fields().map(({ column, label }) => ({ label, value: String(drafts[column.name] ?? "") })),
      opinion: reading?.opinions[check.kind],
      ...(check.articles === undefined ? {} : { articles: articles.rows, articlesMissing: articles.missing }),
    });
  }

  /** What stands in the fields right now, for limits and routes. A value that does not fit its field counts as missing. */
  private limitValues(): Record<string, LimitValue> {
    const { row, errors } = this.row();
    const values: Record<string, LimitValue> = {};
    for (const { field, column } of this.fields()) {
      const unit = field.unitColumn === undefined ? undefined : row[field.unitColumn];
      const unsure = [column.name, field.unitColumn].some((name) => name !== undefined && UNCONFIRMED.has(this.noteOf(name)));
      values[column.name] = { value: column.name in errors ? null : row[column.name], ...(typeof unit === "string" ? { unit } : {}), ...(unsure ? { unsure } : {}) };
    }
    return values;
  }

  /** The customer's limits on what stands in the fields right now. */
  private judged(): LimitResult | undefined {
    const { limits } = this.props.block;
    return limits === undefined ? undefined : judge(limits.rules, this.limitValues());
  }

  /** The acceptance routes on what stands in the fields right now (ADR-0112). */
  private routed(): RoutesResult | undefined {
    const { routes } = this.props.block;
    return routes === undefined ? undefined : judgeRoutes(routes.routes, this.limitValues());
  }

  private set(column: string, value: Draft): void {
    const picked = this.state.chosen[column];
    if (picked !== undefined && value !== picked.label) this.choose(column, undefined);
    this.setState((state) => ({
      drafts: { ...state.drafts, [column]: value },
      touched: { ...state.touched, [column]: true },
      errors: Object.fromEntries(Object.entries(state.errors).filter(([key]) => key !== column)),
      problems: Object.fromEntries(Object.entries(state.problems).filter(([key]) => key !== column)),
    }));
  }

  /** The person has compared the value with the page. The button goes away, so the focus moves to the field. */
  private confirmValue(column: string): void {
    this.setState((state) => ({ touched: { ...state.touched, [column]: true } }));
    document.getElementById(this.fieldId(column))?.focus();
  }

  /** What the fields say as a row, or what is wrong with them. */
  private row(): { readonly row: Row; readonly errors: Readonly<Record<string, MessageKey>> } {
    const { env } = this.props;
    const row: Record<string, Exclude<Value, object | undefined>> = {};
    const errors: Record<string, MessageKey> = {};
    for (const { column } of this.fields()) {
      const parsed = parseDraft(askedAs(column, env.t), this.state.drafts[column.name] ?? "", env.locale);
      if (!parsed.ok) errors[column.name] = PARSE_ERRORS[parsed.error];
      // Empty fields are left out instead of written as null.
      else if (parsed.value !== null) row[column.name] = column.type === "boolean" ? parsed.value === env.t("value.yes") : parsed.value;
    }
    return { row, errors };
  }

  private readonly save = async (event: Event): Promise<void> => {
    event.preventDefault();
    const { block, env } = this.props;
    if (this.state.saving || this.state.unknown !== undefined || this.state.phase !== "review" || env.isKilled) return;
    const { row, errors } = this.row();
    const wrong = this.fields().find((f) => f.column.name in errors);
    if (wrong !== undefined) {
      this.setState({ errors, failure: "form.errors" });
      this.formRef.current?.querySelector<HTMLElement>(`#${this.fieldId(wrong.column.name)}`)?.focus();
      return;
    }
    const { reading, pages } = this.state;
    const text = (reading?.pages ?? []).join("\n\n").trim();
    const extra: Record<string, string> = {};
    [...(block.pageColumn === undefined ? [] : [block.pageColumn]), ...(block.morePageColumns ?? [])].forEach((column, i) => {
      const page = pages[i];
      if (page !== undefined) extra[column] = page.attachmentId;
    });
    if (block.textColumn !== undefined && text !== "") extra[block.textColumn] = text;
    for (const { field, column } of this.fields()) {
      const keyColumn = field.lookup?.keyColumn;
      const picked = this.state.chosen[column.name];
      if (keyColumn !== undefined && picked !== undefined) extra[keyColumn] = picked.key;
    }
    for (const check of block.checks ?? []) {
      const result = this.check(check);
      if (check.resultColumn !== undefined) extra[check.resultColumn] = result.state;
      if (check.signsColumn !== undefined) extra[check.signsColumn] = this.lines(check.kind, result).join("\n");
    }
    const judged = this.judged();
    if (judged !== undefined && block.limits?.resultColumn !== undefined) extra[block.limits.resultColumn] = judged.state;
    if (judged !== undefined && block.limits?.reasonColumn !== undefined) extra[block.limits.reasonColumn] = this.reasons(judged).join("\n");
    const routed = this.routed();
    if (routed !== undefined && block.routes?.resultColumn !== undefined) extra[block.routes.resultColumn] = routed.state;
    if (routed?.route !== undefined && block.routes?.routeColumn !== undefined) extra[block.routes.routeColumn] = routed.route.name;
    if (routed !== undefined && block.routes?.reasonColumn !== undefined) extra[block.routes.reasonColumn] = this.routeReasons(routed).join("\n");
    if (block.process !== undefined) {
      const values = { ...row, ...extra };
      if (this.correcting === undefined) await this.send({ key: crypto.randomUUID(), values });
      // A field the person emptied is emptied in the saved entry too.
      else await this.correct(this.correcting, { ...Object.fromEntries([...this.fields().map((f) => f.column.name), ...this.keyColumns()].map((name) => [name, null])), ...values });
      return;
    }
    this.setState({ saving: true, failure: undefined });
    try {
      const { queued } = await env.hub.client.store.insert(block.table, { ...row, ...extra });
      this.reset(queued === true ? env.t("form.queued") : block.successMessage !== undefined && block.successMessage !== "" ? block.successMessage : env.t("form.success"));
      env.hub.changed(block.table);
    } catch (error) {
      if (isKilled(error)) env.killed();
      this.setState({ saving: false, failure: errorKey(error, "error.save") });
    }
  };

  // ------------------------------------------------- hand-over (ADR-0104)
  /** Saves the entry and starts the process in one step; the key keeps a second try from doing either twice. */
  private async send(attempt: Attempt): Promise<void> {
    const { block, env } = this.props;
    if (block.process === undefined) return;
    this.setState({ saving: true, failure: undefined, notice: "" });
    try {
      const result = await env.hub.client.store.insert(block.table, attempt.values, { process: { ...processRequest(block.process, block.table, env), key: attempt.key } });
      this.setState({ unknown: undefined });
      env.hub.changed(block.table);
      if (result.queued === true) this.reset(env.t("form.queued"));
      // A platform that knows no hand-over saved the entry and said nothing about it.
      else this.handled(result.ids[0], result.process ?? { status: "open", code: "unsupported", messageKey: "gateway.flow_not_connected" });
    } catch (error) {
      if (isKilled(error)) env.killed();
      if (isUnanswered(error)) {
        this.setState({ saving: false, unknown: attempt, notice: env.t("form.unknown") });
        return;
      }
      const declined = typeof error === "object" && error !== null && "code" in error && error.code === "confirmation_required";
      this.setState({ saving: false, unknown: undefined, failure: declined ? "form.declined" : errorKey(error, "error.save") });
    }
  }

  /** Writes the corrected values into the saved entry, then hands it over. */
  private async correct(id: string, values: Row): Promise<void> {
    const { block, env } = this.props;
    this.setState({ saving: true, failure: undefined, notice: "" });
    try {
      await env.hub.client.store.update(block.table, { id }, values);
    } catch (error) {
      if (isKilled(error)) env.killed();
      this.setState({ saving: false, failure: errorKey(error, "error.save") });
      return;
    }
    env.hub.changed(block.table);
    await this.handOver(id);
  }

  private async handOver(id: string): Promise<void> {
    const { block, env } = this.props;
    if (block.process === undefined || env.isKilled) return;
    this.setState({ saving: true, failure: undefined, notice: "", success: "" });
    let result: SubmitResult;
    try {
      result = await env.hub.client.flow.submit(block.table, id, processRequest(block.process, block.table, env));
    } catch (error) {
      if (isKilled(error)) env.killed();
      result = refusedOutcome(error);
    }
    this.handled(id, result);
  }

  /** Says what became of the hand-over of a saved entry. */
  private handled(id: string | undefined, result: SubmitResult): void {
    const { block, env } = this.props;
    env.hub.requested(block.process?.target ?? "");
    if (result.status === "started") {
      const list = env.screens.screens.flatMap((s) => s.blocks).find((b) => b.type === "requests" && b.target === block.process?.target);
      const title = list?.type === "requests" ? (list.title ?? env.t("requests.title")) : undefined;
      const own = block.successMessage;
      this.reset(own !== undefined && own !== "" ? own : title === undefined ? env.t("form.handed_over", { run: result.runId }) : env.t("form.handed_over_list", { title }));
      return;
    }
    const problems: Record<string, string> = {};
    for (const problem of result.status === "open" ? (result.fields ?? []) : []) {
      const column = block.process?.fields.find((f) => f.name === problem.field)?.column;
      const field = this.fields().find((f) => f.column.name === column);
      if (field !== undefined) problems[field.column.name] ??= problemText(problem, field.label, env.t, env.locale);
    }
    const [first] = Object.keys(problems);
    if (id !== undefined && first !== undefined && this.state.phase === "review") {
      this.correcting = id;
      this.setState({ saving: false, problems, notice: env.t("form.correct") }, () => {
        this.formRef.current?.querySelector<HTMLElement>(`#${this.fieldId(first)}`)?.focus();
      });
      return;
    }
    this.reset();
    const again = id !== undefined && (result.status === "open" || result.repeatable);
    const refused = result.status === "open" && (result.fields ?? []).length > 0;
    this.setState({
      waiting: again ? { id, check: result.status === "unclear" } : undefined,
      notice: refused ? env.t("entry.not_handed_over", { reason: env.t("workflow.unlisted") }) : outcomeText(result, env.t),
    });
  }

  /** What can be done about an entry that did not go all the way. */
  private followUp(): ComponentChild {
    const { env } = this.props;
    const { unknown, waiting, saving } = this.state;
    if (unknown !== undefined) {
      return html`<div class="pb-form-actions">
        <button type="button" class="pb-button pb-button-primary pb-button-large" disabled=${saving || env.isKilled} onClick=${() => void this.send(unknown)}>${env.t("entry.check")}</button>
        <button type="button" class="pb-button pb-button-quiet" disabled=${saving} onClick=${() => {
          this.reset();
        }}>${env.t("form.discard")}</button>
      </div>`;
    }
    if (waiting === undefined) return null;
    return html`<div class="pb-form-actions">
      <button type="button" class="pb-button" disabled=${saving || env.isKilled} onClick=${() => void this.handOver(waiting.id)}>${env.t(waiting.check ? "entry.check" : "entry.submit")}</button>
    </div>`;
  }

  private keyColumns(): string[] {
    return this.fields().flatMap(({ field }) => (field.lookup?.keyColumn === undefined ? [] : [field.lookup.keyColumn]));
  }

  /** Everything a check has to say, one sentence per line. */
  private lines(kind: DocumentCheckKind, result: CheckResult): string[] {
    const { t } = this.props.env;
    return [
      ...result.signs.map((s) => signText(kind, s, t)),
      ...(result.statement === undefined ? [] : [t("check.statement", { text: result.statement })]),
      ...result.gaps.map((gap) => t(`check.gap.${gap}`)),
    ];
  }

  /** "Lead (mg/kg) is greater than 70": what a rule looks at. */
  private ruleText(rule: LimitRule): string {
    const { t, locale } = this.props.env;
    const label = this.fields().find((f) => f.column.name === rule.field)?.label ?? rule.field;
    const value = typeof rule.value === "number" ? new Intl.NumberFormat(localeTag(locale), { maximumFractionDigits: 10 }).format(rule.value) : typeof rule.value === "boolean" ? t(rule.value ? "value.yes" : "value.no") : rule.value;
    return t(`limits.op.${rule.op}`, { field: label, value: rule.unit === undefined ? value : `${value} ${rule.unit}` });
  }

  /** Why the limits gave this result, one sentence per line. */
  private reasons({ decided, open, also }: LimitResult): string[] {
    const { t } = this.props.env;
    const line = (rule: LimitRule): string => `${rule.text} (${this.ruleText(rule)})`;
    return [
      ...(decided === undefined ? [] : [line(decided)]),
      ...also.map((rule) => t("limits.also", { text: line(rule) })),
      ...open.map(({ rule, gap }) => t(`limits.gap.${gap ?? "missing"}`, { rule: this.ruleText(rule) })),
      ...(decided === undefined && open.length === 0 ? [t(this.props.block.limits?.rules.length === 0 ? "limits.empty" : "limits.no_rule")] : []),
    ];
  }

  private label(column: string): string {
    return this.fields().find((f) => f.column.name === column)?.label ?? column;
  }

  private number(value: number): string {
    return new Intl.NumberFormat(localeTag(this.props.env.locale), { maximumFractionDigits: 10 }).format(value);
  }

  /** A number with the unit of the limit it belongs to. */
  private amount(limit: RouteLimit, value: number): string {
    return limit.unit === undefined ? this.number(value) : `${this.number(value)} ${limit.unit}`;
  }

  /** "at most 100 mg/kg": the bounds of a limit of a route. */
  private boundText(limit: RouteLimit): string {
    const { t } = this.props.env;
    const unit = (value: number): string => this.amount(limit, value);
    if (limit.min !== undefined && limit.max !== undefined) return t("routes.limit.range", { min: unit(limit.min), max: unit(limit.max) });
    if (limit.min !== undefined) return t("routes.limit.min", { min: unit(limit.min) });
    return t("routes.limit.max", { max: unit(limit.max ?? 0) });
  }

  private checkValue({ limit, value }: RouteCheck): string {
    return value === undefined ? "" : this.amount(limit, value);
  }

  /** Why the routes gave this result, one sentence per line. */
  private routeReasons({ route, verdicts, missing }: RoutesResult): string[] {
    const { t } = this.props.env;
    const lines: string[] = [];
    const deciding = new Set<string>();
    for (const verdict of verdicts) {
      const { name } = verdict.route;
      if (verdict.state === "out") {
        const beyond = verdict.checks.filter((c) => c.state === "exceeded");
        for (const c of beyond) deciding.add(c.limit.field);
        lines.push(t("routes.out", { route: name, values: beyond.map((c) => t(c.side === "min" ? "routes.below" : "routes.above", { field: this.label(c.limit.field), value: this.checkValue(c), limit: this.amount(c.limit, (c.side === "min" ? c.limit.min : c.limit.max) ?? 0) })).join("; ") }));
      } else if (verdict.state === "open") {
        lines.push(t("routes.open", { route: name }));
        const gaps: readonly { readonly limit: RouteLimit; readonly gap: LimitGap }[] = verdict.checks.flatMap((c) => (c.gap === undefined ? [] : [{ limit: c.limit, gap: c.gap }]));
        for (const { limit, gap } of gaps) lines.push(t(`limits.gap.${gap}`, { rule: `${this.label(limit.field)} ${this.boundText(limit)}` }));
      } else {
        lines.push(t("routes.fits", { route: name }));
        const held = verdict.checks.filter((c) => deciding.has(c.limit.field));
        if (held.length > 0) lines.push(t("routes.decides", { values: held.map((c) => t("routes.held", { field: this.label(c.limit.field), value: this.checkValue(c), limit: this.boundText(c.limit) })).join("; ") }));
      }
    }
    if (route?.price !== undefined && route.price !== "") lines.push(t("routes.price", { price: route.price }));
    if (missing.length > 0) lines.push(t("routes.missing", { fields: missing.map((m) => this.label(m.field)).join(", ") }));
    if (this.props.block.routes?.routes.length === 0) lines.push(t("routes.empty"));
    return lines;
  }

  // -------------------------------------------------------------- rendering
  private startView(): ComponentChild {
    const { block, env } = this.props;
    const input = block.input ?? "document";
    return html`<div class="pb-document-start">
      ${input === "text" ? null : this.pagesStart()}
      ${input === "document" ? null : this.wordsStart(input === "text")}
      <div class="pb-form-actions">
        <button type="button" class=${`pb-button${this.state.canRead || input !== "document" ? " pb-button-quiet" : ""}`} disabled=${env.isKilled} onClick=${() => void this.byHand()}>${env.t("document.by_hand")}</button>
      </div>
    </div>`;
  }

  private pagesStart(): ComponentChild {
    const { block, env } = this.props;
    const most = block.maxPages ?? DEFAULT_PAGES;
    if (!this.state.canRead) return html`<p class="pb-note" role="status">${env.t("document.no_model")}</p>`;
    return html`<p class="pb-help" id=${`${this.prefix}-hint`}>${env.t(most === 1 ? "document.hint_one" : "document.hint", { count: most })}</p>
      <div class="pb-form-actions">
        <button type="button" class="pb-button pb-button-primary pb-button-large" aria-describedby=${`${this.prefix}-hint`} disabled=${env.isKilled} onClick=${() => void this.start()}>${env.t("document.start")}</button>
      </div>`;
  }

  private wordsStart(alone: boolean): ComponentChild {
    const { env } = this.props;
    const { words, dictating } = this.state;
    const id = `${this.prefix}-words`;
    const canDictate = env.screens.voice?.dictation === true && env.voice.canListen;
    return html`<form class="pb-form" novalidate onSubmit=${this.startText}>
      <div class="pb-field">
        <label class="pb-label" for=${id}>${env.t("document.words")}</label>
        <textarea class="pb-input" id=${id} rows="3" maxlength=${MAX_TEXT} aria-describedby=${`${id}-help`} value=${words} disabled=${env.isKilled} onInput=${(event: Event) => {
          this.setState({ words: (event.currentTarget as HTMLTextAreaElement).value });
        }}></textarea>
        <p class="pb-help" id=${`${id}-help`}>${env.t("document.words_help")}</p>
      </div>
      <div class="pb-form-actions">
        ${canDictate
          ? html`<button type="button" class="pb-button pb-dictate" disabled=${env.isKilled} aria-disabled=${dictating ? "true" : undefined} onClick=${() => void this.dictate()}><${MicMark} />${env.t("form.dictate")}</button>`
          : null}
        <button type="submit" class=${`pb-button${alone ? " pb-button-primary pb-button-large" : ""}`} disabled=${env.isKilled}>${env.t("document.start_text")}</button>
      </div>
    </form>`;
  }

  private readingView(): ComponentChild {
    const { env } = this.props;
    return html`<div class="pb-document-wait">
      <p class="pb-document-busy" role="status">${env.t(this.state.words === "" ? "document.reading" : "document.reading_text")}</p>
      <p class="pb-help">${env.t(this.state.words === "" ? "document.reading_hint" : "document.reading_text_hint")}</p>
      <button type="button" class="pb-button" onClick=${() => this.abort?.abort()}>${env.t("document.stop")}</button>
    </div>`;
  }

  private pagesView(): ComponentChild {
    const { env } = this.props;
    const { pages, images, shown, large } = this.state;
    if (pages.length === 0) return null;
    const image = images[shown];
    const step = (to: number) => () => {
      this.setState({ shown: to });
    };
    return html`<div class="pb-document-pages">
      <div class=${`pb-document-page${large ? " pb-document-page-large" : ""}`} tabindex="0" role="group" aria-label=${env.t("document.page_of", { page: shown + 1, pages: pages.length })}>
        ${typeof image === "string"
          ? html`<img src=${image} alt=${env.t("document.page_alt", { page: shown + 1 })} />`
          : html`<p class="pb-help">${env.t(image === null ? (env.editor ? "document.page_sample" : "document.page_missing") : "document.page_loading")}</p>`}
      </div>
      <div class="pb-document-tools">
        ${pages.length > 1
          ? html`<button type="button" class="pb-button" disabled=${shown === 0} onClick=${step(shown - 1)}>${env.t("table.prev")}</button>
              <span role="status">${env.t("document.page_of", { page: shown + 1, pages: pages.length })}</span>
              <button type="button" class="pb-button" disabled=${shown === pages.length - 1} onClick=${step(shown + 1)}>${env.t("table.next")}</button>`
          : null}
        ${typeof image === "string" ? html`<button type="button" class="pb-button" aria-pressed=${large ? "true" : "false"} onClick=${() => { this.setState({ large: !large }); }}>${env.t("document.enlarge")}</button>` : null}
      </div>
    </div>`;
  }

  /** What has to be said about how a field was read. */
  private noteOf(name: string): MessageKey | undefined {
    const read = this.state.reading?.fields[name];
    if (read === undefined || this.state.touched[name] === true) return undefined;
    if (read.status === "not_read") return this.state.words === "" ? "document.not_read" : "document.not_said";
    if (read.status === "unusable") return "document.unusable";
    if (read.inText === false) return "document.not_in_text";
    // A yes/no, or a choice in other words: the text proves nothing. That matters only where a limit rests on it.
    return read.inText === null && this.limited(name) ? "document.not_checkable" : undefined;
  }

  /** Whether a limit or a route looks at this field or takes its unit from it. */
  private limited(name: string): boolean {
    const { fields, limits, routes } = this.props.block;
    const looked = [...(limits?.rules ?? []), ...(routes?.routes ?? []).flatMap((r) => r.limits)].map((l) => l.field);
    return looked.some((field) => field === name || fields.some((f) => f.column === field && f.unitColumn === name));
  }

  private fieldView({ field, column, label }: BoundField): ComponentChild {
    const { env } = this.props;
    const id = this.fieldId(column.name);
    const key = this.state.errors[column.name];
    const { env: { t } } = this.props;
    const error = key === undefined ? this.state.problems[column.name] : t(key, { field: label });
    const note = this.noteOf(column.name);
    const ids = { help: field.hint === undefined || field.hint === "" ? undefined : `${id}-help`, note: note === undefined ? undefined : `${id}-note`, error: error === undefined ? undefined : `${id}-error` };
    const describedBy = Object.values(ids).filter((x) => x !== undefined).join(" ") || undefined;
    return html`<div class=${`pb-field${note === undefined ? "" : " pb-field-unsure"}`} key=${column.name}>
      <label class="pb-label" for=${id}>${label}${column.required === true ? html` <span class="pb-required">(${env.t("form.required")})</span>` : null}</label>
      ${columnInput({ id, column: askedAs(column, env.t), value: this.state.drafts[column.name] ?? "", invalid: error !== undefined, describedBy, t: env.t, disabled: this.state.saving || this.state.unknown !== undefined, onChange: (v) => {
        this.set(column.name, v);
      } })}
      ${ids.note === undefined || note === undefined ? null : html`<p class="pb-field-note" id=${ids.note}><${ToneMark} tone="warn" />${env.t(note)}</p>`}
      ${UNCONFIRMED.has(note)
        ? html`<button type="button" class="pb-button pb-button-quiet" aria-label=${env.t("document.confirm_value_of", { field: label })} disabled=${this.state.saving || this.state.unknown !== undefined} onClick=${() => {
            this.confirmValue(column.name);
          }}>${env.t("document.confirm_value")}</button>`
        : null}
      ${ids.help === undefined ? null : html`<p class="pb-help" id=${ids.help}>${field.hint}</p>`}
      ${field.lookup === undefined ? null : this.lookupView(field, column, label)}
      ${ids.error === undefined || error === undefined ? null : html`<p class="pb-field-error" id=${ids.error}>${error}</p>`}
    </div>`;
  }

  /** The suggestions for a field that is looked up; nothing is picked for the person (ADR-0114). */
  private lookupView(field: DocumentField, column: Column, label: string): ComponentChild {
    const { env } = this.props;
    const { lookup } = field;
    if (lookup === undefined) return null;
    const id = this.fieldId(column.name);
    const list = this.state.lists[lookup.source];
    const picked = this.state.chosen[column.name];
    const words = String(this.state.drafts[column.name] ?? "");
    const offered = suggest(words, this.candidatesOf(field));
    // The picked row stays in the list even when other words would not suggest it.
    const shown = picked === undefined || offered.some((s) => s.key === picked.key) ? offered : [{ ...picked, score: 1 }, ...offered].slice(0, offered.length + 1);
    const disabled = this.state.saving || this.state.unknown !== undefined || env.isKilled;
    const named = (c: Candidate): string => (c.key === c.label ? c.label : `${c.label} (${c.key})`);
    return html`<div class="pb-lookup">
      ${picked !== undefined
        ? html`<p class="pb-lookup-state" id=${`${id}-match`}><${ToneMark} tone="good" />${env.t("lookup.matched", { entry: named(picked) })}</p>`
        : words.trim() !== ""
          ? html`<p class="pb-field-note" id=${`${id}-match`}><${ToneMark} tone="warn" />${env.t("lookup.unmatched")}</p>`
          : null}
      ${list === undefined || list.status === "loading" ? html`<p class="pb-help">${env.t("lookup.loading")}</p>` : null}
      ${list?.status === "failed" ? html`<p class="pb-field-note"><${ToneMark} tone="warn" />${env.t("lookup.failed")}</p>` : null}
      ${list?.status === "ready" && list.cut ? html`<p class="pb-help">${env.t("lookup.cut")}</p>` : null}
      ${list?.status === "ready" && words.trim() !== "" && shown.length === 0 ? html`<p class="pb-help">${env.t("lookup.none")}</p>` : null}
      ${shown.length === 0
        ? null
        : html`<fieldset class="pb-lookup-choices">
            <legend class="pb-label">${env.t("lookup.suggestions", { field: label })}</legend>
            ${shown.map(
              (s) => html`<label class="pb-lookup-choice" key=${s.key}>
                <input type="radio" name=${`${id}-pick`} value=${s.key} checked=${picked?.key === s.key} disabled=${disabled} onChange=${() => {
                  this.choose(column.name, { key: s.key, label: s.label });
                }} />
                <span>${named(s)}</span>
              </label>`,
            )}
            <label class="pb-lookup-choice">
              <input type="radio" name=${`${id}-pick`} value="" checked=${picked === undefined} disabled=${disabled} onChange=${() => {
                this.choose(column.name, undefined);
              }} />
              <span>${env.t("lookup.keep")}</span>
            </label>
          </fieldset>`}
    </div>`;
  }

  private checkFinding(check: DocumentCheck): Finding {
    const { env } = this.props;
    const result = this.check(check);
    const { kind } = check;
    return {
      name: kind,
      state: result.state,
      tone: TONES[result.state],
      heed: result.state !== "none",
      title: `${env.t(`check.${kind}.title`)}: ${env.t(`check.${result.state}`)}`,
      text: result.state === "unreadable" ? env.t("check.unreadable_text") : env.t(`check.${kind}.${result.state}_text`),
      lines: this.lines(kind, result),
      advice: env.t(`check.${kind}.advice`),
    };
  }

  private limitFinding(result: LimitResult): Finding {
    const { block, env } = this.props;
    const text = block.limits?.rules.length === 0 ? "limits.empty_text" : result.state === "undecided" ? "limits.undecided_text" : "limits.decided_text";
    return {
      name: "limits",
      state: result.state,
      tone: LIMIT_TONES[result.state],
      heed: result.state !== "good",
      title: `${block.limits?.title ?? env.t("limits.title")}: ${env.t(`limits.${result.state}`)}`,
      text: env.t(text),
      lines: this.reasons(result),
      advice: env.t("limits.advice"),
    };
  }

  private routeFinding(result: RoutesResult): Finding {
    const { block, env } = this.props;
    const empty = block.routes?.routes.length === 0;
    const text = empty ? "routes.empty_text" : result.route !== undefined ? "routes.decided_text" : result.state === "bad" ? "routes.bad_text" : "routes.undecided_text";
    const state = result.route?.name ?? env.t(result.state === "bad" ? "routes.bad" : "routes.undecided");
    return {
      name: "routes",
      state: result.state,
      tone: LIMIT_TONES[result.state],
      // A route is a proposal: the person decides on acceptance even when it is an own one.
      heed: true,
      title: `${block.routes?.title ?? env.t("routes.title")}: ${state}`,
      text: env.t(text),
      lines: this.routeReasons(result),
      advice: env.t("routes.advice"),
    };
  }

  /** Every result on what stands in the fields right now, worked out once for all places that show it. */
  private findings(): readonly Finding[] {
    const { block, env } = this.props;
    const { reading, articles, drafts, touched } = this.state;
    const from = [block, env.locale, reading, articles, drafts, touched] as const;
    if (this.found === undefined || from.some((x, i) => x !== this.found?.from[i])) {
      const judged = this.judged();
      const routed = this.routed();
      this.found = { from, all: [...(block.checks ?? []).map((check) => this.checkFinding(check)), ...(judged === undefined ? [] : [this.limitFinding(judged)]), ...(routed === undefined ? [] : [this.routeFinding(routed)])] };
    }
    return this.found.all;
  }

  /**
   * Says results that are new or have changed, once: the lines and boxes on the
   * page are no live regions. While somebody types, it waits for a pause.
   */
  private readonly sayFindings = (): void => {
    this.sayTimer = undefined;
    const titles = this.findings().map((f) => f.title);
    const changed = titles.filter((title) => !this.said.includes(title));
    this.said = titles;
    if (changed.length > 0) this.props.env.announce(`${changed.join(". ")}.`);
  };

  private stopSaying(): void {
    if (this.sayTimer !== undefined) clearTimeout(this.sayTimer);
    this.sayTimer = undefined;
  }

  private findingId(name: string): string {
    return `${this.prefix}--${name}`;
  }

  private showFinding(name: string): void {
    const title = this.rootRef.current?.querySelector<HTMLElement>(`#${this.findingId(name)}`);
    title?.focus();
    title?.scrollIntoView({ block: "center" });
  }

  /** One line per result above the first field: on a phone the boxes are far below. */
  private summaryView(): ComponentChild {
    const { env } = this.props;
    const findings = this.findings();
    if (findings.length === 0) return null;
    return html`<ul class="pb-finding-lines" aria-label=${env.t("check.results")}>
      ${findings.map(
        ({ name, state, tone, title }) => html`<li key=${name}>
          <button type="button" class=${`pb-finding-line pb-finding-${state}`} onClick=${() => { this.showFinding(name); }}><${ToneMark} tone=${tone} /><span>${title}</span><span class="pb-finding-more">${env.t("check.show")}</span></button>
        </li>`,
      )}
    </ul>`;
  }

  /** What a person should know before saving, next to the button and part of its description. */
  private heedView(): ComponentChild {
    const { env } = this.props;
    const heed = this.findings().filter((f) => f.heed);
    const unmatched = this.unmatched();
    if (heed.length === 0 && unmatched.length === 0) return null;
    return html`<div class="pb-finding-heed" id=${`${this.prefix}-heed`}>
      <p>${env.t("check.heed")}</p>
      <ul>
        ${heed.map(({ name, tone, title }) => html`<li key=${name}><${ToneMark} tone=${tone} /><span>${title}</span></li>`)}
        ${unmatched.map(({ column, label }) => html`<li key=${`lookup-${column.name}`}><${ToneMark} tone="warn" /><span>${env.t("lookup.heed", { field: label })}</span></li>`)}
      </ul>
    </div>`;
  }

  private panel({ name, state, tone, title, text, lines, advice }: Finding): ComponentChild {
    const { env } = this.props;
    const titleId = this.findingId(name);
    return html`<section class=${`pb-finding pb-finding-${state}`} aria-labelledby=${titleId} key=${name}>
      <${env.heading(2)} class="pb-finding-title" id=${titleId} tabindex="-1"><${ToneMark} tone=${tone} />${title}<//>
      <p>${text}</p>
      ${lines.length === 0 ? null : html`<ul class="pb-finding-signs">${lines.map((line) => html`<li key=${line}>${line}</li>`)}</ul>`}
      <p class="pb-finding-advice">${advice}</p>
    </section>`;
  }

  private reviewView(): ComponentChild {
    const { block, env } = this.props;
    const { reading, pages, words, failure, notice, unknown } = this.state;
    const saving = this.state.saving || unknown !== undefined;
    const text = reading?.pages.join("\n\n") ?? words;
    return html`<div class=${`pb-document-review${pages.length === 0 ? " pb-document-alone" : ""}`}>
      ${this.pagesView()}
      <div class="pb-document-values">
        <p class="pb-document-lead" ref=${this.reviewRef} tabindex="-1">${env.t(this.leadKey(reading))}</p>
        ${reading !== undefined && env.editor ? html`<p><span class="pb-badge">${env.t("document.sample")}</span></p>` : null}
        ${reading !== undefined && !reading.complete ? html`<p class="pb-note" role="status">${env.t("document.incomplete")}</p>` : null}
        <form class="pb-form" ref=${this.formRef} novalidate aria-labelledby=${`${this.prefix}--Heading`} onSubmit=${this.save}>
          ${this.summaryView()}
          ${this.fields().map((f) => this.fieldView(f))}
          ${this.findings().map((finding) => this.panel(finding))}
          ${text.trim() === "" ? null : html`<details class="pb-document-text" open=${words !== ""}><summary>${env.t(words === "" ? "document.text" : "document.words")}</summary><pre>${text}</pre></details>`}
          ${this.heedView()}
          <div class="pb-form-actions">
            <button type="submit" class="pb-button pb-button-primary pb-button-large" aria-describedby=${this.findings().some((f) => f.heed) || this.unmatched().length > 0 ? `${this.prefix}-heed` : undefined} disabled=${saving || env.isKilled}>${block.submitLabel !== undefined && block.submitLabel !== "" ? block.submitLabel : env.t(block.process === undefined ? "document.save" : "document.save_hand_over")}</button>
            ${reading === undefined && (words !== "" || (pages.length > 0 && this.state.canRead))
              ? html`<button type="button" class="pb-button" disabled=${saving || env.isKilled} onClick=${() => void this.read(words === "" ? { pages } : { words })}>${env.t("document.again")}</button>`
              : null}
            <button type="button" class="pb-button pb-button-quiet" disabled=${saving} onClick=${() => { this.reset(); }}>${env.t("document.discard")}</button>
          </div>
        </form>
        <p class="pb-form-error" role="alert">${failure === undefined ? notice : env.t(failure)}</p>
        ${this.followUp()}
      </div>
    </div>`;
  }

  override render(): ComponentChild {
    const { block, env } = this.props;
    const { phase, failure, notice, success } = this.state;
    const title = block.title ?? env.t("document.title");
    return html`<section class="pb-card pb-document" ref=${this.rootRef} aria-labelledby=${`${this.prefix}--Heading`} aria-busy=${phase === "reading" ? "true" : undefined}>
      <${env.heading(1)} class="pb-card-title" id=${`${this.prefix}--Heading`}>${title}<//>
      ${phase === "start" ? this.startView() : phase === "reading" ? this.readingView() : this.reviewView()}
      <p class=${`pb-status${success === "" ? "" : " pb-status-success"}`} role="status" aria-live="polite">${success}</p>
      ${phase === "review" ? null : html`<p class="pb-form-error" role="alert">${failure === undefined ? notice : env.t(failure)}</p>${this.followUp()}`}
    </section>`;
  }
}
