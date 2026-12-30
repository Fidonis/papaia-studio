/**
 * The page a route shows when rendering it fails (the router's `errorElement`,
 * SK-2). Instead of the router's default (English, with a stack trace and no
 * way back) it says in plain words what happened and offers the two ways on:
 * "Neu laden" and "Zur Übersicht". The support code lets the person's contact
 * find the matching browser log line; the error's own message stays behind a
 * disclosure, never the stack.
 */
import { classes } from "@papaia/kit";
import { type ReactNode, useEffect, useState } from "react";
import { isRouteErrorResponse, useRouteError } from "react-router";

import { Button, LinkButton } from "../components/Button";
import { ReferenceLine } from "../components/Feedback";
import { useI18n } from "../i18n";
import { useFrameTitle } from "../lib/frameHeader";

/** One short line about the error for the disclosure (no stack trace). */
export function errorSummary(error: unknown): string {
  if (isRouteErrorResponse(error)) return `${String(error.status)} ${error.statusText}`.trim();
  if (error instanceof Error) return error.message === "" ? error.name : `${error.name}: ${error.message}`;
  return typeof error === "string" ? error : "";
}

export function RouteError(): ReactNode {
  const error = useRouteError();
  const { t } = useI18n();
  const [reference] = useState(() => crypto.randomUUID());
  const title = t("errors.page.title");
  // Inside the kit frame the frame's heading carries the title (UXB-P11).
  const framed = useFrameTitle(title);
  useEffect(() => {
    if (!framed) document.title = `${title} – ${t("app.name")}`;
  }, [framed, title, t]);
  useEffect(() => {
    // For the person's contact: the browser log carries the support code next to the error.
    console.error(`[${reference}]`, error);
  }, [error, reference]);
  const summary = errorSummary(error);
  return (
    <div className={classes.statePage} data-pk-state="error">
      {framed ? null : <h1>{title}</h1>}
      <p>{t("errors.page.what")}</p>
      <p>{t("errors.page.todo")}</p>
      <p>
        <Button
          variant="primary"
          icon="refresh-cw"
          onClick={() => {
            window.location.reload();
          }}
        >
          {t("errors.page.reload")}
        </Button>{" "}
        <LinkButton to="/" icon="house">
          {t("errors.page.overview")}
        </LinkButton>
      </p>
      <ReferenceLine reference={reference} />
      {summary === "" ? null : (
        <details>
          <summary>{t("errors.page.details")}</summary>
          <p>
            <code>{summary}</code>
          </p>
        </details>
      )}
    </div>
  );
}
