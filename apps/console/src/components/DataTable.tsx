/**
 * Data table for every list in the console.
 *
 * Features: sorting (client-side by `sortValue`, or server-side when
 * `onSortChange` is given), a quick filter (client-side or controlled),
 * column visibility (remembered per viewer when `storageKey` is set), row
 * selection with bulk actions, client pagination (`pageSize`) or server
 * pagination with page tokens (`pagination`, see lib/pageTokens), loading
 * skeletons, error and empty states, and a sticky header.
 *
 * Accessibility: a real `<table>` with a caption, `scope` on headers,
 * `aria-sort` on the sorted column, sort controls as buttons, selection as
 * labelled checkboxes, and a polite status with the number of results.
 * Rows are not clickable as a whole for keyboard users; put a link in the
 * row-header cell instead (pointer users may still click the row via
 * `onRowClick`).
 */
import { classes } from "@papaia/kit";
import { type ReactNode, useId, useMemo, useState } from "react";

import { useI18n } from "../i18n";
import { cx } from "../lib/cx";
import { readPreference, writePreference } from "../lib/storage";
import { Checkbox, Input } from "./Form";
import { DropdownMenu } from "./DropdownMenu";
import { kitPattern } from "../i18n/kit";
import { EmptyState, EmptyView, ErrorState, LoadTimeout, Skeleton, useLoadStages } from "./Feedback";
import { Icon } from "./Icon";
import type { IllustrationName } from "./Illustration";
import { Pagination, TokenPagination, type TokenPaginationProps } from "./Pagination";

export interface Column<Row> {
  readonly id: string;
  readonly header: string;
  readonly cell: (row: Row) => ReactNode;
  /**
   * Value used for sorting; providing it makes the column sortable. With
   * server-side sorting (`onSortChange`) it only marks the column sortable.
   */
  readonly sortValue?: (row: Row) => string | number | null | undefined;
  /** Text searched by the quick filter. */
  readonly filterValue?: (row: Row) => string;
  readonly align?: "start" | "end" | "center";
  /** CSS width, e.g. "8rem". */
  readonly width?: string;
  /** Whether the column can be hidden (default: true, except row headers). */
  readonly hideable?: boolean;
  readonly defaultHidden?: boolean;
  /** Render the cell as `<th scope="row">` (the row's name). */
  readonly rowHeader?: boolean;
  /** Monospace and tabular numbers. */
  readonly numeric?: boolean;
}

export interface SortState {
  readonly column: string;
  readonly direction: "asc" | "desc";
}

export interface DataTableProps<Row> {
  /** Accessible name of the table; visible when `showCaption`. */
  readonly caption: string;
  readonly showCaption?: boolean;
  readonly columns: readonly Column<Row>[];
  readonly rows: readonly Row[] | undefined;
  readonly getRowId: (row: Row) => string;
  /** Name of a row for its selection checkbox ("Select Purchase requests"). Defaults to the id. */
  readonly getRowLabel?: (row: Row) => string;
  readonly loading?: boolean;
  readonly error?: unknown;
  readonly onRetry?: () => void;
  readonly emptyTitle?: string;
  readonly emptyText?: string;
  /**
   * Empty state of pattern 6 instead of the panel: one sentence what appears
   * here; `emptyAction` is its one action. `emptyTitle`, `emptyText` and
   * `emptyIllustration` are then not used.
   */
  readonly emptySentence?: string;
  readonly emptyAction?: ReactNode;
  readonly emptyIllustration?: IllustrationName;
  /** Initial client-side sort. */
  readonly defaultSort?: SortState;
  /** Controlled sort; with `onSortChange` the rows are expected sorted by the server. */
  readonly sort?: SortState | null;
  readonly onSortChange?: (sort: SortState | null) => void;
  /** Show the quick filter. */
  readonly filterable?: boolean;
  readonly filterPlaceholder?: string;
  /** Controlled filter text; with `onFilterChange` the server filters. */
  readonly filter?: string;
  readonly onFilterChange?: (value: string) => void;
  /** Extra controls in the toolbar (selects, buttons). */
  readonly toolbar?: ReactNode;
  readonly selectable?: boolean;
  readonly selected?: ReadonlySet<string>;
  readonly onSelectedChange?: (selected: ReadonlySet<string>) => void;
  /** Actions for the selected rows, shown in the toolbar while rows are selected. */
  readonly bulkActions?: (selected: ReadonlySet<string>) => ReactNode;
  /** Client-side pagination. */
  readonly pageSize?: number;
  /** Server-side pagination with page tokens. */
  readonly pagination?: TokenPaginationProps;
  readonly onRowClick?: (row: Row) => void;
  readonly density?: "compact" | "comfortable";
  /** Remember column visibility under this key (per viewer, browser storage). */
  readonly storageKey?: string;
  /** Limit the height so the header sticks inside the table's own scroll area. */
  readonly maxHeight?: string;
  readonly rowClassName?: (row: Row) => string | undefined;
}

