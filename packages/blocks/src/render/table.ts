/**
 * Table block: search, sort, paging, CSV export through the shell and, for the
 * app's own tables, inline edit and delete with an inline confirmation (the
 * sandbox has no modal dialogs). A row action writes into a connection: the
 * shell shows its own confirmation outside the app frame before anything is
 * sent (S-04), so the block asks nothing itself.
 *
 * On phones every row becomes a card (`pb-table-cards` in `blocks.css`,
 * ADR-0105): the label of the column stands in front of each value and a list
 * takes the place of the headings for sorting. It stays one table in the
 * document. The roles say so explicitly, because browsers drop them when a
 * style sheet changes how a table is displayed.
 */
import type { DataMetricColumn, StoreQueryResult } from "@papaia-studio/sdk";
import type { ComponentChild } from "preact";

import type { Column, ExportFile, Table as AppTable, TableAction, TableBlock } from "../types.js";
import { measureColumn } from "./combine.js";
import { FileEntry } from "./entries.js";
import { cellText, fieldFormat, html, tableOfSource, uid } from "./env.js";
import { compareValues, errorKey, fileSize, formatNumber, isKilled, isNumeric, type DataRow } from "./format.js";
import type { MessageKey } from "./i18n.js";
import { importRows, MOST_ENTRIES, whereOf, withoutMissing, type ImportRows } from "./import-file.js";
import { columnInput, draftsOf, rowFromDrafts, type Draft } from "./inputs.js";
import { MOST_SHOWN, shownLayout } from "./shown-file.js";
import { Empty, Loading, SourceBlock, type SourceState } from "./source-block.js";
import { question, type Choice, type Questions } from "./whole.js";

interface ShownColumn {
  readonly field: string;
  readonly label: string;
  readonly column: Column | undefined;
}

interface TableState {
  readonly query: string;
  readonly sort: { readonly field: string; readonly desc: boolean } | undefined;
  readonly page: number;
  readonly editing:
    | {
        readonly id: string;
        readonly drafts: Readonly<Record<string, Draft>>;
        readonly errors: Readonly<Record<string, string>>;
        /** Files picked to replace the kept ones, by column (ADR-0117). */
        readonly files?: Readonly<Record<string, PickedFile>>;
      }
    | undefined;
  readonly confirming: string | undefined;
  readonly busy: boolean;
  readonly message: string;
  readonly failure: MessageKey | undefined;
  /** What a download holds while a search or filter hides entries: the shown ones or all. */
  readonly scope: "shown" | "all";
  /** An import file waits for the person: some entries have no match in the list to look up. */
  readonly asking: { readonly made: ImportRows; readonly names: string; readonly filename: string } | undefined;
}

interface PickedFile {
  readonly id: string;
  readonly name: string;
  readonly bytes: number;
}

/** Which entries a download holds: all of them, or the shown ones (`rows`, `where` of an app table). */
type Scope = { readonly all: true } | { readonly all: false; readonly rows: readonly DataRow[]; readonly where: { readonly id: { readonly in: readonly string[] } } | undefined };

/** Arguments of a row action from the row's fields and fixed values; `undefined` when a field is missing. */
export function actionArgs(action: TableAction, row: DataRow): Record<string, string | number | boolean> | undefined {
  const args: Record<string, string | number | boolean> = {};
  for (const [name, binding] of Object.entries(action.args)) {
    if ("value" in binding) {
      args[name] = binding.value;
      continue;
    }
    const value = row[binding.field];
    if (typeof value !== "string" && typeof value !== "number" && typeof value !== "boolean") return undefined;
    args[name] = value;
  }
  return args;
}

function rowId(row: DataRow): string | undefined {
  const id = row["id"];
  return typeof id === "string" || typeof id === "number" ? String(id) : undefined;
}

export class Table extends SourceBlock<TableBlock, TableState> {
  override state: SourceState & TableState = {
    status: "loading",
    rows: [],
    error: undefined,
    query: "",
    sort: undefined,
    page: 0,
    editing: undefined,
    confirming: undefined,
    busy: false,
    message: "",
    failure: undefined,
    scope: "shown",
    asking: undefined,
  };
  private readonly ids = { title: uid("table"), sort: uid("sort"), search: uid("search"), part: uid("search-part"), status: uid("status"), scope: uid("scope"), ask: uid("ask") };

