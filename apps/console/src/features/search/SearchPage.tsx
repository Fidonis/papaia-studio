/**
 * "Suchen" (S-24 Nr. 3): the second entry of the frame navigation, in place of
 * the search field of the former header.
 *
 * One field searches the console's pages the person may open (the same
 * commands the command palette offers, ranked the same way) and hands the
 * words to the app catalog's own search. The words live in the address
 * (`?q=`), so a search can be shared and survives a reload. Nothing is sent
 * to the server here; the catalog search runs on the catalog page.
 */
import { classes } from "@papaia/kit";
import { type ReactNode, type SubmitEvent, useId, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { Button } from "../../components/Button";
import { Icon } from "../../components/Icon";
import { Input } from "../../components/Form";
import { PageHeader } from "../../components/PageHeader";
import { useI18n } from "../../i18n";
import { useCommands } from "../../lib/commands";
import { fuzzyFilter } from "../../lib/fuzzy";
import { OwnDrafts } from "../catalog/OwnDrafts";

/** Longest search text taken from the address or the field (the catalog's limit). */
export const MAX_SEARCH_LENGTH = 200;
const MAX_RESULTS = 40;

export function SearchPage(): ReactNode {
  const { t } = useI18n();
  const id = useId();
  const [params, setParams] = useSearchParams();
  const query = (params.get("q") ?? "").slice(0, MAX_SEARCH_LENGTH);
  const [text, setText] = useState(query);
  const { commands } = useCommands();

  const pages = useMemo(
    () =>
      query.trim() === ""
        ? []
        : fuzzyFilter(
            commands.filter((c) => c.to !== undefined && c.to !== "/search"),
            query,
            (c) => [c.label, `${c.group} ${c.label}`, ...(c.keywords ?? [])],
          ).slice(0, MAX_RESULTS),
    [commands, query],
  );

  const submit = (event: SubmitEvent): void => {
    event.preventDefault();
    const wanted = text.trim().slice(0, MAX_SEARCH_LENGTH);
    setParams(wanted === "" ? {} : { q: wanted }, { replace: true });
  };

  return (
    <>
      <PageHeader title={t("search.title")} intro={t("search.intro")} />
      <div role="search" className="catalog__search">
        <form onSubmit={submit} className="catalog__search-form">
          <label htmlFor={id} className={classes.srOnly}>
            {t("search.label")}
          </label>
          <Input
            id={id}
            type="search"
            icon="search"
            value={text}
            maxLength={MAX_SEARCH_LENGTH}
            onChange={(e) => {
              setText(e.target.value);
            }}
          />
          <Button type="submit" variant="secondary">
            {t("search.submit")}
          </Button>
        </form>
      </div>
      {/* The shell registers its pages right after the first render; until then "no page matches" would be wrong. */}
      {query.trim() === "" || commands.length === 0 ? null : (
        <section aria-labelledby={`${id}-pages`}>
          <h2 id={`${id}-pages`}>{t("search.pages")}</h2>
          {pages.length === 0 ? (
            <p>{t("search.noPages", { query })}</p>
          ) : (
            <ul>
              {pages.map((page) => (
                <li key={page.id}>
                  <Link to={page.to ?? "/"}>
                    {page.icon === undefined ? null : <Icon name={page.icon} />} {page.label}
                  </Link>{" "}
                  <span>({page.group})</span>
                </li>
              ))}
            </ul>
          )}
          <p>
            <Link to={`/catalog?${new URLSearchParams({ q: query }).toString()}`}>{t("search.inCatalog", { query })}</Link>
          </p>
        </section>
      )}
      {query.trim() === "" ? null : <OwnDrafts query={query} />}
    </>
  );
}