function compare(a: string | number | null | undefined, b: string | number | null | undefined, collator: Intl.Collator): number {
  if (a === b) return 0;
  if (a === null || a === undefined) return 1;
  if (b === null || b === undefined) return -1;
  if (typeof a === "number" && typeof b === "number") return a - b;
  return collator.compare(String(a), String(b));
}

function initialHidden<Row>(columns: readonly Column<Row>[], storageKey: string | undefined): ReadonlySet<string> {
  if (storageKey !== undefined) {
    const raw = readPreference(`table.${storageKey}.hidden`);
    if (raw !== undefined) return new Set(raw.split(",").filter((c) => columns.some((col) => col.id === c)));
  }
  return new Set(columns.filter((c) => c.defaultHidden === true).map((c) => c.id));
}

export function DataTable<Row>(props: Readonly<DataTableProps<Row>>): ReactNode {
  const {
    caption, showCaption = false, columns, rows, getRowId, getRowLabel, loading = false, error, onRetry, emptyTitle, emptyText, emptySentence, emptyAction,
    emptyIllustration, defaultSort, sort: controlledSort, onSortChange, filterable = false, filterPlaceholder, filter: controlledFilter,
    onFilterChange, toolbar, selectable = false, selected: controlledSelected, onSelectedChange, bulkActions, pageSize, pagination,
    onRowClick, density = "comfortable", storageKey, maxHeight, rowClassName,
  } = props;
  const tr = useI18n();
  const { t, tp, locale } = tr;
  const id = useId();
  const [localSort, setLocalSort] = useState<SortState | null>(defaultSort ?? null);
  const [localFilter, setLocalFilter] = useState("");
  const [localSelected, setLocalSelected] = useState<ReadonlySet<string>>(new Set());
  const [hidden, setHidden] = useState<ReadonlySet<string>>(() => initialHidden(columns, storageKey));
  const [page, setPage] = useState(1);

  const serverSort = onSortChange !== undefined;
  const serverFilter = onFilterChange !== undefined;
  const sort = controlledSort === undefined ? localSort : controlledSort;
  const filter = controlledFilter ?? localFilter;
  const selected = controlledSelected ?? localSelected;
  const setSelected = (next: ReadonlySet<string>): void => {
    if (controlledSelected === undefined) setLocalSelected(next);
    onSelectedChange?.(next);
  };

  const visible = columns.filter((c) => !hidden.has(c.id));
  const collator = useMemo(() => new Intl.Collator(locale, { numeric: true, sensitivity: "base" }), [locale]);

  const processed = useMemo(() => {
    let list = [...(rows ?? [])];
    const needle = filter.trim().toLowerCase();
    if (!serverFilter && needle !== "") {
      list = list.filter((row) =>
        columns.some((c) => (c.filterValue?.(row) ?? (typeof c.sortValue?.(row) === "string" ? String(c.sortValue(row)) : "")).toLowerCase().includes(needle)),
      );
    }
    const sortColumn = sort === null ? undefined : columns.find((c) => c.id === sort.column);
    if (!serverSort && sort !== null && sortColumn?.sortValue !== undefined) {
      const value = sortColumn.sortValue;
      list.sort((a, b) => compare(value(a), value(b), collator) * (sort.direction === "asc" ? 1 : -1));
    }
    return list;
  }, [rows, filter, serverFilter, sort, serverSort, columns, collator]);

  const pages = pageSize === undefined ? 1 : Math.max(1, Math.ceil(processed.length / pageSize));
  const currentPage = Math.min(page, pages);
  const pageRows = pageSize === undefined ? processed : processed.slice((currentPage - 1) * pageSize, currentPage * pageSize);
  const pageIds = pageRows.map(getRowId);
  const selectedOnPage = pageIds.filter((rid) => selected.has(rid)).length;

  const toggleSort = (column: Column<Row>): void => {
    const next: SortState | null =
      sort?.column !== column.id ? { column: column.id, direction: "asc" } : sort.direction === "asc" ? { column: column.id, direction: "desc" } : null;
    if (controlledSort === undefined) setLocalSort(next);
    onSortChange?.(next);
    setPage(1);
  };

  const setFilter = (value: string): void => {
    if (controlledFilter === undefined) setLocalFilter(value);
    onFilterChange?.(value);
    setPage(1);
  };

  const toggleColumn = (columnId: string, show: boolean): void => {
    const next = new Set(hidden);
    if (show) next.delete(columnId);
    else next.add(columnId);
    setHidden(next);
    if (storageKey !== undefined) writePreference(`table.${storageKey}.hidden`, [...next].join(","));
  };

  const hideable = columns.filter((c) => c.hideable ?? c.rowHeader !== true);
  const colCount = visible.length + (selectable ? 1 : 0);
  const showToolbar = filterable || toolbar !== undefined || hideable.length > 0 || (selectable && selected.size > 0);
  const resultCount = processed.length;

  // Pattern 7 for a first load: nothing for 0.3 s, then skeleton rows, after
  // 10 s the kit's "slow" sentence, after 30 s a pattern 8 message with retry.
  const firstLoad = loading && (rows === undefined || rows.length === 0);
  const { stage, retry } = useLoadStages(firstLoad, onRetry);
  let body: ReactNode;
  if (error !== undefined && error !== null) {
    body = (
      <tr>
        <td colSpan={colCount} className="data-table__state">
          <ErrorState error={error} {...(retry === undefined ? {} : { onRetry: retry })} />
        </td>
      </tr>
    );
  } else if (firstLoad && stage === "failed") {
    body = (
      <tr>
        <td colSpan={colCount} className="data-table__state">
          <LoadTimeout {...(retry === undefined ? {} : { onRetry: retry })} />
        </td>
      </tr>
    );
  } else if (firstLoad && stage === "wait") {
    body = null;
  } else if (firstLoad) {
    body = (
      <>
        {Array.from({ length: 5 }, (_, r) => (
          <tr key={`sk-${String(r)}`} className="data-table__skeleton" aria-hidden="true">
            {Array.from({ length: colCount }, (_, c) => (
              <td key={c}>
                <Skeleton width={c === 0 ? "70%" : "50%"} />
              </td>
            ))}
          </tr>
        ))}
        {stage === "slow" ? (
          <tr>
            <td colSpan={colCount} className="data-table__state">
              <p>{kitPattern(locale, "loading_slow")}</p>
            </td>
          </tr>
        ) : null}
      </>
    );
  } else if (pageRows.length === 0 && emptySentence !== undefined && !(filter.trim() !== "" && (rows?.length ?? 0) > 0)) {
    body = (
      <tr>
        <td colSpan={colCount} className="data-table__state">
          <EmptyView sentence={emptySentence} {...(emptyAction === undefined ? {} : { action: emptyAction })} />
        </td>
      </tr>
    );
  } else if (pageRows.length === 0) {
    const filtered = filter.trim() !== "" && (rows?.length ?? 0) > 0;
    body = (
      <tr>
        <td colSpan={colCount} className="data-table__state">
          <EmptyState
            title={filtered ? t("ui.table.noMatchesTitle") : (emptyTitle ?? t("ui.table.emptyTitle"))}
            illustration={filtered ? "search" : (emptyIllustration ?? "empty")}
            {...(filtered
              ? {
                  action: (
                    <button type="button" className="btn btn--secondary btn--sm" onClick={() => { setFilter(""); }}>
                      {t("ui.table.clearFilter")}
                    </button>
                  ),
                }
              : emptyAction === undefined
                ? {}
                : { action: emptyAction })}
          >
            {filtered ? t("ui.table.noMatches") : emptyText}
          </EmptyState>
        </td>
      </tr>
    );
  } else {
    body = pageRows.map((row) => {
      const rowId = getRowId(row);
      const isSelected = selected.has(rowId);
      return (
        <tr
          key={rowId}
          aria-selected={selectable ? isSelected : undefined}
          className={cx(isSelected && "is-selected", onRowClick !== undefined && "is-clickable", rowClassName?.(row))}
          onClick={
            onRowClick === undefined
              ? undefined
              : (event) => {
                  // Clicks on controls inside the row keep their own meaning.
                  if (event.target instanceof Element && event.target.closest("a,button,input,select,textarea,label") !== null) return;
                  onRowClick(row);
                }
          }
        >
          {selectable ? (
            <td className="data-table__select">
              <Checkbox
                hideLabel
                label={t("ui.table.selectRow", { row: getRowLabel?.(row) ?? rowId })}
                checked={isSelected}
                onChange={(checked) => {
                  const next = new Set(selected);
                  if (checked) next.add(rowId);
                  else next.delete(rowId);
                  setSelected(next);
                }}
              />
            </td>
          ) : null}
          {visible.map((c) =>
            c.rowHeader === true ? (
              <th key={c.id} scope="row" className={cx(`align-${c.align ?? "start"}`, c.numeric === true && "is-numeric")}>
                {c.cell(row)}
              </th>
            ) : (
              <td key={c.id} className={cx(`align-${c.align ?? "start"}`, c.numeric === true && "is-numeric")}>
                {c.cell(row)}
              </td>
            ),
          )}
        </tr>
      );
    });
  }

  return (
    <div className={cx("data-table", `data-table--${density}`)}>
      {showToolbar ? (
        <div className="data-table__toolbar">
          {selectable && selected.size > 0 ? (
            <div className="data-table__bulk" role="group" aria-label={t("ui.table.bulkActions")}>
              <span className="data-table__bulk-count">{tp("ui.table.selected", selected.size)}</span>
              {bulkActions?.(selected)}
              <button type="button" className="btn btn--ghost btn--sm" onClick={() => { setSelected(new Set()); }}>
                {t("ui.table.clearSelection")}
              </button>
            </div>
          ) : (
            <>
              {filterable ? (
                <div className="data-table__filter">
                  <label htmlFor={`${id}-filter`} className={classes.srOnly}>
                    {t("ui.table.filterLabel", { table: caption })}
                  </label>
                  <Input
                    id={`${id}-filter`}
                    type="search"
                    icon="search"
                    value={filter}
                    placeholder={filterPlaceholder ?? t("ui.table.filterPlaceholder")}
                    onChange={(e) => {
                      setFilter(e.target.value);
                    }}
                  />
                </div>
              ) : null}
              {toolbar === undefined ? null : <div className="data-table__tools">{toolbar}</div>}
            </>
          )}
          {hideable.length > 0 ? (
            <div className="data-table__columns">
              <DropdownMenu
                label={t("ui.table.columns")}
                triggerText={t("ui.table.columns")}
                triggerIcon="columns-3"
                triggerVariant="ghost"
                triggerSize="sm"
                items={hideable.map((c) => ({
                  type: "checkbox" as const,
                  id: c.id,
                  label: c.header,
                  checked: !hidden.has(c.id),
                  onChange: (checked: boolean) => {
                    toggleColumn(c.id, checked);
                  },
                }))}
              />
            </div>
          ) : null}
        </div>
      ) : null}
      <div
        className={cx("data-table__scroll", maxHeight !== undefined && "data-table__scroll--bounded")}
        style={maxHeight === undefined ? undefined : { maxHeight }}
        // Scrollable regions must be keyboard reachable (axe: scrollable-region-focusable).
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        tabIndex={0}
        role="region"
        aria-labelledby={`${id}-caption`}
      >
        <table className="table" aria-busy={loading || undefined}>
          <caption id={`${id}-caption`} className={showCaption ? "data-table__caption" : classes.srOnly}>
            {caption}
          </caption>
          <thead>
            <tr>
              {selectable ? (
                <th scope="col" className="data-table__select">
                  <Checkbox
                    hideLabel
                    label={t("ui.table.selectAll")}
                    checked={pageIds.length > 0 && selectedOnPage === pageIds.length}
                    indeterminate={selectedOnPage > 0 && selectedOnPage < pageIds.length}
                    disabled={pageIds.length === 0}
                    onChange={(checked) => {
                      const next = new Set(selected);
                      for (const rid of pageIds) {
                        if (checked) next.add(rid);
                        else next.delete(rid);
                      }
                      setSelected(next);
                    }}
                  />
                </th>
              ) : null}
              {visible.map((c) => {
                const sorted = sort?.column === c.id ? sort.direction : undefined;
                const sortable = c.sortValue !== undefined;
                return (
                  <th
                    key={c.id}
                    scope="col"
                    className={cx(`align-${c.align ?? "start"}`, c.numeric === true && "is-numeric")}
                    aria-sort={sorted === undefined ? undefined : sorted === "asc" ? "ascending" : "descending"}
                    style={c.width === undefined ? undefined : { width: c.width }}
                  >
                    {sortable ? (
                      <button
                        type="button"
                        className="data-table__sort"
                        onClick={() => {
                          toggleSort(c);
                        }}
                      >
                        {c.header}
                        <Icon name={sorted === "asc" ? "arrow-up" : sorted === "desc" ? "arrow-down" : "arrow-up-down"} size={13} className={cx("data-table__sort-icon", sorted !== undefined && "is-active")} />
                        <span className={classes.srOnly}>
                          {sorted === undefined ? t("ui.table.sortable") : sorted === "asc" ? t("ui.table.sortedAsc") : t("ui.table.sortedDesc")}
                        </span>
                      </button>
                    ) : (
                      c.header
                    )}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>{body}</tbody>
        </table>
      </div>
      <div className="data-table__footer">
        <p className="data-table__count" role="status">
          {loading ? (firstLoad && (stage === "wait" || stage === "failed") ? "" : kitPattern(locale, "loading")) : pagination === undefined ? tp("ui.table.results", resultCount) : ""}
        </p>
        {pagination !== undefined ? (
          <TokenPagination {...pagination} label={t("ui.pagination.labelFor", { table: caption })} />
        ) : pageSize !== undefined && pages > 1 ? (
          <Pagination page={currentPage} pages={pages} onPage={setPage} label={t("ui.pagination.labelFor", { table: caption })} />
        ) : null}
      </div>
    </div>
  );
}