  protected override questions(_table: AppTable, choice: Choice): Questions {
    return { total: question(choice.where, undefined) };
  }

  /** How many entries there are when only the newest of them are listed. */
  private total(listed: number): number | undefined {
    const whole = this.whole();
    const total = whole?.results["total"]?.total.rows;
    return total !== undefined && (whole?.rows ?? this.state).cut === true ? Math.max(total, listed) : undefined;
  }

  /** With the number of all entries next to the list, nothing is silently missing. */
  protected override incomplete(): boolean {
    return this.whole()?.results["total"] === undefined && super.incomplete();
  }

  private columns(): ShownColumn[] {
    const { block, env } = this.props;
    const table = tableOfSource(env.screens, block.source);
    const find = (field: string): Column | undefined => table?.columns.find((c) => c.name === field);
    if (block.columns !== undefined && block.columns.length > 0) {
      const measure = measureColumn(this.state.meta);
      return block.columns.map((ref): ShownColumn => {
        if (measure?.name === ref.field && ref.label === undefined) return this.measureOfData(measure);
        const column = find(ref.field);
        return { field: ref.field, label: ref.label ?? column?.label ?? ref.field, column };
      });
    }
    if (table !== undefined) {
      return table.columns.map((column) => ({ field: column.name, label: column.label ?? column.name, column }));
    }
    const meta = this.state.meta;
    if (meta !== undefined) {
      // A Data answer names its columns: the groups, then the figure (named like the metric).
      return meta.columns.map((c) =>
        c.role === "measure"
          ? this.measureOfData(c)
          : { field: c.name, label: c.name, column: undefined },
      );
    }
    const first = this.state.rows[0];
    return Object.keys(first ?? {})
      .filter((key) => key !== "id")
      .map((field) => ({ field, label: field, column: undefined }));
  }

  /** The figure of a Data metric, named like the metric with Data's unit. */
  private measureOfData(measure: DataMetricColumn): ShownColumn {
    const title = this.state.meta?.metric.title ?? measure.name;
    return { field: measure.name, label: measure.unit === undefined ? title : `${title} (${measure.unit})`, column: { name: measure.name, type: "decimal" } };
  }

  private editable(): boolean {
    const { block, env } = this.props;
    return block.editable === true && tableOfSource(env.screens, block.source) !== undefined && !env.isKilled;
  }

  private text(row: DataRow, c: ShownColumn): string {
    const { env } = this.props;
    return cellText(env, c.field, row[c.field], c.column?.type);
  }

  /** Figures stand on the right, also in the columns of views and tools, whose type only the rows show. */
  private numeric(c: ShownColumn): boolean {
    const format = fieldFormat(this.props.env.screens, c.field);
    if (format !== undefined) return format.kind !== "text";
    if (c.column !== undefined) return c.column.type === "integer" || c.column.type === "decimal";
    const filled = this.state.rows.filter((row) => row[c.field] !== null && row[c.field] !== undefined && row[c.field] !== "");
    return filled.length > 0 && filled.every((row) => isNumeric(row[c.field]));
  }

  /** `all` are the rows after the filters of the screen; the search and the order of the table come on top. */
  private visibleRows(all: readonly DataRow[], columns: readonly ShownColumn[]): DataRow[] {
    const { env } = this.props;
    const needle = this.state.query.trim().toLocaleLowerCase();
    let rows = needle === "" ? [...all] : all.filter((row) => columns.some((c) => this.text(row, c).toLocaleLowerCase().includes(needle)));
    const sort = this.state.sort;
    if (sort !== undefined) {
      rows = rows.sort((a, b) => compareValues(a[sort.field], b[sort.field], env.locale) * (sort.desc ? -1 : 1));
    }
    return rows;
  }

  private fail(error: unknown, fallback: MessageKey): void {
    if (isKilled(error)) this.props.env.killed();
    this.setState({ busy: false, failure: errorKey(error, fallback), message: "" });
  }

  private sortBy(field: string): void {
    const current = this.state.sort;
    this.setState({ sort: current?.field === field ? { field, desc: !current.desc } : { field, desc: false }, page: 0 });
  }

  private startEdit(row: DataRow): void {
    const id = rowId(row);
    const table = tableOfSource(this.props.env.screens, this.props.block.source);
    if (id === undefined || table === undefined) return;
    this.setState({ editing: { id, drafts: draftsOf(table.columns, row, this.props.env.locale), errors: {} }, confirming: undefined, failure: undefined, message: "" });
  }

