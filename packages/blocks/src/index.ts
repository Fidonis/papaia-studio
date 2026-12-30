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
  AskUnanswered,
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
  DataScalar,
  DateRange,
  DateRangeName,
  Display,
  DisplayTheme,
  DocumentArticles,
  DocumentBlock,
  DocumentCheck,
  DocumentCheckKind,
  DocumentField,
  DocumentInput,
  DocumentLimits,
  DocumentRoutes,
  DocumentsBlock,
  ExportFile,
  FieldFormat,
  FieldFormatKind,
  FieldLookup,
  FileColumn,
  FileCondition,
  FileDateFormat,
  FileDelimiter,
  FileEncoding,
  FileLookup,
  FilterBlock,
  FilterControl,
  FilterDefault,
  FilterField,
  FormBlock,
  FormField,
  HeadingBlock,
  KpiAggregate,
  KpiBlock,
  KpiCompare,
  KpiFormat,
  KpiSpark,
  LimitRule,
  LimitTone,
  PageBlock,
  ParamBinding,
  Period,
  AssignmentsBlock,
  AcceptanceRoute,
  AssignmentStepDef,
  RequestsBlock,
  RouteLimit,
  RouteTone,
  TableRight,
  Screen,
  ScreenMode,
  ScreensV1,
  Source,
  StatusBlock,
  StatusOp,
  StatusRule,
  StatusTone,
  Table,
  TableBlock,
  TableColumnRef,
  TableSource,
  TextBlock,
  ToolSource,
  ViewSource,
  Voice,
  VoiceAction,
  VoiceCommand,
  VoiceLanguage,
  Width,
  WorkflowBlock,
  WorkflowField,
  WorkflowFieldType,
} from "./types.js";
export { BLOCK_TYPES, CHECK_STATES, COLUMN_TYPES, DATA_CLASSES, DATE_RANGE_NAMES, FIELD_FORMAT_KINDS, FILE_DATE_FORMATS, FILE_ENCODINGS, LIMIT_STATES, PERIODS, WIDTHS } from "./types.js";
export { DISPLAY_REFUSED_BLOCKS, DISPLAY_REFUSED_OPTIONS, validateScreens } from "./validate.js";
export { unfilledTables } from "./derive.js";
export { foldPhrase } from "./phrases.js";
export type { ValidationIssue, ValidationResult } from "./validate.js";
export { deriveManifestSpec, effectiveTableClass, storeColumnType } from "./derive.js";
export type { DerivedPermission, ManifestSpecPart, StoreColumnSpec, StoreColumnType, StoreTableSpec, ToolPermissionSpec, FlowPermissionSpec } from "./derive.js";
export { checkDangerousGoods } from "./checks/dangerous-goods.js";
export { checkHazardousWaste } from "./checks/hazardous-waste.js";
export { judge } from "./checks/limits.js";
export { judgeRoutes } from "./checks/routes.js";
export type { RouteCheck, RouteVerdict, RoutesResult } from "./checks/routes.js";
export type { CheckInput, CheckResult, CheckSign, CheckState } from "./checks/engine.js";
export { renderApp } from "./render/app.js";
export type { AppHandle, EditorOptions, RenderOptions } from "./render/app.js";
export type { CustomBlockContext, CustomBlockFunction, CustomTableAccess } from "./render/env.js";
export { STARTER_KINDS, starterScreens, TEMPLATE_KINDS } from "./starters.js";
export type { StarterKind, TemplateKind, StarterOptions } from "./starters.js";
export { NEUTRAL_KINDS, neutralScreens } from "./neutral.js";
export type { NeutralField, NeutralKind, NeutralOptions } from "./neutral.js";
export { sampleClient } from "./sample.js";
export type { SampleClientOptions } from "./sample.js";
export { bootBlockApp, screensModule, SCREENS_MODULE } from "./boot.js";
export type { BootOptions } from "./boot.js";
export { VERSION } from "./version.js";
export { betterOf, namesCosts } from "./better.js";
export type { Better } from "./better.js";
