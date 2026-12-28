/**
 * Chooses what an emergency stop is aimed at, by name.
 *
 * Nobody has the id of an app at hand in an incident, so the field searches
 * what exists (`GET /killswitches:targets`: names and ids, readable with the
 * kill-switch role alone). A pasted id is looked up as well and shown with its
 * name. An id nothing is known about can still be used, but only on purpose:
 * it is offered as such, and never for a text that merely looks like a name.
 * The search must not stand in the way of a stop: when it fails, ids work.
 */
import { type ReactNode, useState } from "react";

import { useRead } from "../../../api/queries";
import type { KillFoundTarget, KillLevel, KillListedLevel } from "../../../api/types";
import { Combobox } from "../../../components/Combobox";
import type { Option } from "../../../components/Form";
import { type Translator, useI18n } from "../../../i18n";

/** Whether targets of `level` are chosen by name (a scope is a pattern, the tenant is given). */
export function isListed(level: KillLevel): level is KillListedLevel {
  return level !== "scope" && level !== "tenant";
}

const UUID = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/iu;

/** Whether `text` can be an id the server accepts for `level`. */
export function looksLikeId(level: KillListedLevel, text: string): boolean {
  if (level === "app" || level === "release") return UUID.test(text);
  if (level === "source") return /^platform:\S+$/u.test(text);
  return /^\S{1,300}$/u.test(text);
}

function nameOf(tr: Translator, target: KillFoundTarget): string {
  return target.release_number === null ? target.name : tr.t("adminArea.kill.targetVersion", { name: target.name, version: target.release_number });
}

/** What the chosen target is called; the id itself while no name is known. */
export function useTargetName(level: KillLevel, target: string): string {
  const tr = useI18n();
  const listed = isListed(level);
  const found = useRead("killTargets", [listed ? level : "app", target], { enabled: listed && target !== "" });
  const match = listed ? found.data?.items.find((i) => i.id === target) : undefined;
  return match === undefined ? target : nameOf(tr, match);
}

export interface TargetPickerProps {
  readonly level: KillListedLevel;
  /** Chosen id; empty for none. */
  readonly value: string;
  readonly onChange: (target: string) => void;
  readonly error?: string;
}

export function TargetPicker({ level, value, onChange, error }: TargetPickerProps): ReactNode {
  const tr = useI18n();
  const { t } = tr;
  const [text, setText] = useState("");
  const query = text.trim();
  const found = useRead("killTargets", [level, query], { retry: false });
  const name = useTargetName(level, value);
  const items = found.data?.items ?? [];
  const options: Option[] = items.map((i) => ({ value: i.id, label: nameOf(tr, i), ...(i.id === i.name ? {} : { description: i.slug ?? i.id }) }));
  if (query === "" && value !== "" && !items.some((i) => i.id === value)) options.unshift({ value, label: name, ...(name === value ? {} : { description: value }) });
  if (query !== "" && !found.isPending && items.length === 0 && looksLikeId(level, query)) {
    options.push({ value: query, label: t("adminArea.kill.useId", { id: query }), description: t("adminArea.kill.useIdHint") });
  }
  return (
    <div className="stack-xs">
      <Combobox
        label={t("kill.target")}
        hint={t(`adminArea.kill.targetHint.${level}`)}
        options={options}
        value={value === "" ? null : value}
        onChange={(v) => {
          onChange(v ?? "");
        }}
        onQuery={setText}
        loading={found.isPending}
        required
        {...(error === undefined ? {} : { error })}
      />
      {found.isError ? <p className="meta" role="status">{t("adminArea.kill.lookupFailed")}</p> : null}
      {query !== "" && found.data?.more === true ? <p className="meta" role="status">{t("adminArea.kill.moreTargets")}</p> : null}
    </div>
  );
}