  private async save(): Promise<void> {
    const { env, block } = this.props;
    const table = tableOfSource(env.screens, block.source);
    const editing = this.state.editing;
    if (table === undefined || editing === undefined) return;
    const editableColumns = table.columns.filter((c) => c.type !== "photo" && c.type !== "file");
    const { row, errors } = rowFromDrafts(editableColumns, editing.drafts, env.locale);
    if (Object.keys(errors).length > 0) {
      this.setState({ editing: { ...editing, errors }, failure: "form.errors" });
      return;
    }
    // A replaced file goes in with the other values; the old one stays until retention.
    const files = Object.fromEntries(Object.entries(editing.files ?? {}).map(([name, file]) => [name, file.id]));
    this.setState({ busy: true, failure: undefined });
    try {
      await env.hub.client.store.update(table.name, { id: editing.id }, { ...row, ...files });
      this.setState({ busy: false, editing: undefined, message: env.t("table.saved") });
      env.hub.changed(table.name);
    } catch (error) {
      this.fail(error, "error.save");
    }
  }

  private async remove(id: string): Promise<void> {
    const { env, block } = this.props;
    const table = tableOfSource(env.screens, block.source);
    if (table === undefined) return;
    this.setState({ busy: true, failure: undefined });
    try {
      await env.hub.client.store.delete(table.name, { id });
      this.setState({ busy: false, confirming: undefined, message: env.t("table.deleted") });
      env.hub.changed(table.name);
    } catch (error) {
      this.fail(error, "error.save");
    }
  }

  private async runAction(action: TableAction, row: DataRow): Promise<void> {
    const { env, block } = this.props;
    const args = actionArgs(action, row);
    if (args === undefined) {
      this.setState({ failure: "error.generic", message: "" });
      return;
    }
    this.setState({ busy: true, failure: undefined, message: "" });
    try {
      // The shell confirms before the gateway sends anything to the connection.
      await env.hub.client.data.call(action.connector, action.tool, args);
      this.setState({ busy: false, message: env.t("table.action_done", { action: action.label }) });
      env.hub.written(block.source, action.connector);
    } catch (error) {
      const code = typeof error === "object" && error !== null && "code" in error ? error.code : undefined;
      if (code === "confirmation_required") {
        this.setState({ busy: false, message: env.t("table.action_cancelled") });
      } else if (code === "downstream_denied") {
        this.setState({ busy: false, message: env.t("table.action_no_right", { connection: action.connector }) });
      } else {
        this.fail(error, "error.save");
      }
    }
  }

  /**
   * What a download holds. While a search or filter hides entries the person
   * chooses; the shown entries of an app table travel as their ids, at most
   * `MOST_SHOWN` of them.
   */
  private scopeOf(shown: readonly DataRow[], narrowed: boolean): Scope {
    if (!narrowed || this.state.scope === "all") return { all: true };
    if (tableOfSource(this.props.env.screens, this.props.block.source) === undefined) return { all: false, rows: shown, where: undefined };
    const ids = this.shownIds(shown);
    return ids === undefined ? { all: true } : { all: false, rows: shown, where: { id: { in: ids } } };
  }

  /** The ids of the shown entries of an app table; `undefined` when there are too many or one has none. */
  private shownIds(shown: readonly DataRow[]): string[] | undefined {
    const ids = shown.map(rowId).filter((id): id is string => id !== undefined);
    return ids.length === shown.length && ids.length <= MOST_SHOWN ? ids : undefined;
  }

