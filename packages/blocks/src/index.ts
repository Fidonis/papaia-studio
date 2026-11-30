/**
 * `@papaia-studio/blocks`: the vetted block runtime of papaia Studio (ADR-0058).
 *
 * - `validateScreens` checks an `app.screens.json` against the contract;
 * - `deriveManifestSpec` turns it into the manifest permissions and store;
 * - `renderApp` renders it with Preact inside the app sandbox;
 * - `starterScreens` (example apps), `neutralScreens` (neutral starting points)
 *   and `sampleClient` serve the builder (starters, preview).
 */
export type {
  AskBlock,
  Block,
  BlockType,
  ChartAggregate,
  ChartBlock,
  ChartKind,
  ChecklistBlock,
  ChecklistPeriod,
  Column,
  ColumnType,
  CustomBlock,
  DataClass,
  DocumentsBlock,
  FormBlock,
  FormField,
  HeadingBlock,
  KpiAggregate,
  KpiBlock,
  KpiFormat,
  PageBlock,
  ParamBinding,
  Screen,
  ScreenMode,
  ScreensV1,
  Source,
  Table,
  TableBlock,
  TableColumnRef,
  TableSource,
  TextBlock,
  ToolSource,
  ViewSource,
  Width,
  WorkflowBlock,
  WorkflowField,
  WorkflowFieldType,
} from "./types.js";
export { BLOCK_TYPES, COLUMN_TYPES, DATA_CLASSES, WIDTHS } from "./types.js";
export { validateScreens } from "./validate.js";
export type { ValidationIssue, ValidationResult } from "./validate.js";
export { deriveManifestSpec, effectiveTableClass, storeColumnType } from "./derive.js";
export type { DerivedPermission, ManifestSpecPart, StoreColumnSpec, StoreColumnType, StoreTableSpec, ToolPermissionSpec, FlowPermissionSpec } from "./derive.js";
export { renderApp } from "./render/app.js";
export type { AppHandle, EditorOptions, RenderOptions } from "./render/app.js";
export type { CustomBlockContext, CustomBlockFunction, CustomTableAccess } from "./render/env.js";
export { starterScreens } from "./starters.js";
export type { StarterKind, StarterOptions } from "./starters.js";
export { neutralScreens } from "./neutral.js";
export type { NeutralField, NeutralOptions } from "./neutral.js";
export { sampleClient } from "./sample.js";
export type { SampleClientOptions } from "./sample.js";
export { bootBlockApp, screensModule, SCREENS_MODULE } from "./boot.js";
export type { BootOptions } from "./boot.js";
export { VERSION } from "./version.js";
