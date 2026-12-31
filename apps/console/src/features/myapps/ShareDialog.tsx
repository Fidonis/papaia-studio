/**
 * Sharing tab of an app (STU-11, spec S-13): who may open the app, the share
 * dialog and revoking.
 *
 * - **Recipients** (S-13 no. 1): only me, named people, groups of the
 *   platform directory by display name (technical groups never reach the
 *   console), the whole organisation. Up to `list_limit` groups appear as a
 *   list, more behind a search field; the author's own groups come first.
 * - **Texts** (S-13 no. 4): the fixed sentence for apps with connections and
 *   one line per app table with who may read and write.
 * - **Review** (S-13 no. 3): widening waits for the next review; "only me"
 *   and revoking act at once. The dialog says so instead of promising more.
 * - **Revoking** (S-13 no. 5) names the recipients and says the data stays.
 *
 * The control plane checks ownership and every input; this page only offers.
 */
import { type ReactNode, useState } from "react";

import { errorText } from "../../api/errors";
import { useRead, useWrite } from "../../api/queries";
import type { AppShare, AppSummary, ShareOptions } from "../../api/types";
import { Button } from "../../components/Button";
import { Card } from "../../components/Card";
import { type Column, DataTable } from "../../components/DataTable";
import { ConfirmDialog, Dialog } from "../../components/Dialog";
import { Alert, Badge, type BadgeTone, ErrorState, LoadingBlock } from "../../components/Feedback";
import { ChoiceGroup, RadioGroup, TextField } from "../../components/Form";
import { useToast } from "../../components/Toasts";
import { type Translator, useI18n } from "../../i18n";
import { AudienceReach } from "./AudienceReach";
import { labelText, rightsSentence, shareLabel, tableLine } from "./sharing";

const AUDIENCES = ["only_me", "persons", "idp_group", "organisation"] as const;
type Audience = (typeof AUDIENCES)[number];
/** Pattern of an IdP subject as accepted by the control plane. */
const SUB_PATTERN = /^[\x21-\x7e]{1,255}$/u;
const STATE_TONE: Readonly<Record<AppShare["state"], BadgeTone>> = { active: "success", pending_review: "warning", revoked: "neutral" };

function audienceText(tr: Translator, kind: string): string {
  return tr.label("sharing.audience", kind);
}

interface GroupChoiceProps {
  readonly options: ShareOptions;
  readonly selected: readonly string[];
  readonly onChange: (selected: string[]) => void;
  readonly error?: string | undefined;
}

/** Groups as a list, or behind a search field when there are many. */
function GroupChoice({ options, selected, onChange, error }: GroupChoiceProps): ReactNode {
  const tr = useI18n();
  const { t } = tr;
  const [query, setQuery] = useState("");
  if (options.directory !== "ok") {
    return (
      <Alert tone={options.directory === "invalid" ? "warning" : "info"} live="polite">
        <p>{t(options.directory === "invalid" ? "sharing.directoryInvalid" : "sharing.directoryAbsent")}</p>
      </Alert>
    );
  }
  const many = options.groups.length > options.list_limit;
  const needle = query.trim().toLocaleLowerCase();
  const shown = many
    ? options.groups.filter((g) => selected.includes(g.id) || (needle !== "" && labelText(tr, g.label).toLocaleLowerCase().includes(needle))).slice(0, options.list_limit)
    : options.groups;
  return (
    <div className="stack-sm">
      {many ? <TextField type="search" icon="search" label={t("sharing.groupSearch")} hint={t("sharing.groupSearchHint")} value={query} onChange={setQuery} maxLength={60} /> : null}
      <ChoiceGroup
        label={t("sharing.groupsLabel")}
        multiple
        selected={selected}
        onChange={onChange}
        error={error}
        options={shown.map((g) => ({ value: g.id, label: labelText(tr, g.label), ...(g.mine ? { description: t("sharing.mine") } : {}) }))}
      />
    </div>
  );
}

interface ShareDialogProps {
  readonly app: AppSummary;
  readonly open: boolean;
  readonly onClose: () => void;
}

