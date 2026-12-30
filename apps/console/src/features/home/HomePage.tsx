/**
 * Overview, Studio's start page (`/`, S-25) and the way in for people who are
 * not technical (S-28 Nr. 1, STU-31). The day starts here: open tasks, the
 * person's apps and apps that are new for them (`HomeSections.tsx`). Besides:
 *
 * - one primary action, "Neue App", for everyone with build right;
 * - on the first visit the welcome block `pk-welcome` with "Führung starten"
 *   and "Überspringen" (STU-31-A5; the tour provider decides when);
 * - "Ihre erste App": the reference way of STU-31-A1 in three plain steps,
 *   only for people with build right who own no app yet;
 * - without build right one sentence names reason and next step, and
 *   "Baurecht anfragen" files the request (STU-31-A4, RE-77). The server
 *   decides on the right; this page only words it.
 */
import { useMutation } from "@tanstack/react-query";
import { type ReactNode, useId } from "react";
import { Link } from "react-router";

import { useApi, useSession } from "../../api/context";
import { useRead } from "../../api/queries";
import { Button, LinkButton } from "../../components/Button";
import { ErrorState } from "../../components/Feedback";
import { PageHeader } from "../../components/PageHeader";
import { useI18n } from "../../i18n";
import { useTour } from "../tour/TourProvider";
import { MyAppsSection, MyTasksSection, NewAppsSection } from "./HomeSections";

/** The three steps of the first app, in the order of the reference way (S-25 Leitweg 1). */
const STEPS = ["template", "column", "share"] as const;

/** `pk-welcome` (kit pattern): offered once on the first visit, never opened by itself. */
function Welcome({ onStart, onSkip }: { readonly onStart: () => void; readonly onSkip: () => void }): ReactNode {
  const { t } = useI18n();
  const id = useId();
  return (
    <section className="pk-welcome" aria-labelledby={id}>
      <h2 id={id}>{t("home.welcome.title")}</h2>
      <p>{t("home.welcome.body")}</p>
      <div className="pk-welcome-actions">
        <Button variant="primary" onClick={onStart}>
          {t("home.welcome.start")}
        </Button>
        <Button variant="ghost" onClick={onSkip}>
          {t("home.welcome.skip")}
        </Button>
      </div>
    </section>
  );
}

/** "Baurecht anfragen" with its receipt; a refusal stays on screen with its reason. */
function RequestBuildRight(): ReactNode {
  const { t } = useI18n();
  const id = useId();
  const api = useApi();
  const request = useMutation({ mutationFn: () => api.requestBuildRight() });
  return (
    <section className="card card--pad-md stack-sm" aria-labelledby={id}>
      <h2 id={id} className="card__title">
        {t("home.build.title")}
      </h2>
      <p>{t("home.build.noRight")}</p>
      {request.isSuccess ? (
        <p role="status">{t("handover.buildRight.requested")}</p>
      ) : (
        <div className="btn-row">
          <Button
            busy={request.isPending}
            onClick={() => {
              request.mutate();
            }}
          >
            {t("handover.buildRight.request")}
          </Button>
        </div>
      )}
      {request.isError ? <ErrorState error={request.error} triggered /> : null}
    </section>
  );
}

/** Shown once it is known that the person owns no app; a failed read shows nothing. */
function FirstApp(): ReactNode {
  const { t } = useI18n();
  const id = useId();
  const mine = useRead("myApps", []);
  if (!mine.isSuccess || mine.data.items.length > 0) return null;
  return (
    <section className="card card--pad-md home-first stack-sm" aria-labelledby={id}>
      <h2 id={id} className="card__title">
        {t("home.first.title")}
      </h2>
      <p className="meta">{t("home.first.intro")}</p>
      <ol className="home-first__steps">
        {STEPS.map((step) => (
          <li key={step}>
            <strong>{t(`home.first.${step}.title`)}</strong>
            <span>{t(`home.first.${step}.body`)}</span>
          </li>
        ))}
      </ol>
    </section>
  );
}

export function HomePage(): ReactNode {
  const { t } = useI18n();
  const session = useSession();
  const tour = useTour();
  // Level 1 is the build right of the session (as in the catalog); the server checks it again on every call.
  const canBuild = session.user.qualification >= 1;
  return (
    <>
      <PageHeader
        title={t("home.title")}
        intro={t("home.intro")}
        actions={
          canBuild ? (
            <LinkButton to="/build/new" variant="primary" icon="plus">
              {t("nav.newApp")}
            </LinkButton>
          ) : undefined
        }
      />
      <div className="stack">
        {tour?.welcome === true ? <Welcome onStart={tour.start} onSkip={tour.skipWelcome} /> : null}
        <MyTasksSection />
        <MyAppsSection />
        <NewAppsSection />
        {canBuild ? <FirstApp /> : <RequestBuildRight />}
        {canBuild ? (
          <p>
            <Link to="/build/catalog">{t("appCatalog.fromCatalog")}</Link> {t("appCatalog.fromCatalogHint")}
          </p>
        ) : null}
      </div>
    </>
  );
}
