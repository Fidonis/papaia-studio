/**
 * "Who approves?": one search for people, groups and roles, and the chosen
 * ones as chips.
 *
 * People are searched on the server while typing (two letters at least);
 * groups of the directory and roles are offered at once. The search field is
 * the console's combobox, so arrow keys, Enter and Escape work as everywhere;
 * every chip has its own remove button, and removing one hands the focus to
 * the list instead of losing it.
 */
import { classes } from "@papaia/kit";
import { type ReactNode, useId, useRef, useState } from "react";

import { useRead } from "../../../api/queries";
import type { ApprovalRuleOptions } from "../../../api/types";
import { Combobox } from "../../../components/Combobox";
import type { Option } from "../../../components/Form";
import { Icon, type IconName } from "../../../components/Icon";
import { useI18n } from "../../../i18n";
import { fuzzyFilter } from "../../../lib/fuzzy";
import { type Approver, approverName, MAX_ALTERNATIVES } from "./model";

/** Letters typed before people are searched: fewer would list half the company. */
const MIN_QUERY = 2;
const ICON: Readonly<Record<Approver["kind"], IconName>> = { person: "user", group: "users", role: "shield-check" };

export interface ApproverPickerProps {
  readonly label: string;
  readonly value: readonly Approver[];
  readonly onChange: (value: Approver[]) => void;
  readonly options: ApprovalRuleOptions;
  readonly error?: string;
}

export function ApproverPicker({ label, value, onChange, options, error }: ApproverPickerProps): ReactNode {
  const tr = useI18n();
  const { t } = tr;
  const id = useId();
  const list = useRef<HTMLDivElement>(null);
  const [text, setText] = useState("");
  const [said, setSaid] = useState("");
  const query = text.trim();
  const search = query.length >= MIN_QUERY;
  const people = useRead("users", [{ q: query, active: true, limit: 20 }], { enabled: search, retry: false });

  const found = new Map<string, Approver>();
  for (const role of options.roles) found.set(`role:${role}`, { kind: "role", id: role, label: null });
  for (const group of options.groups) found.set(`group:${group.id}`, { kind: "group", id: group.id, label: group.label });
  const fixed: Option[] = [...found].map(([key, a]) => ({ value: key, label: approverName(tr, a), description: t(`adminArea.approvalRules.kind.${a.kind}`) }));
  const persons: Option[] = [];
  for (const user of search ? (people.data?.items ?? []) : []) {
    if (user.account_type !== "personal") continue;
    const name = user.display_name ?? user.sub;
    found.set(`person:${user.sub}`, { kind: "person", id: user.sub, label: { de: name, en: name } });
    persons.push({ value: `person:${user.sub}`, label: name, description: [t("adminArea.approvalRules.kind.person"), user.department].filter((x) => x != null && x !== "").join(" · ") });
  }
  const taken = new Set(value.map((a) => `${a.kind}:${a.id}`));
  const offered = [...persons, ...fuzzyFilter(fixed, query, (o) => [o.label])].filter((o) => !taken.has(o.value));

  const add = (key: string | null): void => {
    const approver = key === null ? undefined : found.get(key);
    if (approver === undefined) return;
    onChange([...value, approver]);
    setSaid(t("adminArea.approvalRules.added", { name: approverName(tr, approver) }));
  };
  const remove = (approver: Approver): void => {
    onChange(value.filter((a) => a !== approver));
    setSaid(t("adminArea.approvalRules.removed", { name: approverName(tr, approver) }));
    list.current?.focus();
  };

  return (
    <div className="approver-picker">
      <div ref={list} tabIndex={-1} role="group" aria-labelledby={`${id}-chosen`} className="approver-picker__chosen">
        <span id={`${id}-chosen`} className="field__label">
          {label}
        </span>
        {value.length === 0 ? (
          <p className="meta">{t("adminArea.approvalRules.nobodyChosen")}</p>
        ) : (
          <ul className="chip-list">
            {value.map((a) => (
              <li key={`${a.kind}:${a.id}`} className={a.problem == null ? "approver-chip" : "approver-chip approver-chip--problem"}>
                <Icon name={ICON[a.kind]} size={14} />
                <span>
                  {approverName(tr, a)}
                  <span className="meta"> · {t(`adminArea.approvalRules.kind.${a.kind}`)}</span>
                  {a.problem == null ? null : <span className="approver-chip__problem">{t(`adminArea.approvalRules.problem.${a.problem}`)}</span>}
                </span>
                <button
                  type="button"
                  className="approver-chip__remove"
                  aria-label={t("adminArea.approvalRules.remove", { name: approverName(tr, a) })}
                  onClick={() => {
                    remove(a);
                  }}
                >
                  <Icon name="x" size={14} />
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
      {value.length >= MAX_ALTERNATIVES ? null : (
        <Combobox
          label={t("adminArea.approvalRules.search")}
          hint={t("adminArea.approvalRules.oneIsEnough")}
          placeholder={t("adminArea.approvalRules.searchPlaceholder")}
          options={offered}
          value={null}
          onChange={add}
          onQuery={setText}
          loading={search && people.isPending}
          clearable={false}
          {...(error === undefined ? {} : { error })}
        />
      )}
      {people.isError ? <p className="meta" role="status">{t("adminArea.approvalRules.searchFailed")}</p> : null}
      {options.directory === "ok" ? null : <p className="meta">{t("adminArea.approvalRules.noDirectory")}</p>}
      <p className={classes.srOnly} role="status">
        {said}
      </p>
    </div>
  );
}
