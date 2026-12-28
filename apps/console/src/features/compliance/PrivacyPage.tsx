/**
 * Data protection: records-of-processing export (Art. 30) and data-subject
 * requests (Art. 15 access, Art. 17 erasure) with an approval
 * before an export is released or data is erased (spec §8), by a second person
 * while four eyes are on.
 * Corrections (Art. 16) have a card of their own (`CorrectionCard`).
 *
 * Each part shows only to roles the server lets use it (F14): the export to
 * report readers, the requests to privacy coordinators and DPO readers, and the
 * form for a new request to privacy coordinators only.
 */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type SubmitEvent, type ReactNode, useState } from "react";

import { useApi } from "../../api/context";
import { useFourEyesOn } from "../../api/fourEyes";
import { useRead } from "../../api/queries";
import type { SubjectRequest, SubjectSearchInput } from "../../api/types";
import { Button } from "../../components/Button";
import { Alert, Badge, EmptyState, ErrorState, Loading } from "../../components/Feedback";
import { SelectField, TextArea, TextField } from "../../components/Form";
import { PageHeader } from "../../components/PageHeader";
import { useToast } from "../../components/Toasts";
import { useI18n } from "../../i18n";
import { useCan } from "../admin/permissions";
import { RequireCapability } from "../admin/shared/ui";
import { CorrectionCard } from "./CorrectionCard";
import { CORRECTION } from "./corrections";
import { DueLine } from "./DueLine";
import { listEntries, OwnLists } from "./OwnLists";
import { RejectWithReason } from "./RejectWithReason";

function SearchForm(): ReactNode {
  const { t } = useI18n();
  const api = useApi();
  const client = useQueryClient();
  const toast = useToast();
  const [identifier, setIdentifier] = useState("");
  const [kind, setKind] = useState<NonNullable<SubjectSearchInput["kind"]>>("access");
  const [justification, setJustification] = useState("");
  const [errors, setErrors] = useState<{ identifier?: string; justification?: string }>({});
  const search = useMutation({
    // The justification is the case reference that the trail records.
    mutationFn: () => api.searchSubject({ identifiers: [identifier.trim()], kind, reference: justification.trim() }),
    onSuccess: async () => {
      toast.show(t("privacy.searchStarted"), "success");
      setIdentifier("");
      setJustification("");
      await client.invalidateQueries({ queryKey: ["subjectRequests"] });
    },
  });
  const submit = (event: SubmitEvent): void => {
    event.preventDefault();
    const next: { identifier?: string; justification?: string } = {};
    if (identifier.trim() === "") next.identifier = t("privacy.identifierRequired");
    if (justification.trim() === "") next.justification = t("privacy.justificationRequired");
    setErrors(next);
    if (Object.keys(next).length === 0) search.mutate();
  };
  return (
    <form className="card" onSubmit={submit} noValidate>
      <h3>{t("privacy.newRequest")}</h3>
      <SelectField
        label={t("privacy.kind")}
        options={[
          { value: "access", label: t("privacy.kinds.access") },
          { value: "erasure", label: t("privacy.kinds.erasure") },
        ]}
        value={kind}
        onChange={(v) => {
          setKind(v === "erasure" ? "erasure" : "access");
        }}
      />
      <TextField label={t("privacy.identifier")} hint={t("privacy.identifierHint")} value={identifier} onChange={setIdentifier} required error={errors.identifier} />
      <TextArea label={t("privacy.justification")} hint={t("privacy.justificationHint")} value={justification} onChange={setJustification} required error={errors.justification} rows={2} />
      {search.isError ? <ErrorState error={search.error} triggered /> : null}
      <Button type="submit" variant="primary" busy={search.isPending}>
        {t("privacy.search")}
      </Button>
    </form>
  );
}

/** Saves the released export as a JSON file (Art. 15 copy for the data subject). */
function saveJson(name: string, data: unknown): void {
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}

