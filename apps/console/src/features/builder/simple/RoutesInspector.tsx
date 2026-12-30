/**
 * Acceptance routes of a document block (ADR-0112): routes in the order they are
 * checked, each with its own limits, and for each number the field that holds
 * its unit, entered once for all routes.
 */
import { type ReactNode, useRef, useState } from "react";

import { Button, IconButton } from "../../../components/Button";
import { SelectField, TextField } from "../../../components/Form";
import { useI18n } from "../../../i18n";
import { focusEntry, useEditor } from "./context";
import { NumberText, usePatch } from "./fields";
import { type AcceptanceRoute, type Column, compact, type DocumentBlock, findTable, isNumberType, MAX_DOCUMENT_FIELDS, MAX_ROUTES, newRoute, newRouteLimit, ROUTE_TONES, type RouteLimit, type RouteTone, withUnit } from "./model";
import { fieldId, RequiredText } from "./RequiredText";

const nameOf = (column: Column): string => column.label ?? column.name;

/** Until the author names a unit no value fits: the result stays open instead of wrong. */
const NO_UNIT = "?";

function RouteUnitFields({ block, columns }: { readonly block: DocumentBlock; readonly columns: readonly Column[] }): ReactNode {
  const { t } = useI18n();
  const patch = usePatch(block);
  const limits = (block.routes?.routes ?? []).flatMap((r) => r.limits);
  const holders = columns.filter((c) => c.type === "text" || c.type === "choice");
  const numbers = columns.filter((c) => isNumberType(c.type) && limits.some((l) => l.field === c.name));
  return numbers.map((column) => {
    const field = nameOf(column);
    const holder = block.fields.find((f) => f.column === column.name)?.unitColumn;
    const unit = limits.find((l) => l.field === column.name)?.unit ?? NO_UNIT;
    return (
      <div key={column.name}>
        <SelectField
          label={t("simple.document.unitFor", { field })}
          hint={t("simple.document.unitHint")}
          value={holder ?? ""}
          emptyLabel={t("simple.document.unitNone")}
          options={holders.map((c) => ({ value: c.name, label: nameOf(c) }))}
          onChange={(v) => {
            patch(t("simple.document.unitFor", { field }), withUnit(block, column.name, v === "" ? undefined : v, unit));
          }}
        />
        {holder === undefined ? null : (
          <RequiredText
            label={t("simple.document.unitOf", { field })}
            hint={t("simple.document.unitOfHint")}
            value={unit}
            maxLength={20}
            onCommit={(v) => {
              patch(t("simple.document.unitOf", { field }), withUnit(block, column.name, holder, v));
            }}
          />
        )}
      </div>
    );
  });
}

function LimitRow({ block, route, limit, numbers, onChange, onRemove }: {
  readonly block: DocumentBlock;
  readonly route: number;
  readonly limit: RouteLimit;
  readonly numbers: readonly Column[];
  readonly onChange: (next: RouteLimit) => void;
  readonly onRemove: () => void;
}): ReactNode {
  const { t } = useI18n();
  const column = numbers.find((c) => c.name === limit.field);
  const label = column === undefined ? limit.field : nameOf(column);
  const taken = new Set((block.routes?.routes[route]?.limits ?? []).map((l) => l.field));
  return (
    <li className="simple-rule" aria-label={label}>
      <SelectField
        label={t("simple.document.routeLimitField")}
        value={limit.field}
        options={[
          ...numbers.map((c) => ({ value: c.name, label: nameOf(c), disabled: c.name !== limit.field && taken.has(c.name) })),
          ...(column === undefined ? [{ value: limit.field, label: t("simple.inspector.unknownField", { name: limit.field }) }] : []),
        ]}
        onChange={(v) => {
          // The bounds stay; a unit comes from the new field.
          onChange(compact({ ...newRouteLimit(block, v), ...(limit.max === undefined && limit.min === undefined ? {} : { max: limit.max, min: limit.min }) }));
        }}
      />
      <NumberText id={fieldId(block.id, "routes", route, limit.field, "max")} label={t("simple.document.routeMax")} value={limit.max} onCommit={(max) => { onChange(compact({ ...limit, max })); }} />
      <NumberText id={fieldId(block.id, "routes", route, limit.field, "min")} label={t("simple.document.routeMin")} value={limit.min} onCommit={(min) => { onChange(compact({ ...limit, min })); }} />
      {limit.unit === undefined ? null : <p className="meta">{t("simple.document.routeUnit", { unit: limit.unit })}</p>}
      {/* A route without limits would take everything: the last one stays. */}
      <IconButton icon="trash-2" size="sm" label={t("simple.document.routeLimitRemove", { field: label })} disabled={taken.size <= 1} onClick={onRemove} />
    </li>
  );
}