  private async exportCsv(columns: readonly ShownColumn[], scope: Scope): Promise<void> {
    const { env, block } = this.props;
    if (this.state.meta?.exportAllowed === false) {
      // Data's export limit; the gateway refuses the same file (STU-17-A5).
      this.setState({ failure: "error.data_export", message: "" });
      return;
    }
    const table = tableOfSource(env.screens, block.source);
    const kept = columns.filter((c) => c.column?.type !== "photo" && c.column?.type !== "file");
    const fields = kept.map((c) => c.field);
    const rows = scope.all ? this.state.rows : scope.rows;
    // Labels, choices, numbers and dates as the table shows them, in the notation of the language.
    const csv = shownLayout(env, kept, table === undefined ? rows : []);
    const filename = `${block.id}.csv`;
    this.setState({ busy: true, failure: undefined });
    try {
      const result =
        table !== undefined
          ? await env.hub.client.export.create({ format: "csv", table: table.name, columns: fields, filename, csv, ...(scope.all || scope.where === undefined ? {} : { where: scope.where }) })
          : await env.hub.client.export.create({
              format: "csv",
              columns: fields,
              filename,
              csv,
              rows: rows.map((row) => Object.fromEntries(fields.map((f) => [f, (row[f] ?? null) as string | number | boolean | null]))),
            });
      this.setState({ busy: false, message: env.t("table.exported", { filename: result.filename }) });
    } catch (error) {
      this.fail(error, "error.generic");
    }
  }

  /**
   * The import file for another system (ADR-0114): the entries that meet its
   * conditions, looked up where it says so, in the layout of that system. A file
   * that would miss entries or rows of the list to look up is not made.
   */
  private async exportFile(file: ExportFile, scope: Scope, name: ShownColumn | undefined): Promise<void> {
    const { env, block } = this.props;
    if (this.state.meta?.exportAllowed === false) {
      this.setState({ failure: "error.data_export", message: "" });
      return;
    }
    const table = tableOfSource(env.screens, block.source);
    if (table === undefined) return;
    this.setState({ busy: true, failure: undefined, message: "", asking: undefined });
    try {
      const read: Record<string, unknown>[] = [];
      let pageToken: string | null = null;
      const where = scope.all || scope.where === undefined ? whereOf(file) : { ...whereOf(file), ...scope.where };
      do {
        const page: StoreQueryResult = await env.hub.client.store.query(table.name, { where, limit: 1000, ...(pageToken === null ? {} : { pageToken }) });
        read.push(...page.rows);
        pageToken = page.nextPageToken;
      } while (pageToken !== null && read.length <= MOST_ENTRIES);
      // Only the shown entries, also when the store ignores a condition.
      const shown = scope.all ? undefined : new Set(scope.rows.map(rowId));
      const entries = shown === undefined ? read : read.filter((entry) => shown.has(rowId(entry as DataRow)));
      if (entries.length > MOST_ENTRIES) {
        this.setState({ busy: false, failure: "file.too_many" });
        return;
      }
      let lookupRows: readonly Record<string, unknown>[] = [];
      if (file.lookup !== undefined) {
        const loaded = await env.hub.load(file.lookup.source).catch((error: unknown) => {
          if (isKilled(error)) env.killed();
          return undefined;
        });
        if (loaded === undefined || loaded.cut) {
          this.setState({ busy: false, failure: "file.lookup_failed" });
          return;
        }
        lookupRows = loaded.rows;
      }
      const made = importRows(file, table, entries, lookupRows);
      if (made.rows.length === 0) {
        this.setState({ busy: false, message: env.t("file.none") });
        return;
      }
      const filename = file.filename ?? block.id;
      if (made.unmatched > 0) {
        // Rows with empty columns are not written silently: the person decides, knowing which entries.
        const names = this.entryNames(made.missing, name);
        this.setState({ busy: false, asking: { made, names, filename } }, () => {
          document.getElementById(this.ids.ask)?.querySelector<HTMLButtonElement>("button")?.focus();
        });
        return;
      }
      await this.writeFile(made, filename, []);
    } catch (error) {
      this.fail(error, "error.generic");
    }
  }

  /** The entries named by the first column of the table, at most five of them. */
  private entryNames(entries: readonly Readonly<Record<string, unknown>>[], name: ShownColumn | undefined): string {
    const { env } = this.props;
    const names = entries.map((entry, i) => (name === undefined ? "" : this.text(entry as DataRow, name)) || String(i + 1));
    const quoted = names.slice(0, 5).map((n) => (env.locale === "de" ? `„${n}“` : `“${n}”`));
    return names.length > 5 ? env.t("file.more_names", { names: quoted.join(", "), count: names.length - 5 }) : quoted.join(", ");
  }