function RequestCard({ request }: { readonly request: SubjectRequest }): ReactNode {
  const { t, dateTime, label } = useI18n();
  const api = useApi();
  const client = useQueryClient();
  const refresh = async (): Promise<void> => {
    await client.invalidateQueries({ queryKey: ["subjectRequests"] });
  };
  const approve = useMutation({ mutationFn: () => api.approveSubjectRequest(request), onSuccess: refresh });
  const reject = useMutation({ mutationFn: (reason: string) => api.rejectSubjectRequest(request.id, reason), onSuccess: refresh });
  const download = useMutation({
    mutationFn: () => api.subjectExport(request.id),
    onSuccess: (tables) => {
      saveJson(`subject-export-${request.reference}.json`, tables);
    },
  });
  // Approvals and exports are for privacy coordinators; DPO readers only read.
  const writer = useCan()("subjectsWrite");
  // The requester decides herself only while four eyes are off (Fidonis/papaia#808).
  const fourEyes = useFourEyesOn();
  const locked = request.is_own && fourEyes;
  const exportReady = writer && request.kind === "access" && (request.state === "approved" || request.state === "completed");
  const waiting = request.state === "awaiting_second_person";
  // What the platform itself keeps for the person: read before deciding, so nobody
  // approves a copy or an erasure without having seen how much it covers.
  // A closed request is the record for the file: what was covered, when, and who confirmed it.
  const detail = useRead("subjectRequest", [request.id], { enabled: writer });
  const read = detail.isSuccess ? detail.data : undefined;
  const erased = request.kind === "erasure" && request.state === "completed";
  const lists = read === undefined ? [] : listEntries(read);
  // "No data" is said only where the platform's own lists were looked at as well.
  const nothing = (read?.matched_accounts ?? 0) > 0 ? "privacy.noMatches" : "privacy.noAppMatches";
  const named = request.matches.filter((m) => m.written !== true);
  const written = request.matches.filter((m) => m.written === true);
  const total = named.reduce((n, m) => n + m.rows, 0);
  const note = read?.note ?? "";
  const self = request.reference.startsWith("self-");
  return (
    <article className="card">
      <h4>
        {label("privacy.kinds", request.kind)} <Badge tone={request.state === "awaiting_second_person" ? "warning" : "neutral"}>{label("privacy.states", request.state)}</Badge>
      </h4>
      <p className="meta">{t("privacy.referenceLine", { reference: request.reference, date: dateTime(request.created_at) })}</p>
      {request.state === "awaiting_second_person" || request.state === "searching" ? <DueLine request={request} /> : null}
      {request.completed_at === null || waiting ? null : (
        <p>
          {t("privacy.completedLine", { date: dateTime(request.completed_at) })}
          {read?.approved_by_name == null ? null : ` ${t("privacy.approvedLine", { name: read.approved_by_name })}`}
        </p>
      )}
      {self && read !== undefined ? <p>{read.person_name == null ? t("privacy.fromPersonUnknown") : t("privacy.fromPerson", { name: read.person_name })}</p> : null}
      {note === "" ? null : (
        <>
          <p className="meta">{t("privacy.noteLabel")}</p>
          <blockquote style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{note}</blockquote>
        </>
      )}
      {named.length === 0 ? (
        lists.length === 0 && written.length === 0 ? <p>{t(erased ? "privacy.erasedNothing" : nothing)}</p> : null
      ) : (
        <>
          <p>{t(erased ? "privacy.erasedMatches" : "privacy.matches", { rows: total, apps: new Set(named.map((m) => m.app_id)).size })}</p>
          <ul>
            {named.map((m) => (
              <li key={`${m.app_id}-${m.table}`}>
                {m.app} / <code>{m.table}</code>: {m.rows}
              </li>
            ))}
          </ul>
        </>
      )}
      {written.length === 0 ? null : (
        <>
          <ul>
            {written.map((m) => (
              <li key={`${m.app_id}-${m.table}`}>{t("privacy.written", { app: m.app, table: m.table, rows: m.rows })}</li>
            ))}
          </ul>
          {request.kind === "erasure" ? <p className="meta">{t("privacy.writtenErasure")}</p> : null}
        </>
      )}
      {read !== undefined && (waiting || erased) ? <OwnLists detail={read} erasure={request.kind === "erasure"} done={erased} /> : null}
      {waiting && detail.isError ? <ErrorState error={detail.error} onRetry={() => void detail.refetch()} /> : null}
      {waiting ? (
        <>
          {request.kind === "erasure" ? (
            <Alert tone="warning">
              <p>{t("privacy.erasureWarning")}</p>
            </Alert>
          ) : null}
          {locked ? <p className="meta">{t("fourEyes.ownHint")}</p> : null}
          {writer ? (
            <RejectWithReason
              disabled={locked}
              busy={reject.isPending}
              onReject={(reason) => {
                reject.mutate(reason);
              }}
            >
              <Button
                variant={request.kind === "erasure" ? "danger" : "primary"}
                disabled={locked || !detail.isSuccess}
                busy={approve.isPending}
                onClick={() => {
                  if (request.kind !== "erasure" || window.confirm(t("privacy.erasureConfirm"))) approve.mutate();
                }}
              >
                {request.kind === "erasure" ? t("privacy.approveErasure") : t("privacy.approveExport")}
              </Button>
            </RejectWithReason>
          ) : null}
        </>
      ) : null}
      {exportReady ? (
        <p>
          <Button busy={download.isPending} onClick={() => {
            download.mutate();
          }}>
            {t("privacy.downloadExport")}
          </Button>
        </p>
      ) : null}
      {download.isError ? <ErrorState error={download.error} triggered /> : null}
      {approve.isError ? <ErrorState error={approve.error} triggered /> : null}
      {reject.isError ? <ErrorState error={reject.error} triggered /> : null}
    </article>
  );
}

