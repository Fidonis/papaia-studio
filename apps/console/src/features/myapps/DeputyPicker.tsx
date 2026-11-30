/**
 * Choosing an app's deputy by name from the author's own team (ADR-0060).
 *
 * Used inline in the share dialog, where a missing deputy would otherwise stop
 * the request, and on the app's management page. The server decides who is
 * listed (only members of the app's team who could own it) and answers names
 * with opaque handles; this component never sees or sends an account id. A
 * search narrows by part of the name once a team has more than 20 people.
 */
import { type ReactNode, useEffect, useState } from "react";

import { ApiError } from "../../api/http";
import { useRead, useWrite } from "../../api/queries";
import { Button } from "../../components/Button";
import { Alert, ErrorState, LoadingBlock } from "../../components/Feedback";
import { RadioGroup, TextField } from "../../components/Form";
import { useI18n } from "../../i18n";

const MIN_QUERY = 2;
const DEBOUNCE_MS = 300;

export interface DeputyPickerProps {
  readonly appId: string;
  /** Called with the chosen person's name once the server has set the deputy. */
  readonly onChosen?: (name: string) => void;
}

/** The server's refusal of the lookup itself, in plain language (no picker then). */
function lookupRefusal(error: unknown): "notOwner" | "notNeeded" | "notMember" | undefined {
  if (!(error instanceof ApiError)) return undefined;
  if (error.status === 404) return "notOwner";
  const code = error.problem.code;
  if (code === "deputy_not_needed") return "notNeeded";
  if (code === "team_membership_required") return "notMember";
  return undefined;
}

export function DeputyPicker({ appId, onChosen }: DeputyPickerProps): ReactNode {
  const { t } = useI18n();
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [handle, setHandle] = useState("");
  const [missing, setMissing] = useState(false);
  const [chosen, setChosen] = useState<string | undefined>();

  // Ask the server only after typing pauses, and only from two letters on.
  useEffect(() => {
    const next = query.trim().length >= MIN_QUERY ? query.trim() : "";
    const timer = window.setTimeout(() => {
      setSearch(next);
    }, DEBOUNCE_MS);
    return () => {
      window.clearTimeout(timer);
    };
  }, [query]);

  const candidates = useRead("appDeputyCandidates", [appId, search], { placeholderData: (previous) => previous });
  const save = useWrite("setAppDeputy", {
    onSuccess: (result) => {
      setChosen(result.deputy);
      setHandle("");
      onChosen?.(result.deputy);
    },
  });

  if (candidates.isPending) return <LoadingBlock lines={2} label={t("share.deputy.loading")} />;
  if (candidates.isError) {
    const refusal = lookupRefusal(candidates.error);
    if (refusal !== undefined) {
      return (
        <Alert tone="info">
          <p>{t(`share.deputy.${refusal}`)}</p>
        </Alert>
      );
    }
    return <ErrorState error={candidates.error} onRetry={() => void candidates.refetch()} />;
  }

  const data = candidates.data;
  const options = data.items.map((c) => ({
    value: c.handle,
    label: c.current ? `${c.display_name} (${t("share.deputy.currentMark")})` : c.display_name,
  }));
  const submit = (): void => {
    if (handle === "") {
      setMissing(true);
      return;
    }
    setMissing(false);
    save.mutate([appId, handle]);
  };

  return (
    <div className="stack-sm deputy-picker">
      <p>{t("share.deputy.intro", { team: data.team_display_name })}</p>
      {data.current === null ? null : <p className="meta">{t("share.deputy.current", { name: data.current })}</p>}
      {chosen === undefined ? null : (
        <Alert tone="success" live="polite">
          <p>{t("share.deputy.chosen", { name: chosen })}</p>
        </Alert>
      )}
      <TextField type="search" label={t("share.deputy.search")} hint={t("share.deputy.searchHint")} value={query} onChange={setQuery} maxLength={60} icon="search" />
      {options.length === 0 ? (
        <Alert tone="info" live="polite">
          <p>{search === "" ? t("share.deputy.none") : t("share.deputy.noMatch", { query: search })}</p>
        </Alert>
      ) : (
        <RadioGroup
          label={t("share.deputy.people")}
          value={handle}
          options={options}
          onChange={(value) => {
            setHandle(value);
            setMissing(false);
          }}
          {...(missing ? { error: t("share.deputy.pickFirst") } : {})}
        />
      )}
      {data.truncated ? <p className="meta">{t("share.deputy.more")}</p> : null}
      {options.length === 0 ? null : (
        <div>
          <Button variant="primary" icon="user-round" busy={save.isPending} onClick={submit}>
            {t("share.deputy.choose")}
          </Button>
        </div>
      )}
      <p className="meta">{t("share.deputy.privacy")}</p>
      {save.isError ? <ErrorState error={save.error} triggered /> : null}
    </div>
  );
}
