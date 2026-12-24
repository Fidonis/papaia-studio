/**
 * "Anbindungen": every entry of the papaia platform catalog (S-03, ADR-0070).
 *
 * The list comes from the catalog the core renders from each add-on's
 * declaration; a new add-on appears here without any change to Studio. Each
 * entry shows its kind and every function with what it does to data (reads,
 * writes, deletes, sends, checks) and its data class (STU-01-A1). An offer
 * grants nothing. "Verbinden" proposes a connector; it becomes usable only
 * after a second administrator and the data owner approved it, and its tools
 * are pinned afterwards like for every connector. The server checks every right.
 */
import { type ReactNode, type SubmitEvent, useState } from "react";

import { useRead, useWrite } from "../../../api/queries";
import type { OfferedSource } from "../../../api/types";
import { Button } from "../../../components/Button";
import { Drawer } from "../../../components/Dialog";
import { type Column, DataTable } from "../../../components/DataTable";
import { Badge, ErrorState } from "../../../components/Feedback";
import { TextField } from "../../../components/Form";
import { DataClassBadge } from "../../../components/Governance";
import { useToast } from "../../../components/Toasts";
import { useI18n } from "../../../i18n";
import { asDataClass } from "../../../api/types";
import { QueryView } from "../shared/ui";

const NAME = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/u;
const OWNER = /^(person|group):\S{1,255}$/u;

/** Title in the interface language, falling back to German (the contract requires it). */
export function sourceTitle(source: Pick<OfferedSource, "title">, locale: string): string {
  return source.title[locale] ?? source.title["de"] ?? "";
}

/** Reasons the console words itself; the server adds the code next to its English sentence. */
const REASONS: ReadonlySet<string> = new Set(["own_entry", "not_mcp", "stopped", "no_person", "no_address"]);

/**
 * Why an entry cannot be connected: in the interface language when the code is
 * known, else the server's English sentence, marked as English.
 */
function Reason({ source }: { readonly source: OfferedSource & { readonly reason_code?: string | null } }): ReactNode {
  const { label } = useI18n();
  const code = source.reason_code;
  if (typeof code === "string" && REASONS.has(code)) return <span className="meta"> {label("adminArea.sources.reasons", code)}</span>;
  if (source.reason === null || source.reason === undefined || source.reason === "") return null;
  return (
    <span className="meta" lang="en">
      {" "}
      {source.reason}
    </span>
  );
}

/** A connector name suggestion from the source id (`paperless.docs` -> `paperless-docs`). */
export function suggestedName(sourceId: string): string {
  return sourceId.replace(/[^A-Za-z0-9_-]+/gu, "-").replace(/^-+|-+$/gu, "").slice(0, 64) || "source";
}

/** Field errors of the connect form (keys of `adminArea.sources.errors`). */
export function connectErrors(name: string, owner: string): { name?: "name"; owner?: "owner" } {
  return {
    ...(NAME.test(name) ? {} : { name: "name" as const }),
    ...(OWNER.test(owner) ? {} : { owner: "owner" as const }),
  };
}

/** Functions with effect and data class (STU-01-A1); the title follows the interface language. */
function Functions({ source }: { readonly source: OfferedSource }): ReactNode {
  const { t, label, locale } = useI18n();
  const functions = source.functions ?? [];
  if (functions.length === 0) return <span className="meta">{t("adminArea.sources.noFunctions")}</span>;
  return (
    <ul className="plain-list">
      {functions.map((f) => (
        <li key={f.name}>
          {f.title[locale] ?? f.title["de"] ?? f.name} <Badge tone={f.effect === "read" || f.effect === "check" ? "neutral" : "warning"}>{label("adminArea.sources.effects", f.effect)}</Badge>{" "}
          <DataClassBadge value={asDataClass(f.data_class)} />
        </li>
      ))}
    </ul>
  );
}

