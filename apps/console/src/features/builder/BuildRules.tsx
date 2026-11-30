/**
 * "Build rules" (contract §5 S3).
 *
 * People who build with an outside chat assistant need the platform's rules
 * in a form they can paste: use the SDK for data, no network calls, only
 * vetted libraries. The server serves the prompt pack in the UI language;
 * the panel shows it, offers "Copy for chat assistant" and lists the vetted
 * libraries with versions and licences.
 */
import { classes } from "@papaia/kit";
import { type ReactNode, useState } from "react";

import { useRead } from "../../api/queries";
import { Button } from "../../components/Button";
import { CodeBlock } from "../../components/CodeBlock";
import { Drawer } from "../../components/Dialog";
import { useI18n } from "../../i18n";
import { QueryView } from "../admin/shared/ui";
import { TableWrap } from "../../components/TableWrap";

export function BuildRulesDrawer({ open, onClose }: { readonly open: boolean; readonly onClose: () => void }): ReactNode {
  const { t, locale } = useI18n();
  const pack = useRead("promptPack", [locale], { enabled: open });
  const [copied, setCopied] = useState(false);
  return (
    <Drawer open={open} title={t("builder.rules.title")} onClose={onClose} size="lg">
      <QueryView query={pack}>
        {(p) => (
          <div className="stack">
            <p className="meta">{t("builder.rules.intro")}</p>
            <div className="btn-row">
              <Button
                variant="primary"
                icon={copied ? "check" : "copy"}
                onClick={() => {
                  void navigator.clipboard.writeText(p.markdown).then(() => { setCopied(true); }, () => { setCopied(false); });
                }}
              >
                {copied ? t("builder.rules.copied") : t("builder.rules.copy")}
              </Button>
            </div>
            <p className={classes.srOnly} role="status">
              {copied ? t("builder.rules.copied") : ""}
            </p>
            <CodeBlock code={p.markdown} title={t("builder.rules.pack")} maxHeight="24rem" />
            <h3>{t("builder.rules.libraries")}</h3>
            <TableWrap label={t("builder.rules.libraries")}>
              <table className="table">
                <caption className={classes.srOnly}>{t("builder.rules.libraries")}</caption>
                <thead>
                  <tr>
                    <th scope="col">{t("builder.rules.library")}</th>
                    <th scope="col">{t("builder.rules.version")}</th>
                    <th scope="col">{t("builder.rules.license")}</th>
                    <th scope="col">{t("builder.rules.purpose")}</th>
                  </tr>
                </thead>
                <tbody>
                  {p.libraries.map((l) => (
                    <tr key={`${l.name}@${l.version}`}>
                      <th scope="row">{l.name}</th>
                      <td className="mono">{l.version}</td>
                      <td>{l.license}</td>
                      <td>{l.purpose}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TableWrap>
          </div>
        )}
      </QueryView>
    </Drawer>
  );
}
