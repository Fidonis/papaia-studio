/**
 * "Hidden in this profile" note (contract §4 M9).
 *
 * A size profile only simplifies the menu; a hidden area stays reachable by
 * URL (bookmarks, links in mails) and the server still enforces every rule.
 * Arriving on such a page without explanation would be confusing, so the page
 * says that the current profile hides it from the menu. Only platform
 * administrators get the link to the profile settings (UI-10): for everyone
 * else it would lead to a page they cannot use.
 */
import type { ReactNode } from "react";
import { Link } from "react-router";

import { useSession } from "../api/context";
import { Alert } from "../components/Feedback";
import { PLATFORM_ROLES } from "../features/admin/permissions";
import { useI18n } from "../i18n";
import { hiddenItemFor } from "./navigation";

export function HiddenInProfileNote({ pathname, search, hidden }: {
  readonly pathname: string;
  readonly search: URLSearchParams;
  readonly hidden: ReadonlySet<string>;
}): ReactNode {
  const { t } = useI18n();
  const admin = useSession().user.roles.includes(PLATFORM_ROLES.platformAdmin);
  if (hidden.size === 0) return null;
  const item = hiddenItemFor(pathname, search, hidden);
  // The audit page explains itself where the platform reads audit centrally.
  if (item === undefined || item.id === "audit") return null;
  return (
    <Alert tone="info">
      <p>
        {t("adminArea.profile.hiddenNote")}
        {admin ? (
          <>
            {" "}
            <Link to="/admin/settings?tab=profile">{t("adminArea.profile.hiddenNoteLink")}</Link>
          </>
        ) : null}
      </p>
    </Alert>
  );
}
