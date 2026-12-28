/** "Answer by ..." of a data subject request: one calendar month after it came in. */
import type { ReactNode } from "react";

import { type AnswerDue, slaStateOf } from "../../api/types";
import { Badge } from "../../components/Feedback";
import { useI18n } from "../../i18n";

/** Nothing on an older control plane, which names no date. */
export function DueLine({ request }: { readonly request: AnswerDue }): ReactNode {
  const { t, date } = useI18n();
  const due = request.due_at;
  if (due === undefined || due === null) return null;
  const text = t("corrections.dueBy", { date: date(due) });
  return <p className="meta">{slaStateOf(due) === "ok" ? text : <Badge tone={slaStateOf(due) === "overdue" ? "danger" : "warning"}>{text}</Badge>}</p>;
}
