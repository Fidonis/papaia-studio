/**
 * Applying a configuration document from a form (configuration as code,
 * ADR-0023): the same `PUT /config/{collection}/{name}` the CLI uses, so a
 * change made in the console is recorded, diffed and four-eyes-checked
 * exactly like one from a repository.
 *
 * The dialog always shows a dry run first. Collections that grant power
 * (role mappings, clearances, egress targets, builder clients) answer
 * `pending_confirmation`: nothing changes until a second administrator
 * approves the change under Policies -> Pending changes.
 */
import { type ReactNode, useState } from "react";

import { useWrite } from "../../../api/queries";
import type { ConfigApplyResult, ConfigCollection } from "../../../api/types";
import { Button } from "../../../components/Button";
import { CodeBlock } from "../../../components/CodeBlock";
import { Dialog } from "../../../components/Dialog";
import { Alert, ErrorState } from "../../../components/Feedback";
import { useToast } from "../../../components/Toasts";
import { useI18n } from "../../../i18n";

export interface ConfigApplyDialogProps {
  readonly open: boolean;
  readonly title: string;
  readonly description?: string;
  readonly collection: ConfigCollection;
  /** Document name; `null` while the form has no valid name yet. */
  readonly name: string | null;
  /** The spec to apply, or `null` while the form is invalid. */
  readonly spec: Readonly<Record<string, unknown>> | null;
  readonly onClose: () => void;
  /** The form fields. */
  readonly children: ReactNode;
}

/** Plain-language outcome of an apply call. */
export function outcomeKey(result: ConfigApplyResult): "adminArea.config.outcome.applied" | "adminArea.config.outcome.unchanged" | "adminArea.config.outcome.pending" | "adminArea.config.outcome.dryRun" {
  switch (result.status) {
    case "applied":
      return "adminArea.config.outcome.applied";
    case "unchanged":
      return "adminArea.config.outcome.unchanged";
    case "pending_confirmation":
      return "adminArea.config.outcome.pending";
    case "dry_run":
      return "adminArea.config.outcome.dryRun";
  }
}

export function ConfigApplyDialog({ open, title, description, collection, name, spec, onClose, children }: ConfigApplyDialogProps): ReactNode {
  const { t } = useI18n();
  const toast = useToast();
  const [preview, setPreview] = useState<{ readonly key: string; readonly result: ConfigApplyResult } | null>(null);
  const dryRun = useWrite("applyConfig");
  const apply = useWrite("applyConfig", {
    onSuccess: (result) => {
      toast.show(t(outcomeKey(result)), result.status === "pending_confirmation" ? "info" : "success");
      setPreview(null);
      onClose();
    },
  });
  // A preview belongs to exactly one document state; editing invalidates it.
  const key = JSON.stringify([name, spec]);
  const current = preview?.key === key ? preview.result : null;
  const ready = name !== null && spec !== null;

  return (
    <Dialog
      open={open}
      title={title}
      {...(description === undefined ? {} : { description })}
      onClose={() => {
        setPreview(null);
        dryRun.reset();
        apply.reset();
        onClose();
      }}
      size="lg"
      dismissible={false}
      footer={
        <>
          <Button
            disabled={!ready}
            busy={dryRun.isPending}
            icon="git-compare"
            onClick={() => {
              if (name === null || spec === null) return;
              dryRun.mutate([collection, name, { spec }, true], {
                onSuccess: (result) => {
                  setPreview({ key, result });
                },
              });
            }}
          >
            {t("adminArea.config.check")}
          </Button>
          <Button
            variant="primary"
            disabled={!current?.changed}
            busy={apply.isPending}
            onClick={() => {
              if (name === null || spec === null) return;
              apply.mutate([collection, name, { spec }, false]);
            }}
          >
            {t("adminArea.config.apply")}
          </Button>
        </>
      }
    >
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
        }}
      >
        {children}
      </form>
      {dryRun.isError ? <ErrorState error={dryRun.error} triggered /> : null}
      {apply.isError ? <ErrorState error={apply.error} triggered /> : null}
      {current === null ? (
        <p className="meta">{t("adminArea.config.checkFirst")}</p>
      ) : current.changed ? (
        <div className="stack-sm">
          <CodeBlock code={current.diff === "" ? t("adminArea.config.newDocument") : current.diff} title={t("adminArea.config.diff")} maxHeight="16rem" />
          <Alert tone="info">
            <p>{t("adminArea.config.fourEyesHint")}</p>
          </Alert>
        </div>
      ) : (
        <Alert tone="success">
          <p>{t("adminArea.config.outcome.unchanged")}</p>
        </Alert>
      )}
    </Dialog>
  );
}