/** "Teilen" → recipients → "Einreichen" (three steps, UXA-P05 no. 6). */
export function ShareDialog({ app, open, onClose }: ShareDialogProps): ReactNode {
  const tr = useI18n();
  const { t } = tr;
  const toast = useToast();
  const options = useRead("shareOptions", [app.id], { enabled: open });
  const [audience, setAudience] = useState<Audience>("idp_group");
  const [groups, setGroups] = useState<string[]>([]);
  const [person, setPerson] = useState("");
  const [problem, setProblem] = useState<string | undefined>();
  const [busy, setBusy] = useState(false);
  const create = useWrite("createShare");

  const close = (): void => {
    setGroups([]);
    setPerson("");
    setProblem(undefined);
    onClose();
  };

  const submit = async (): Promise<void> => {
    const principals: (string | null)[] =
      audience === "idp_group" ? groups : audience === "persons" ? [person.trim()] : [null];
    if (audience === "idp_group" && groups.length === 0) {
      setProblem(t("sharing.chooseGroup"));
      return;
    }
    if (audience === "persons" && !SUB_PATTERN.test(person.trim())) {
      setProblem(t("sharing.personInvalid"));
      return;
    }
    setProblem(undefined);
    setBusy(true);
    try {
      for (const principal of principals) {
        await create.mutateAsync([app.id, { audience_kind: audience, principal, role: "viewer" }]);
      }
      toast.show(t(audience === "only_me" ? "sharing.restricted" : "sharing.shared"), "success");
      close();
    } catch (error) {
      setProblem(errorText(tr, error));
    } finally {
      setBusy(false);
    }
  };

  const sentence = options.isSuccess ? rightsSentence(tr, options.data.connections) : undefined;
  return (
    <Dialog
      open={open}
      title={t("sharing.dialogTitle")}
      onClose={close}
      size="md"
      dismissible={!busy}
      footer={
        <Button variant="primary" busy={busy} onClick={() => void submit()}>
          {t("sharing.submit")}
        </Button>
      }
    >
      {options.isPending ? <LoadingBlock lines={3} /> : null}
      {options.isError ? <ErrorState error={options.error} onRetry={() => void options.refetch()} /> : null}
      {options.isSuccess ? (
        <div className="stack">
          <RadioGroup
            label={t("sharing.audienceLabel")}
            value={audience}
            onChange={(value) => {
              setAudience(value as Audience);
              setProblem(undefined);
            }}
            options={AUDIENCES.map((kind) => ({ value: kind, label: audienceText(tr, kind), description: tr.label("sharing.audienceHint", kind) }))}
          />
          {audience === "idp_group" ? <GroupChoice options={options.data} selected={groups} onChange={setGroups} error={problem} /> : null}
          {/* How many people the choice reaches, names on demand (usability review). */}
          {audience === "organisation" ? <AudienceReach appId={app.id} kind="organisation" /> : null}
          {audience === "idp_group"
            ? groups.map((id) => {
                const group = options.data.groups.find((g) => g.id === id);
                return <AudienceReach key={id} appId={app.id} kind="idp_group" principal={id} label={group === undefined ? undefined : labelText(tr, group.label)} />;
              })
            : null}
          {audience === "persons" ? (
            <TextField label={t("sharing.personLabel")} hint={t("sharing.personHint")} value={person} onChange={setPerson} maxLength={255} error={problem} />
          ) : null}
          {sentence === undefined ? null : <p className="share-sentence">{sentence}</p>}
          {options.data.tables.length === 0 ? null : (
            <ul className="share-tables">
              {options.data.tables.map((table) => (
                <li key={table.table}>{tableLine(tr, table)}</li>
              ))}
            </ul>
          )}
          {audience === "only_me" ? null : <p className="meta">{t("sharing.reviewNote")}</p>}
          {problem !== undefined && audience !== "idp_group" && audience !== "persons" ? (
            <Alert tone="danger" live="assertive">
              <p>{problem}</p>
            </Alert>
          ) : null}
        </div>
      ) : null}
    </Dialog>
  );
}

