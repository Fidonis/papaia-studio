/** Finds a person by name in the platform's account list, or takes the subject id directly. */
import { type ReactNode, useState } from "react";

import { useRead } from "../../../api/queries";
import { EmptyState, ErrorState } from "../../../components/Feedback";
import { RadioGroup, TextField } from "../../../components/Form";
import { useI18n } from "../../../i18n";

export function PersonPicker({ value, onChange }: { readonly value: string; readonly onChange: (sub: string) => void }): ReactNode {
  const { t } = useI18n();
  const [q, setQ] = useState("");
  const users = useRead("users", [{ q: q.trim(), limit: 20, active: true }], { enabled: q.trim().length >= 2 });
  return (
    <div className="stack-sm">
      <TextField type="search" icon="search" label={t("adminArea.access.findPerson")} hint={t("adminArea.access.findPersonHint")} value={q} onChange={setQ} />
      {users.isError ? <ErrorState error={users.error} /> : null}
      {users.data !== undefined && q.trim().length >= 2 ? (
        users.data.items.length === 0 ? (
          <EmptyState>{t("adminArea.access.noPeople")}</EmptyState>
        ) : (
          <RadioGroup
            label={t("adminArea.access.person")}
            variant="cards"
            value={value}
            onChange={onChange}
            options={users.data.items.map((u) => ({ value: u.sub, label: u.display_name ?? u.sub, description: [u.department, u.sub].filter((x) => x !== null && x !== "").join(" · ") }))}
          />
        )
      ) : null}
      <TextField label={t("adminArea.access.subject")} hint={t("adminArea.access.subjectHint")} value={value} onChange={onChange} />
    </div>
  );
}
