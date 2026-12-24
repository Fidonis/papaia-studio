/**
 * Texts of the share dialog (spec S-13 no. 4, S-26): the fixed sentence for
 * apps with connections, one line per app table, and the name of a share.
 *
 * Pure functions over the server's answers, so the dialog, the list and the
 * tests say the same thing.
 */
import type { AppShare, ShareLabel, ShareTable } from "../../api/types";
import type { Translator } from "../../i18n";

/** Whom a table grant names: the owners, everyone who may open the app, or a group by display name. */
interface Subject {
  readonly owner: boolean;
  readonly audience?: boolean;
  readonly label?: string | null;
}

/**
 * "Every person sees in this app only the data they may see in <connection>
 * themselves ..." for apps reading from connections; `undefined` without one.
 */
export function rightsSentence(tr: Translator, connections: readonly string[]): string | undefined {
  const [first] = connections;
  if (first === undefined) return undefined;
  const place = connections.length === 1 ? tr.t("sharing.placeOne", { name: first }) : tr.t("sharing.placeMany");
  return tr.t("sharing.rightsSentence", { place });
}

function subjects(tr: Translator, items: readonly Subject[]): string {
  if (items.length === 0) return tr.t("sharing.nobody");
  return items.map((s) => (s.owner ? tr.t("sharing.owners") : s.audience === true ? tr.t("sharing.everyone") : (s.label ?? ""))).join(", ");
}

/** "Table ‘notes’: read: … · write: …" */
export function tableLine(tr: Translator, table: Pick<ShareTable, "table" | "readers" | "writers">): string {
  return tr.t("sharing.tableLine", { table: table.table, readers: subjects(tr, table.readers), writers: subjects(tr, table.writers) });
}

/** A display name in the interface language. */
export function labelText(tr: Translator, label: ShareLabel): string {
  return tr.locale === "de" ? label.de : label.en;
}

/** Name of a share: display name, else the bound id, else the kind. */
export function shareLabel(tr: Translator, share: Pick<AppShare, "audience_kind" | "principal" | "label">): string {
  if (share.label !== null) return labelText(tr, share.label);
  if (share.principal !== null) return share.principal;
  return share.audience_kind === "only_me" ? tr.t("sharing.onlyMe") : tr.t("sharing.wholeOrganisation");
}