function ConnectDrawer({ source, onClose }: { readonly source: OfferedSource; readonly onClose: () => void }): ReactNode {
  const { t, locale } = useI18n();
  const toast = useToast();
  const [name, setName] = useState(suggestedName(source.id));
  const [owner, setOwner] = useState("");
  const [errors, setErrors] = useState<ReturnType<typeof connectErrors>>({});
  const connect = useWrite("connectPlatformSource", {
    onSuccess: () => {
      toast.show(t("adminArea.sources.proposed"), "success");
      onClose();
    },
  });
  const submit = (event: SubmitEvent<HTMLFormElement>): void => {
    event.preventDefault();
    const found = connectErrors(name.trim(), owner.trim());
    setErrors(found);
    if (found.name !== undefined || found.owner !== undefined) return;
    connect.mutate([source.id, { name: name.trim(), data_owner: owner.trim() }]);
  };
  const formId = `connect-${source.id}`;
  return (
    <Drawer
      open
      title={t("adminArea.sources.connectTitle", { title: sourceTitle(source, locale) })}
      description={t("adminArea.sources.connectIntro")}
      onClose={onClose}
      footer={
        <Button type="submit" form={formId} variant="primary" busy={connect.isPending}>
          {t("adminArea.sources.propose")}
        </Button>
      }
    >
      <form id={formId} className="stack" onSubmit={submit} noValidate>
        <TextField
          label={t("adminArea.sources.name")}
          hint={t("adminArea.sources.nameHint")}
          value={name}
          onChange={setName}
          required
          maxLength={64}
          {...(errors.name === undefined ? {} : { error: t("adminArea.sources.errors.name") })}
        />
        <TextField
          label={t("adminArea.sources.owner")}
          hint={t("adminArea.sources.ownerHint")}
          value={owner}
          onChange={setOwner}
          required
          maxLength={300}
          {...(errors.owner === undefined ? {} : { error: t("adminArea.sources.errors.owner") })}
        />
        <section aria-labelledby={`${formId}-functions`}>
          <h3 id={`${formId}-functions`}>{t("adminArea.sources.functions")}</h3>
          <p className="meta">{t("adminArea.sources.functionsHint")}</p>
          <Functions source={source} />
        </section>
        {connect.isError ? <ErrorState error={connect.error} triggered /> : null}
      </form>
    </Drawer>
  );
}

export function AvailableSourcesPanel(): ReactNode {
  const { t, label, locale } = useI18n();
  const sources = useRead("platformSources", []);
  const [connecting, setConnecting] = useState<OfferedSource | null>(null);
  const columns: Column<OfferedSource>[] = [
    { id: "title", header: t("adminArea.sources.connection"), rowHeader: true, sortValue: (s) => sourceTitle(s, locale), cell: (s) => <>{sourceTitle(s, locale)} <code className="meta">{s.id}</code></> },
    { id: "provider", header: t("adminArea.sources.provider"), sortValue: (s) => s.provider, cell: (s) => `${s.provider} ${s.version}` },
    { id: "kind", header: t("adminArea.sources.kind"), sortValue: (s) => s.kind, cell: (s) => label("adminArea.sources.kinds", s.kind) },
    { id: "functions", header: t("adminArea.sources.functions"), cell: (s) => <Functions source={s} /> },
    { id: "class", header: t("adminArea.sources.maxClass"), defaultHidden: true, cell: (s) => (s.max_class === null || s.max_class === undefined ? "–" : <DataClassBadge value={asDataClass(s.max_class)} />) },
    {
      id: "state",
      header: t("adminArea.sources.state"),
      cell: (s) => {
        if (s.state === "missing") return <Badge tone="danger" icon="triangle-alert">{t("adminArea.sources.missing")}</Badge>;
        if ((s.connectors ?? []).length > 0) return <Badge tone="success">{t("adminArea.sources.connectedAs", { names: (s.connectors ?? []).join(", ") })}</Badge>;
        if (!s.connectable)
          return (
            <>
              <Badge tone="neutral">{t("adminArea.sources.notConnectable")}</Badge>
              <Reason source={s} />
            </>
          );
        return <Badge tone="info">{t("adminArea.sources.offered")}</Badge>;
      },
    },
    {
      id: "actions",
      header: t("myApps.actions"),
      cell: (s) =>
        s.connectable && (s.connectors ?? []).length === 0 ? (
          <Button small onClick={() => { setConnecting(s); }} aria-label={t("adminArea.sources.connectLabel", { title: sourceTitle(s, locale) })}>
            {t("adminArea.sources.connect")}
          </Button>
        ) : null,
    },
  ];
  return (
    <QueryView query={sources}>
      {(list) => (
        <div className="stack">
          <DataTable
            caption={t("adminArea.sources.caption")}
            columns={columns}
            rows={list}
            getRowId={(s) => s.id}
            emptySentence={t("empty.sources")}
            emptyAction={
              <Button variant="secondary" onClick={() => void sources.refetch()}>
                {t("empty.sourcesAction")}
              </Button>
            }
          />
          {connecting === null ? null : <ConnectDrawer source={connecting} onClose={() => { setConnecting(null); }} />}
        </div>
      )}
    </QueryView>
  );
}
