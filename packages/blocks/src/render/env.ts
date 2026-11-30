/** What every block component gets besides its own definition. */
import type { Row, StoreCountResult, StoreInsertResult, StoreQueryOptions, StoreQueryResult, Where } from "@papaia-studio/sdk";
import { h } from "preact";
import htm from "htm";

import type { ScreensV1, Table } from "../types.js";
import type { DataHub } from "./hub.js";
import type { Locale, Translate } from "./i18n.js";

/** Tagged templates that compile to `h()` calls: no HTML is ever parsed from strings. */
export const html = htm.bind(h);

/** Context handed to the default export of a custom block module. */
export interface CustomBlockContext {
  readonly blockId: string;
  readonly locale: Locale;
  /** True in the builder's preview. */
  readonly editor: boolean;
  /** Rows of a declared source; other sources are refused. */
  rows(source: string): Promise<readonly Readonly<Record<string, unknown>>[]>;
  /** Store access limited to the declared tables; other tables throw. */
  table(name: string): CustomTableAccess;
  /** Shows a short message in the app's status line. */
  announce(message: string): void;
}

/** One app table as seen by a custom block. Writes refresh the other blocks. */
export interface CustomTableAccess {
  query(options?: StoreQueryOptions): Promise<StoreQueryResult>;
  insert(rows: Row | readonly Row[]): Promise<StoreInsertResult>;
  update(where: Where, set: Row): Promise<StoreCountResult>;
  delete(where: Where): Promise<StoreCountResult>;
}

/**
 * A custom block module's default export. It may return a cleanup function
 * (or a promise of one) that runs when the block is removed.
 */
export type CustomBlockFunction = (element: HTMLElement, ctx: CustomBlockContext) => unknown;

export type HeadingTag = "h1" | "h2" | "h3" | "h4" | "h5" | "h6";

/** Heading tag for `level` (1 to 6; values outside are clamped). */
export function headingTag(level: number): HeadingTag {
  return `h${String(Math.min(6, Math.max(1, Math.trunc(level))))}` as HeadingTag;
}

export interface Env {
  readonly hub: DataHub;
  readonly screens: ScreensV1;
  readonly locale: Locale;
  readonly t: Translate;
  readonly editor: boolean;
  readonly floor: boolean;
  /**
   * Tag for a heading `depth` levels below the screen title (0 = the title
   * itself), shifted by `RenderOptions.headingOffset`; never deeper than h6.
   */
  heading(depth: number): HeadingTag;
  readonly modules: Readonly<Record<string, CustomBlockFunction | { default: CustomBlockFunction }>>;
  /** Short message for the app-wide polite live region. */
  announce(message: string): void;
  /** The whole app was switched off (kill switch): every block stops writing. */
  killed(): void;
  readonly isKilled: boolean;
}

export function tableByName(screens: ScreensV1, name: string | undefined): Table | undefined {
  return name === undefined ? undefined : screens.tables?.find((t) => t.name === name);
}

/** Table behind a source, when the source is one of the app's tables. */
export function tableOfSource(screens: ScreensV1, sourceId: string): Table | undefined {
  const source = screens.sources?.[sourceId];
  return source?.kind === "table" ? tableByName(screens, source.table) : undefined;
}

/** Display label of a field: the column label for app tables, else the field name. */
export function fieldLabel(screens: ScreensV1, sourceId: string, field: string): string {
  return tableOfSource(screens, sourceId)?.columns.find((c) => c.name === field)?.label ?? field;
}

let counter = 0;
/** Unique id prefix for label/description pairs. */
export function uid(prefix: string): string {
  counter += 1;
  return `pb-${prefix}-${String(counter)}`;
}
