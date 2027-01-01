/**
 * Choosing an app's deputy by name from the author's own team (ADR-0060).
 *
 * Used inline in the share dialog, where a missing deputy would otherwise stop
 * the request, and on the app's management page. The server decides who is
 * listed (only members of the app's team who could own it) and answers names
 * with opaque handles; this component never sees or sends an account id. A
 * search narrows by part of the name once a team has more than 20 people.
 *
 * With `mode="accountable"` the same list hands the app over to a colleague
 * (SK-6): its own handles, a confirmation first, and the deputy stays.
 */
import { type ReactNode, useEffect, useState } from "react";

import { ApiError } from "../../api/http";
import { useRead, useWrite } from "../../api/queries";
import { Button } from "../../components/Button";
import { ConfirmDialog } from "../../components/Dialog";
import { Alert, ErrorState, LoadingBlock } from "../../components/Feedback";
import { RadioGroup, TextField } from "../../components/Form";
import { useI18n } from "../../i18n";
import { asksForSignIn } from "../builder/submitResume";

const MIN_QUERY = 2;
const DEBOUNCE_MS = 300;

export interface DeputyPickerProps {
  readonly appId: string;
  /** Called with the chosen person's name once the server has set the deputy (or the accountable person). */
  readonly onChosen?: (name: string) => void;
  /** `accountable`: hand the app over instead of choosing a deputy. */
  readonly mode?: "deputy" | "accountable";
  /** For the handover: the app's name and slug, which the confirmation asks for. */
  readonly app?: { readonly name: string; readonly slug: string };
  /**
   * Called once the platform asks for a fresh sign-in before the choice is saved
   * (an owner change needs one): the share dialog keeps its place for the way
   * back (GF-9).
   */
  readonly onSignInNeeded?: () => void;
  /** The app is only for its owner and needs no deputy: say so without asking the server. */
  readonly notNeeded?: boolean;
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

export function DeputyPicker({ appId, onChosen, mode = "deputy", app, onSignInNeeded, notNeeded = false }: DeputyPickerProps): ReactNode {
  const { t } = useI18n();
  const handover = mode === "accountable";
  const [confirming, setConfirming] = useState(false);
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

  const deputies = useRead("appDeputyCandidates", [appId, search], { placeholderData: (previous) => previous, enabled: !handover && !notNeeded });
  const successors = useRead("appAccountableCandidates", [appId, search], { placeholderData: (previous) => previous, enabled: handover });
  const candidates = handover ? successors : deputies;
  const done = (name: string): void => {
    setChosen(name);
    setHandle("");
    setConfirming(false);
    onChosen?.(name);
  };
  const saveDeputy = useWrite("setAppDeputy", { onSuccess: (result) => { done(result.deputy); } });
  const saveAccountable = useWrite("setAppAccountable", { onSuccess: (result) => { done(result.accountable); } });
  const save = handover ? saveAccountable : saveDeputy;
  const signIn = asksForSignIn(save.error);
  useEffect(() => {
    if (signIn) onSignInNeeded?.();
  }, [signIn, onSignInNeeded]);

  // The server would refuse the lookup (deputy_not_needed); no request, no error in the console.
  if (notNeeded && !handover) {
    return (
      <Alert tone="info">
        <p>{t("share.deputy.notNeeded")}</p>
      </Alert>
    );
  }
  if (candidates.isPending) return <LoadingBlock lines={2} label={t("share.deputy.loading")} />;
  if (candidates.isError) {
    const refusal = lookupRefusal(candidates.error);
    if (refusal !== undefined) {
      return (
        <Alert tone="info">
          <p>{handover && refusal === "notOwner" ? t("share.handover.notOwner") : t(`share.deputy.${refusal}`)}</p>
        </Alert>
      );
    }
    return <ErrorState error={candidates.error} onRetry={() => void candidates.refetch()} />;
  }

  const data = candidates.data;
  const options = data.items.map((c) => ({
    value: c.handle,
    label: c.current ? `${c.display_name} (${t(handover ? "share.handover.currentMark" : "share.deputy.currentMark")})` : c.display_name,
  }));
  const submit = (): void => {
    if (handle === "") {
      setMissing(true);
      return;
    }
    setMissing(false);
    if (handover) setConfirming(true);
    else saveDeputy.mutate([appId, handle]);
  };

  return (
    <div className="stack-sm deputy-picker">
      <p>{handover ? t("share.handover.intro", { team: data.team_display_name }) : t("share.deputy.intro", { team: data.team_display_name })}</p>
      {handover || data.current === null ? null : <p className="meta">{t("share.deputy.current", { name: data.current })}</p>}
      {chosen === undefined ? null : (
        <Alert tone="success" live="polite">
          <p>{handover ? t("share.handover.chosen", { name: chosen }) : t("share.deputy.chosen", { name: chosen })}</p>
        </Alert>
      )}
      <TextField type="search" label={t("share.deputy.search")} hint={t("share.deputy.searchHint")} value={query} onChange={setQuery} maxLength={60} icon="search" />
      {options.length === 0 ? (
        <Alert tone="info" live="polite">
          <p>{search === "" ? t(handover ? "share.handover.none" : "share.deputy.none") : t("share.deputy.noMatch", { query: search })}</p>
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
          <Button variant="primary" icon={handover ? "user-cog" : "user-round"} busy={save.isPending && !handover} onClick={submit}>
            {t(handover ? "share.handover.choose" : "share.deputy.choose")}
          </Button>
        </div>
      )}
      <p className="meta">{t(handover ? "share.handover.privacy" : "share.deputy.privacy")}</p>
      {save.isError && !confirming ? <ErrorState error={save.error} triggered /> : null}
      {handover ? (
        <ConfirmDialog
          open={confirming}
          title={t("manage.transferConfirmTitle", { app: app?.name ?? "" })}
          description={t("manage.transferConfirmText")}
          confirmLabel={t("share.handover.choose")}
          {...(app === undefined ? {} : { confirmPhrase: app.slug })}
          busy={saveAccountable.isPending}
          {...(saveAccountable.isError ? { failure: saveAccountable.error } : {})}
          onCancel={() => {
            saveAccountable.reset();
            setConfirming(false);
          }}
          onConfirm={() => {
            saveAccountable.mutate([appId, handle]);
          }}
        />
      ) : null}
    </div>
  );
}
