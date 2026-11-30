/**
 * Built-in quiz (max Q2). Only pass/fail and the resulting level are stored
 * server-side; no scores, attempts or durations (spec §6.1). All questions
 * must be answered before submitting; unanswered ones are announced.
 *
 * The progress bar counts answered questions in the browser only; it is
 * never sent, because the time and order of answering are exactly the kind
 * of behaviour data the platform promises not to collect.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type SubmitEvent, type ReactNode, useRef, useState } from "react";
import { useParams } from "react-router";

import { useApi } from "../../api/context";
import type { Quiz } from "../../api/types";
import { Button, LinkButton } from "../../components/Button";
import { Alert, ErrorState, Loading } from "../../components/Feedback";
import { ChoiceGroup } from "../../components/Form";
import { PageHeader } from "../../components/PageHeader";
import { useI18n } from "../../i18n";
import "./qualification.css";

function QuizForm({ quiz }: { readonly quiz: Quiz }): ReactNode {
  const { t } = useI18n();
  const api = useApi();
  const client = useQueryClient();
  const [answers, setAnswers] = useState<Record<string, string[]>>({});
  const [missing, setMissing] = useState<readonly string[]>([]);
  const summary = useRef<HTMLDivElement>(null);
  const submit = useMutation({
    // The version pins the answers to the questions shown (a newer quiz version is not mixed in).
    mutationFn: () => api.submitQuiz(quiz.id, { answers, version: quiz.version }),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: ["qualification"] });
    },
  });

  if (submit.isSuccess) {
    return submit.data.passed ? (
      <Alert tone="success" title={t("quiz.passedTitle")} live="polite">
        <p>{t("quiz.passed", { level: `Q${String(submit.data.level)}` })}</p>
        <LinkButton to="/qualification">{t("quiz.back")}</LinkButton>
      </Alert>
    ) : (
      <Alert tone="warning" title={t("quiz.failedTitle")} live="polite">
        <p>{t("quiz.failed")}</p>
        <Button onClick={() => {
          setAnswers({});
          submit.reset();
        }}>
          {t("quiz.retry")}
        </Button>
      </Alert>
    );
  }

  const onSubmit = (event: SubmitEvent): void => {
    event.preventDefault();
    const open = quiz.questions.filter((q) => (answers[q.id] ?? []).length === 0).map((q) => q.id);
    setMissing(open);
    if (open.length > 0) {
      summary.current?.focus();
      return;
    }
    submit.mutate();
  };

  const answered = quiz.questions.filter((q) => (answers[q.id] ?? []).length > 0).length;
  return (
    <form onSubmit={onSubmit} noValidate className="stack">
      <div className="quiz-progress">
        <progress max={Math.max(1, quiz.questions.length)} value={answered} aria-hidden="true" />
        <span className="meta" aria-live="polite">
          {t("learn.answered", { done: answered, total: quiz.questions.length })}
        </span>
      </div>
      <div ref={summary} tabIndex={-1}>
        {missing.length > 0 ? (
          <Alert tone="danger" live="assertive">
            <p>{t("quiz.unanswered", { count: missing.length })}</p>
          </Alert>
        ) : null}
      </div>
      <ol>
        {quiz.questions.map((q) => (
          <li key={q.id}>
            <ChoiceGroup
              label={q.text}
              hint={q.multiple ? t("quiz.multiple") : undefined}
              multiple={q.multiple}
              options={q.options.map((o) => ({ value: o.id, label: o.text }))}
              selected={answers[q.id] ?? []}
              onChange={(sel) => {
                setAnswers((a) => ({ ...a, [q.id]: sel }));
              }}
              error={missing.includes(q.id) ? t("quiz.answerRequired") : undefined}
            />
          </li>
        ))}
      </ol>
      {submit.isError ? <ErrorState error={submit.error} triggered /> : null}
      <Button type="submit" variant="primary" busy={submit.isPending}>
        {t("quiz.submit")}
      </Button>
    </form>
  );
}

export function QuizPage(): ReactNode {
  const { moduleId = "" } = useParams();
  const { t, locale } = useI18n();
  const api = useApi();
  const query = useQuery({ queryKey: ["quiz", moduleId, locale], queryFn: () => api.quiz(moduleId, locale), staleTime: Infinity });
  return (
    <>
      <PageHeader title={t("quiz.title")} intro={t("quiz.intro")} breadcrumbs={[{ label: t("qualification.title"), to: "/qualification" }, { label: t("quiz.title") }]} />
      {query.isPending ? <Loading /> : null}
      {query.isError ? <ErrorState error={query.error} onRetry={() => void query.refetch()} /> : null}
      {query.isSuccess ? <QuizForm quiz={query.data} /> : null}
    </>
  );
}