  /** The person chose: leave the entries without a match out, or make no file. */
  private async answer(skip: boolean): Promise<void> {
    const { env } = this.props;
    const asking = this.state.asking;
    if (asking === undefined) return;
    if (!skip) {
      this.setState({ asking: undefined, message: env.t("file.cancelled") });
      return;
    }
    const made = withoutMissing(asking.made);
    const left = asking.made.unmatched === 1 ? env.t("file.skipped_one", { names: asking.names }) : env.t("file.skipped", { count: asking.made.unmatched, names: asking.names });
    if (made.rows.length === 0) {
      this.setState({ asking: undefined, message: env.t("file.none_matched", { names: asking.names }) });
      return;
    }
    this.setState({ busy: true, asking: undefined, failure: undefined, message: "" });
    try {
      await this.writeFile(made, asking.filename, [left]);
    } catch (error) {
      this.fail(error, "error.generic");
    }
  }

  private async writeFile(made: ImportRows, filename: string, more: readonly string[]): Promise<void> {
    const { env } = this.props;
    const result = await env.hub.client.export.create({ format: "csv", rows: made.rows, columns: made.columns, filename, csv: made.layout });
    const notes = [
      env.t("table.exported", { filename: result.filename }),
      ...more,
      ...(result.replaced !== undefined && result.replaced > 0 ? [env.t("file.replaced", { count: result.replaced })] : []),
    ];
    this.setState({ busy: false, message: notes.join(" ") });
  }

  /** What the download holds, said and chosen next to its button. */
  private scopeChoice(shown: number, shownPossible: boolean): ComponentChild {
    const { env } = this.props;
    const scope = shownPossible ? this.state.scope : "all";
    const name = `${this.ids.scope}-choice`;
    const option = (value: "shown" | "all", text: string, disabled: boolean): ComponentChild => html`<label class="pb-choice">
      <input type="radio" name=${name} value=${value} checked=${scope === value} disabled=${disabled || this.state.busy} onChange=${() => {
        this.setState({ scope: value });
      }} />
      <span>${text}</span>
    </label>`;
    const count = shown > 999 ? formatNumber(shown, env.locale) : shown;
    return html`<fieldset class="pb-export-scope" id=${this.ids.scope}>
      <legend>${env.t("table.export_scope")}</legend>
      ${option("shown", shown === 1 ? env.t("table.export_shown_one") : env.t("table.export_shown", { count }), !shownPossible)}
      ${option("all", env.t("table.export_all"), false)}
      ${shownPossible ? null : html`<p class="pb-help">${env.t("table.export_shown_too_many", { most: formatNumber(MOST_SHOWN, env.locale) })}</p>`}
    </fieldset>`;
  }

  /** The question before an import file with entries that have no match. */
  private asking(): ComponentChild {
    const { env } = this.props;
    const asking = this.state.asking;
    if (asking === undefined) return null;
    const text = asking.made.unmatched === 1 ? env.t("file.unmatched_ask_one", { names: asking.names }) : env.t("file.unmatched_ask", { count: asking.made.unmatched, names: asking.names });
    return html`<div class="pb-confirm" role="group" id=${this.ids.ask} aria-labelledby=${`${this.ids.ask}-text`}>
      <p class="pb-confirm-text" id=${`${this.ids.ask}-text`}>${text}</p>
      <button type="button" class="pb-button pb-button-primary" onClick=${() => void this.answer(true)}>${env.t("file.skip_unmatched")}</button>
      <button type="button" class="pb-button" onClick=${() => void this.answer(false)}>${env.t("file.make_none")}</button>
    </div>`;
  }

  private headerCell(c: ShownColumn): ComponentChild {
    const sort = this.state.sort;
    const active = sort?.field === c.field;
    const ariaSort = active ? (sort.desc ? "descending" : "ascending") : undefined;
    const numeric = this.numeric(c);
    return html`<th scope="col" role="columnheader" aria-sort=${ariaSort} class=${numeric ? "pb-num" : undefined}>
      <button type="button" class="pb-sort" aria-label=${this.props.env.t("table.sort", { column: c.label })} onClick=${() => {
        this.sortBy(c.field);
      }}>
        ${c.label}<span class="pb-sort-mark" aria-hidden="true">${active ? (sort.desc ? " ▼" : " ▲") : ""}</span>
      </button>
    </th>`;
  }