function Requests(): ReactNode {
  const { t } = useI18n();
  const can = useCan();
  const requests = useRead("subjectRequests", []);
  return (
    <section aria-labelledby="subjects" className="stack">
      <h2 id="subjects">{t("privacy.subjectsTitle")}</h2>
      <Alert tone="info">
        <p>{t("privacy.fourEyes")}</p>
      </Alert>
      {can("subjectsWrite") ? <SearchForm /> : null}
      {requests.isPending ? <Loading /> : null}
      {requests.isError ? <ErrorState error={requests.error} onRetry={() => void requests.refetch()} /> : null}
      {requests.isSuccess && requests.data.length === 0 ? <EmptyState>{t("privacy.noRequests")}</EmptyState> : null}
      {requests.isSuccess ? requests.data.map((r) => (r.kind === CORRECTION ? <CorrectionCard key={r.id} request={r} /> : <RequestCard key={r.id} request={r} />)) : null}
    </section>
  );
}

function Privacy(): ReactNode {
  const { t } = useI18n();
  const api = useApi();
  const can = useCan();
  return (
    <>
      <PageHeader title={t("privacy.title")} intro={t("privacy.intro")} />
      {can("vvtRead") ? (
        <section className="card" aria-labelledby="vvt">
          <h2 id="vvt">{t("privacy.vvtTitle")}</h2>
          <p>{t("privacy.vvtIntro")}</p>
          <div className="btn-row">
            {(["csv", "json"] as const).map((f) => (
              <a key={f} className="btn" href={api.vvtExportUrl(f)} download>
                {t("privacy.vvtExport", { format: f.toUpperCase() })}
              </a>
            ))}
          </div>
        </section>
      ) : null}
      {can("subjectsRead") ? <Requests /> : null}
    </>
  );
}

export function PrivacyPage(): ReactNode {
  const { t } = useI18n();
  return (
    <RequireCapability capability={["subjectsRead", "vvtRead"]} title={t("privacy.title")}>
      <Privacy />
    </RequireCapability>
  );
}
