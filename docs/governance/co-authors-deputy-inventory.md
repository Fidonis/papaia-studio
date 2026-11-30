# Co-authors, the deputy rule and the inventory

Specification S-14 Nr. 2 and 4, GV-16 to GV-18; requirements OPS-24 and OPS-18.

## Co-authors

An owner invites co-authors of an app by account id. This release offers the API; the console
dialog ("Mitautor einladen" with the people search) is a separate change.

| Call | Who | Answer |
|---|---|---|
| `GET /api/v1/apps/{id}/co-authors` | owners, compliance readers, inventory administrators | `[{sub, display_name}]` |
| `POST /api/v1/apps/{id}/co-authors` `{"sub": "..."}` | owners | `201`; `422 co_author_unknown` (no active personal account), `422 co_author_is_owner`, `409 co_author_exists`, `422 co_authors_limit` (20) |
| `DELETE /api/v1/apps/{id}/co-authors/{sub}` | owners | `204`; `404` when not listed |

Everyone else gets `404`, as for an app they cannot see. Unknown body fields are refused.

* A co-author gains no access. The relation only changes attribution: every commit made while
  the person is listed names them in `commits.co_author_subs`; removing a co-author does not
  rewrite earlier commits.
* Separation of duties treats co-authors as authors. With four eyes on (always in `kritis`) they
  cannot review the version (`STUDIO-REVIEW-001`); with four eyes off a co-author holding the
  reviewer role may approve, and `review.approved` carries `selbstfreigabe: true`
  (see [four-eyes.md](four-eyes.md)).
* Trail events `app.co_author_added` and `app.co_author_removed` name the co-author by pseudonym.

## Deputy rule (GV-18)

Submitting a release whose manifest writes, sends or deletes (a tool permission with access
`write` or `delete`, any egress permission) needs an accountable person and a deputy who are two
different active people. Otherwise the request answers `422 deputy_required` with
`error_code: STUDIO-DEPUTY-001` and message key `release.deputy_required`; the refusal is on the
trail as `release.deputy_missing`. Apps that only read keep the earlier rule (shared apps need
owners, private reading apps do not).

## Inventory (`papaia.inventory/1`)

`GET /internal/v1/tenants/{tenant}/inventory` (internal credential or mTLS, like every
`/internal/v1` route) answers Studio's part of the platform inventory. The manager asks it on
every request and keeps no copy. One item per app:

| Field | Source |
|---|---|
| `id` | `studio:app:<app id>` |
| `title`, `version`, `state` | app name; number of the live release, else of the newest, else `0`; `entwurf`, `privat`, `freigegeben`, `angehalten`, `stillgelegt` |
| `owner_sub`, `deputy_sub` | owners of the app (creator when no accountable person is set) |
| `approver_sub`, `approved_at` | last approval of the live release; absent when it went live without review |
| `shared_with`, `catalog_entries`, `max_data_class` | manifest of that release (widest effect per entry) |
| `created_at`, `last_used_at`, `confirmed_at` | days without time of day |
| `flags` | `confirmation_due` (12 months), `deputy_missing`, `owner_inactive`, `unused_180d` (180 days) |

The document is validated against the kit schema before it is sent and carries the kit's
checksum. It holds no content: no rows, no code, no free text other than the app title. Group and
catalogue names outside the kit's name pattern are written in lower case when that fits and left
out otherwise.