  /** The headings of the cards: on phones there is no row of headings to press. */
  private sortList(columns: readonly ShownColumn[]): ComponentChild {
    const { env } = this.props;
    const sort = this.state.sort;
    const value = sort === undefined ? "" : `${sort.desc ? "-" : "+"}${sort.field}`;
    return html`<div class="pb-sort-list">
      <label for=${this.ids.sort}>${env.t("table.sort_list")}</label>
      <select id=${this.ids.sort} class="pb-input" value=${value} onChange=${(event: Event) => {
        const chosen = (event.currentTarget as HTMLSelectElement).value;
        this.setState({ sort: chosen === "" ? undefined : { field: chosen.slice(1), desc: chosen.startsWith("-") }, page: 0 });
      }}>
        <option value="">${env.t("table.sort_none")}</option>
        ${columns.map((c) => html`<option value=${`+${c.field}`}>${env.t("table.sort_up", { column: c.label })}</option><option value=${`-${c.field}`}>${env.t("table.sort_down", { column: c.label })}</option>`)}
      </select>
    </div>`;
  }

  /** The shell's file dialog for a file column of the entry being edited. */
  private async replaceFile(column: string): Promise<void> {
    const { env } = this.props;
    try {
      const file = await env.hub.client.files.pick();
      this.setState((state) =>
        state.editing === undefined
          ? {}
          : { editing: { ...state.editing, files: { ...state.editing.files, [column]: { id: file.attachmentId, name: file.name, bytes: file.bytes } } }, failure: undefined },
      );
      env.announce(env.t("form.file_added", { name: file.name, size: fileSize(file.bytes, env.locale) }));
    } catch (error) {
      const code = typeof error === "object" && error !== null && "code" in error ? error.code : undefined;
      if (code === "media_cancelled" || code === "cancelled") return;
      if (isKilled(error)) env.killed();
      this.setState({ failure: errorKey(error, "error.generic") });
    }
  }

  /** A photo or file value: the file's name, size, check status and download; a photo as text. */
  private cell(row: DataRow, c: ShownColumn): ComponentChild {
    const value = row[c.field];
    if (c.column?.type === "file" && typeof value === "string" && value !== "") {
      return html`<${FileEntry} key=${value} id=${value} label=${c.label} env=${this.props.env} />`;
    }
    return this.text(row, c);
  }

  private fileEditCell(row: DataRow, c: ShownColumn, column: Column): ComponentChild {
    const { env } = this.props;
    const picked = this.state.editing?.files?.[column.name];
    return html`<td role="cell" data-label=${c.label}>
      ${picked === undefined ? this.cell(row, c) : html`<span class="pb-file-name">${picked.name}</span> <span class="pb-help">${fileSize(picked.bytes, env.locale)}</span>`}
      <button type="button" class="pb-button" disabled=${this.state.busy || env.isKilled} aria-label=${`${c.label}: ${env.t("form.file_repick")}`} onClick=${() => void this.replaceFile(column.name)}>${env.t("form.file_repick")}</button>
    </td>`;
  }

  private editRow(row: DataRow, columns: readonly ShownColumn[]): ComponentChild {
    const { env } = this.props;
    const editing = this.state.editing;
    if (editing === undefined) return null;
    return html`<tr role="row" class="pb-row-editing">
      ${columns.map((c) => {
        if (c.column?.type === "file") return this.fileEditCell(row, c, c.column);
        if (c.column === undefined || c.column.type === "photo") {
          return html`<td role="cell" data-label=${c.label}>${this.text(row, c)}</td>`;
        }
        const column = c.column;
        const invalid = column.name in editing.errors;
        return html`<td role="cell" data-label=${c.label}>
          ${columnInput({
            id: `${this.ids.title}-edit-${column.name}`,
            column,
            value: editing.drafts[column.name] ?? "",
            invalid,
            describedBy: undefined,
            label: c.label,
            t: env.t,
            disabled: this.state.busy,
            onChange: (value) => {
              this.setState((state) => (state.editing === undefined ? {} : { editing: { ...state.editing, drafts: { ...state.editing.drafts, [column.name]: value } } }));
            },
          })}
        </td>`;
      })}
      <td role="cell" class="pb-actions">
        <button type="button" class="pb-button pb-button-primary" disabled=${this.state.busy} onClick=${() => void this.save()}>${env.t("table.save")}</button>
        <button type="button" class="pb-button" disabled=${this.state.busy} onClick=${() => {
          this.setState({ editing: undefined, failure: undefined });
        }}>${env.t("table.cancel")}</button>
      </td>
    </tr>`;
  }