/** The sharing tab: list, history, dialog and revocation. */
export function SharingTab({ app }: { readonly app: AppSummary }): ReactNode {
  const tr = useI18n();
  const { t, date } = tr;
  const toast = useToast();
  const shares = useRead("shares", [app.id]);
  const [dialog, setDialog] = useState(false);
  const [revoking, setRevoking] = useState<AppShare | undefined>();
  const revoke = useWrite("revokeShare", {
    onSuccess: () => {
      toast.show(t("sharing.revoked"), "success");
      setRevoking(undefined);
    },
  });
  const [ending, setEnding] = useState(false);
  const end = useWrite("createShare", {
    onSuccess: () => {
      toast.show(t("sharing.restricted"), "success");
      setEnding(false);
    },
  });
  const rows = shares.data?.shares ?? [];
  // Until the first share takes effect, the audience chosen when submitting decides.
  const reach = shares.data?.from_release ?? [];
  // Whom the version waiting for review will open the app to (GF-5): not "shared with nobody".
  const coming = shares.data?.after_review ?? [];
  const open = rows.filter((s) => s.state !== "revoked");
  const history = rows.filter((s) => s.state === "revoked");
  const columns: readonly Column<AppShare>[] = [
    { id: "recipient", header: t("sharing.columns.recipient"), cell: (s) => shareLabel(tr, s), hideable: false },
    { id: "kind", header: t("sharing.columns.kind"), cell: (s) => audienceText(tr, s.audience_kind) },
    { id: "state", header: t("sharing.columns.state"), cell: (s) => <Badge tone={STATE_TONE[s.state]} dot>{tr.label("sharing.state", s.state)}</Badge> },
    { id: "since", header: t("sharing.columns.since"), cell: (s) => date(s.created_at) },
    {
      id: "actions",
      header: t("sharing.columns.actions"),
      align: "end",
      cell: (s) => (
        <Button
          variant="ghost"
          small
          icon="x"
          aria-label={t("sharing.revokeFor", { name: shareLabel(tr, s) })}
          onClick={() => {
            revoke.reset();
            setRevoking(s);
          }}
        >
          {t("sharing.revoke")}
        </Button>
      ),
    },
  ];
  return (
    <div className="stack">
      {shares.data?.owner_active === false ? (
        <Alert tone="warning" title={t("sharing.ownerInactive")}>
          <p>{t("sharing.ownerInactiveText")}</p>
        </Alert>
      ) : null}
      <Card
        title={t("sharing.listTitle")}
        level={2}
        actions={
          <Button variant="primary" icon="users" onClick={() => {
            setDialog(true);
          }}>
            {t("sharing.share")}
          </Button>
        }
      >
        <p className="meta">{t("sharing.listIntro")}</p>
        {shares.isError ? <ErrorState error={shares.error} onRetry={() => void shares.refetch()} /> : null}
        {reach.length === 0 ? null : (
          <div className="stack-sm">
            <ul className="share-tables">
              {reach.map((r) => (
                <li key={`${r.audience_kind}-${r.principal ?? ""}`}>
                  <strong>{shareLabel(tr, r)}</strong> · {audienceText(tr, r.audience_kind)} <Badge tone="success" dot>{t("sharing.state.active")}</Badge>
                </li>
              ))}
            </ul>
            <p className="meta">{t("sharing.fromRelease")}</p>
            <div className="btn-row">
              <Button size="sm" icon="x" onClick={() => {
                end.reset();
                setEnding(true);
              }}>
                {t("sharing.endAll")}
              </Button>
            </div>
          </div>
        )}
        {coming.length === 0 ? null : (
          <div className="stack-sm">
            <p>{t("sharing.afterReview")}</p>
            <ul className="share-tables">
              {coming.map((r) => (
                <li key={`${r.audience_kind}-${r.principal ?? ""}`}>
                  <strong>{shareLabel(tr, r)}</strong> · {audienceText(tr, r.audience_kind)} <Badge tone="warning" dot>{t("sharing.state.pending_review")}</Badge>
                </li>
              ))}
            </ul>
          </div>
        )}
        {open.some((s) => s.state === "pending_review") ? (
          <Alert tone="info">
            <p>{t("sharing.waitingNote")}</p>
          </Alert>
        ) : null}
        {shares.isError || ((reach.length > 0 || coming.length > 0) && open.length === 0) ? null : (
          <DataTable caption={t("sharing.listTitle")} columns={columns} rows={shares.isPending ? undefined : open} loading={shares.isPending} getRowId={(s) => s.id} emptyTitle={t("sharing.none")} />
        )}
        {history.length === 0 ? null : (
          <details className="share-history">
            <summary>{t("sharing.history")}</summary>
            <ul>
              {history.map((s) => (
                <li key={s.id}>
                  {shareLabel(tr, s)} · {tr.label("sharing.state", s.state)} {s.revoked_at === null ? "" : date(s.revoked_at)}
                </li>
              ))}
            </ul>
          </details>
        )}
      </Card>
      <ShareDialog app={app} open={dialog} onClose={() => {
          setDialog(false);
        }} />
      <ConfirmDialog
        open={revoking !== undefined}
        title={t("sharing.revokeTitle", { name: revoking === undefined ? "" : shareLabel(tr, revoking) })}
        confirmLabel={t("sharing.revoke")}
        busy={revoke.isPending}
        {...(revoke.isError ? { error: errorText(tr, revoke.error) } : {})}
        onCancel={() => {
          setRevoking(undefined);
        }}
        onConfirm={() => {
          if (revoking !== undefined) revoke.mutate([app.id, revoking.id]);
        }}
      >
        <p>{t("sharing.revokeText")}</p>
      </ConfirmDialog>
      <ConfirmDialog
        open={ending}
        title={t("sharing.endAllTitle")}
        confirmLabel={t("sharing.endAll")}
        tone="danger"
        busy={end.isPending}
        {...(end.isError ? { error: errorText(tr, end.error) } : {})}
        onCancel={() => {
          setEnding(false);
        }}
        onConfirm={() => {
          end.mutate([app.id, { audience_kind: "only_me", principal: null, role: "viewer" }]);
        }}
      >
        <p>{t("sharing.endAllText")}</p>
      </ConfirmDialog>
    </div>
  );
}
