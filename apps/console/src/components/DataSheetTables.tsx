/**
 * A release's tables in words: class, personal columns, the author's "not
 * personal" declarations, who may do what and how long entries are kept
 * (usability review). The review page and the app's security sheet show the
 * same server answer (`ReviewDataSheetOut`) with this one component; the
 * identifiers stay in the change list and the code.
 */
import type { ReactNode } from "react";

import type { Schemas } from "../api/schema";
import { useI18n } from "../i18n";
import { rightsWords } from "../features/builder/shareText";

type Sheet = Schemas["ReviewDataSheetOut"];
type Grant = Sheet["tables"][number]["grants"][number];

export function DataSheetTables({
  sheet,
  tableHeading = "h3",
}: {
  readonly sheet: Sheet;
  readonly tableHeading?: "h3" | "h4";
}): ReactNode {
  const tr = useI18n();
  const { t, tp, label } = tr;
  const Heading = tableHeading;
  const who = (g: Grant): string =>
    g.who === "owner"
      ? t("manifestForm.storage.grants.owner")
      : g.who === "audience"
        ? t("manifestForm.storage.grants.audience")
        : (g.label ?? t("review.sheet.group", { group: g.group ?? "" }));
  return (
    <>
      <dl className="dl">
        <div className="dl__row">
          <dt>{t("review.sheet.retention")}</dt>
          <dd>
            {sheet.retention_days == null
              ? t("dataSheet.notSet")
              : tp("dataSheet.days", sheet.retention_days)}
          </dd>
        </div>
      </dl>
      {sheet.tables.length === 0 ? (
        <p className="meta">{t("review.sheet.noTables")}</p>
      ) : (
        sheet.tables.map((table) => (
          <div key={table.name} className="stack-sm">
            <Heading>
              {t("review.sheet.table", { name: table.name })}{" "}
              <span className="meta">
                {tp("review.sheet.tableFacts", table.columns, {
                  class: label("dataClass", table.data_class),
                })}
              </span>
            </Heading>
            <dl className="dl">
              <div className="dl__row">
                <dt>{t("review.sheet.personal")}</dt>
                <dd>
                  {table.personal_columns.length === 0
                    ? t("dataSheet.none")
                    : table.personal_columns.join(", ")}
                </dd>
              </div>
              {/* The author's word that data is not about people: the reviewer judges it (N1, ADR-0061). */}
              {(table.not_personal ?? []).length === 0 ? null : (
                <div className="dl__row">
                  <dt>{t("review.sheet.notPersonal")}</dt>
                  <dd>
                    <ul className="desk-models">
                      {(table.not_personal ?? []).map((d) => (
                        <li key={d.column ?? ""}>
                          {d.column == null
                            ? t("review.sheet.notPersonalTable", {
                                reason: d.reason,
                              })
                            : t("review.sheet.notPersonalColumn", {
                                column: d.column,
                                reason: d.reason,
                              })}
                        </li>
                      ))}
                    </ul>
                  </dd>
                </div>
              )}
              <div className="dl__row">
                <dt>{t("review.sheet.rights")}</dt>
                <dd>
                  <ul className="desk-models">
                    {table.grants.map((g) => (
                      <li key={`${g.who}-${g.group ?? g.label ?? ""}`}>
                        {who(g)}:{" "}
                        {rightsWords(
                          tr,
                          g.operations,
                          g.rows,
                          g.assign ?? false,
                        )}
                      </li>
                    ))}
                  </ul>
                </dd>
              </div>
            </dl>
          </div>
        ))
      )}
    </>
  );
}