  private row(row: DataRow, columns: readonly ShownColumn[], index: number, editable: boolean): ComponentChild {
    const { env } = this.props;
    const id = rowId(row);
    if (editable && id !== undefined && this.state.editing?.id === id) {
      return this.editRow(row, columns);
    }
    const name = columns[0] === undefined ? String(index + 1) : this.text(row, columns[0]) || String(index + 1);
    let actions: ComponentChild = null;
    const action = this.props.block.action;
    if (action !== undefined && !env.isKilled) {
      actions = html`<td role="cell" class="pb-actions">
        <button type="button" class="pb-button" disabled=${this.state.busy} aria-label=${env.t("table.action_row", { action: action.label, n: name })} onClick=${() => void this.runAction(action, row)}>${action.label}</button>
      </td>`;
    } else if (editable && id !== undefined) {
      actions =
        this.state.confirming === id
          ? html`<td role="cell" class="pb-actions">
              <span class="pb-confirm-text">${env.t("table.confirm_delete")}</span>
              <button type="button" class="pb-button pb-button-danger" disabled=${this.state.busy} onClick=${() => void this.remove(id)}>${env.t("table.confirm_yes")}</button>
              <button type="button" class="pb-button" disabled=${this.state.busy} onClick=${() => {
                this.setState({ confirming: undefined });
              }}>${env.t("table.confirm_no")}</button>
            </td>`
          : html`<td role="cell" class="pb-actions">
              <button type="button" class="pb-button" aria-label=${env.t("table.edit_row", { n: name })} onClick=${() => {
                this.startEdit(row);
              }}>${env.t("table.edit")}</button>
              <button type="button" class="pb-button pb-button-quiet" aria-label=${env.t("table.delete_row", { n: name })} onClick=${() => {
                this.setState({ confirming: id, editing: undefined, message: "" });
              }}>${env.t("table.delete")}</button>
            </td>`;
    }
    return html`<tr role="row">
      ${columns.map((c, i) => {
        if (c.column?.type === "file") {
          return i === 0
            ? html`<th scope="row" role="rowheader" data-label=${c.label}>${this.cell(row, c)}</th>`
            : html`<td role="cell" data-label=${c.label}>${this.cell(row, c)}</td>`;
        }
        const numeric = this.numeric(c);
        const text = this.text(row, c);
        // "INV-00251" and "C-0036" stay on one line.
        const kind = numeric ? "pb-num" : /^(?=.*\d)[\p{L}\d]+(?:[-/.][\p{L}\d]+)+$/u.test(text) && text.length <= 20 ? "pb-code" : undefined;
        return i === 0 ? html`<th scope="row" role="rowheader" class=${kind} data-label=${c.label}>${text}</th>` : html`<td role="cell" class=${kind} data-label=${c.label}>${text}</td>`;
      })}
      ${actions}
    </tr>`;
  }