function RouteEntry({ block, index, route, numbers, fresh, onChange, onMove, onRemove }: {
  readonly block: DocumentBlock;
  readonly index: number;
  readonly route: AcceptanceRoute;
  readonly numbers: readonly Column[];
  readonly fresh: boolean;
  readonly onChange: (next: AcceptanceRoute) => void;
  readonly onMove: (to: number) => void;
  readonly onRemove: () => void;
}): ReactNode {
  const { t } = useI18n();
  const count = block.routes?.routes.length ?? 0;
  const limitList = useRef<HTMLOListElement>(null);
  const limitAdder = useRef<HTMLButtonElement>(null);
  const free = numbers.find((c) => !route.limits.some((l) => l.field === c.name));
  const setLimits = (limits: readonly RouteLimit[]): void => {
    onChange({ ...route, limits });
  };
  return (
    <li aria-label={t("simple.document.routeN", { n: index + 1, name: route.name })}>
      <details className={`simple-command simple-rule--${route.tone}`} open={fresh}>
        <summary>
          <span className="simple-command__phrase">{`${String(index + 1)}. ${route.name}`}</span> <span className="meta">{t(`simple.document.routeTones.${route.tone}`)}</span>
        </summary>
        <div className="simple-command__body">
          <RequiredText id={fieldId(block.id, "routes", index, "name")} label={t("simple.document.routeName")} value={route.name} maxLength={80} onCommit={(name) => { onChange({ ...route, name }); }} />
          <SelectField label={t("simple.document.routeTone")} value={route.tone} options={ROUTE_TONES.map((tone) => ({ value: tone, label: t(`simple.document.routeTones.${tone}`) }))} onChange={(v) => { onChange(compact({ ...route, tone: v as RouteTone, price: v === "warn" ? route.price : undefined })); }} />
          {route.tone === "warn" ? (
            <TextField label={t("simple.document.routePrice")} hint={t("simple.document.routePriceHint")} value={route.price ?? ""} maxLength={60} onChange={(v) => { onChange(compact({ ...route, price: v === "" ? undefined : v })); }} />
          ) : null}
          <fieldset className="simple-fieldset">
            <legend>{t("simple.document.routeLimits", { name: route.name })}</legend>
            <ol ref={limitList} className="simple-rules">
              {route.limits.map((limit, l) => (
                <LimitRow
                  key={limit.field}
                  block={block}
                  route={index}
                  limit={limit}
                  numbers={numbers}
                  onChange={(next) => { setLimits(route.limits.map((x, j) => (j === l ? next : x))); }}
                  onRemove={() => {
                    setLimits(route.limits.filter((_, j) => j !== l));
                    focusEntry(() => limitList.current, l, () => limitAdder.current);
                  }}
                />
              ))}
            </ol>
            <Button ref={limitAdder} size="sm" icon="plus" disabled={free === undefined || route.limits.length >= MAX_DOCUMENT_FIELDS} onClick={() => { if (free !== undefined) setLimits([...route.limits, newRouteLimit(block, free.name)]); }}>
              {t("simple.document.routeLimitAdd")}
            </Button>
          </fieldset>
          <span className="simple-rule__actions">
            <IconButton icon="arrow-up" size="sm" label={t("simple.document.routeUp", { name: route.name })} disabled={index === 0} onClick={() => { onMove(index - 1); }} />
            <IconButton icon="arrow-down" size="sm" label={t("simple.document.routeDown", { name: route.name })} disabled={index === count - 1} onClick={() => { onMove(index + 1); }} />
            <IconButton icon="trash-2" size="sm" label={t("simple.document.routeRemove", { name: route.name })} onClick={onRemove} />
          </span>
        </div>
      </details>
    </li>
  );
}

export function RoutesInspector({ block }: { readonly block: DocumentBlock }): ReactNode {
  const { t } = useI18n();
  const { screens, announce } = useEditor();
  const patch = usePatch(block);
  const list = useRef<HTMLOListElement>(null);
  const adder = useRef<HTMLButtonElement>(null);
  const [fresh, setFresh] = useState<number | undefined>(undefined);
  const { routes } = block;
  if (routes === undefined) return null;
  const columns = (findTable(screens, block.table)?.columns ?? []).filter((c) => block.fields.some((f) => f.column === c.name));
  const numbers = columns.filter((c) => isNumberType(c.type));
  const set = (next: readonly AcceptanceRoute[]): void => {
    patch(t("simple.document.routes"), { routes: { ...routes, routes: next } });
  };
  const move = (from: number, to: number): void => {
    const next = [...routes.routes];
    const [moved] = next.splice(from, 1);
    if (moved === undefined) return;
    next.splice(to, 0, moved);
    set(next);
  };
  return (
    <fieldset className="simple-fieldset">
      <legend>{t("simple.document.routes")}</legend>
      <details>
        <summary>{t("simple.document.routesHelp")}</summary>
        <p className="meta">{t("simple.document.routesHelpText")}</p>
      </details>
      <TextField label={t("simple.document.routesTitle")} value={routes.title ?? ""} maxLength={120} onChange={(v) => { patch(t("simple.document.routesTitle"), { routes: compact({ ...routes, title: v === "" ? undefined : v }) }); }} />
      {routes.routes.length === 0 ? <p role="status">{t("simple.document.routesEmpty")}</p> : null}
      <ol ref={list} className="simple-rules">
        {routes.routes.map((route, i) => (
          <RouteEntry
            key={i}
            block={block}
            index={i}
            route={route}
            numbers={numbers}
            fresh={fresh === i}
            onChange={(next) => { set(routes.routes.map((r, j) => (j === i ? next : r))); }}
            onMove={(to) => { move(i, to); }}
            onRemove={() => {
              set(routes.routes.filter((_, j) => j !== i));
              announce?.(t("simple.removedAnnounce", { name: route.name }));
              focusEntry(() => list.current, i, () => adder.current);
            }}
          />
        ))}
      </ol>
      <Button
        ref={adder}
        size="sm"
        icon="plus"
        disabled={routes.routes.length >= MAX_ROUTES || numbers.length === 0}
        onClick={() => {
          setFresh(routes.routes.length);
          set([...routes.routes, newRoute(block, columns, t("simple.document.routeDefault", { n: routes.routes.length + 1 }))]);
        }}
      >
        {t("simple.document.routeAdd")}
      </Button>
      <RouteUnitFields block={block} columns={columns} />
    </fieldset>
  );
}