  override render(): ComponentChild {
    const { block, env } = this.props;
    const columns = this.columns();
    const title = block.title ?? tableOfSource(env.screens, block.source)?.label ?? block.source;
    const pending = this.stateView();
    const editable = this.editable();
    const { rows: filtered, ignored } = this.filtered();
    const rows = this.visibleRows(filtered, columns);
    const pageSize = block.pageSize ?? 25;
    const pages = Math.max(1, Math.ceil(rows.length / pageSize));
    const page = Math.min(this.state.page, pages - 1);
    const shown = rows.slice(page * pageSize, (page + 1) * pageSize);
    const searching = this.state.query.trim() !== "";

    // A search or filter hides entries: the person chooses what the file holds, before the download.
    const appTable = tableOfSource(env.screens, block.source) !== undefined;
    const narrowed = block.export === true && this.state.status === "ready" && (searching || filtered.length < this.state.rows.length || (appTable && (Object.keys(this.whole()?.where ?? {}).length > 0 || this.incomplete())));
    const shownPossible = !appTable || this.shownIds(rows) !== undefined;
    const scope = this.scopeOf(rows, narrowed);
    const total = this.total(filtered.length);
    const number = (n: number): string | number => (n > 999 ? formatNumber(n, env.locale) : n);
    const searchable = block.search ?? true;

    let body: ComponentChild;
    if (pending !== undefined) {
      body = pending;
    } else if (rows.length === 0 && this.waiting()) {
      body = html`<${Loading} env=${env} />`;
    } else if (rows.length === 0) {
      body = html`<${Empty} text=${env.t(searching && filtered.length > 0 ? "empty.search" : filtered.length < this.state.rows.length ? "empty.filter" : searching ? "empty.search" : "empty.rows")} />`;
    } else {
      // Wider than its card at times: reachable and named, so that it can be scrolled with the keyboard.
      body = html`${rows.length > 1 ? this.sortList(columns) : null}<div class="pb-table-wrap" tabindex="0" role="region" aria-label=${env.t("table.region", { title })}>
          <table class="pb-table pb-table-cards" role="table">
            <thead role="rowgroup">
              <tr role="row">
                ${columns.map((c) => this.headerCell(c))}
                ${editable || (block.action !== undefined && !env.isKilled) ? html`<th scope="col" role="columnheader"><span class="pb-visually-hidden">${env.t("table.actions")}</span></th>` : null}
              </tr>
            </thead>
            <tbody role="rowgroup">
              ${shown.map((row, i) => this.row(row, columns, page * pageSize + i, editable))}
            </tbody>
          </table>
        </div>
        ${pages > 1
          ? html`<nav class="pb-pager" aria-label=${title}>
              <button type="button" class="pb-button" disabled=${page === 0} onClick=${() => {
                this.setState({ page: page - 1 });
              }}>${env.t("table.prev")}</button>
              <span>${env.t("table.page", { page: page + 1, pages })}</span>
              <button type="button" class="pb-button" disabled=${page >= pages - 1} onClick=${() => {
                this.setState({ page: page + 1 });
              }}>${env.t("table.next")}</button>
            </nav>`
          : null}`;
    }

    return html`<section class="pb-card pb-table-block" aria-labelledby=${this.ids.title}>
      <div class="pb-card-head">
        <${env.heading(1)} class="pb-card-title" id=${this.ids.title}>${title}<//>
        ${this.state.status === "ready"
          ? html`<span class="pb-count">${total !== undefined && !searching ? env.t("table.count_latest", { count: number(rows.length), total: number(total) }) : rows.length === 1 ? env.t("table.count_one") : env.t("table.count", { count: number(rows.length) })}</span>`
          : null}
      </div>
      ${searchable || block.export === true
        ? html`<div class="pb-toolbar">
            ${searchable
              ? html`<div class="pb-search">
                  <label for=${this.ids.search}>${env.t("table.search")}</label>
                  <input id=${this.ids.search} class="pb-input" type="search" autocomplete="off" aria-describedby=${total === undefined ? undefined : this.ids.part} value=${this.state.query} onInput=${(e: Event) => {
                    this.setState({ query: (e.currentTarget as HTMLInputElement).value, page: 0 });
                  }} />
                  ${total === undefined ? null : html`<span class="pb-help" id=${this.ids.part}>${env.t("table.search_part", { count: number(filtered.length) })}</span>`}
                </div>`
              : null}
            ${narrowed ? this.scopeChoice(rows.length, shownPossible) : null}
            ${block.export === true
              ? html`<button type="button" class="pb-button" aria-describedby=${narrowed ? this.ids.scope : undefined} disabled=${this.state.busy || this.state.status !== "ready" || (!scope.all && rows.length === 0)} onClick=${() => void this.exportCsv(columns, scope)}>${env.t("table.export")}</button>`
              : null}
            ${block.export === true && block.file !== undefined
              ? html`<button type="button" class="pb-button" aria-describedby=${narrowed ? this.ids.scope : undefined} disabled=${this.state.busy || this.state.status !== "ready" || env.isKilled || this.state.asking !== undefined || (!scope.all && rows.length === 0)} onClick=${() => {
                  if (block.file !== undefined) void this.exportFile(block.file, scope, columns[0]);
                }}>${block.file.label}</button>`
              : null}
          </div>`
        : null}
      ${this.asking()}
      ${body}
      <p class="pb-status" id=${this.ids.status} role="status" aria-live="polite">${this.state.message}</p>
      ${this.state.failure === undefined ? null : html`<p class="pb-state pb-state-error" role="alert">${env.t(this.state.failure)}</p>`}
      ${this.notes(ignored)}
      ${this.dataFacts()}
    </section>`;
  }
}
