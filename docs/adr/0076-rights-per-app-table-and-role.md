---
status: accepted
date: 2026-11-23
decision-makers: platform product owner, papaia Studio maintainers
consulted: data protection officer (row scope and the owner column)
informed: app authors through the builder, reviewers through the capability diff
---

# Rights per app table and role

## Context and problem statement

Until now a `store` permission opened every table of an app to every person who could run the
app. Apps that collect notes, requests or checklists need finer rights: one group reads, another
group writes, and in some tables each person sees only the entries they made (STU-08). The check
must happen on the server for every request; what the app or the builder shows is never the
control.

## Decision drivers

- Least privilege by default: a table nobody declared rights for is not open to everybody.
- The setting is part of the version, so it is reviewed like every other capability.
- No filter an app sends may widen the rows a person reaches.
- The answer to a refused call does not tell whether the table, the rows or the right is missing.

## Decision outcome

> Amended by [ADR-0093](0093-grants-for-everyone-who-may-open-an-app.md): a third subject,
> `audience`, stands for every person who may open the app; the simple builder keeps grants when it
> writes the tables, and sharing an app asks for the rights per table.

- `StoreTable.grants[]` in the manifest: `who` (`owner` or `group` with the group `id` and a
  display `label`), the operations `read`, `insert`, `update`, `delete` (each `false` unless
  named) and `rows` (`all` or `own`). Unknown fields, a grant that allows nothing and two grants
  for the same subject are refused. Without grants only the owners (author and owners of the
  release) may use the table; declared grants replace that default, so an author who adds the
  first group keeps the owner grant explicitly (the builder adds it).
- The gateway evaluates the grants (`papaia_studio_core.manifest.table_access`) after the policy
  decision and before the storage is used, for `store.query`, `store.insert`, `store.update`,
  `store.delete`, table exports and assistant queries over a table. A missing right ends the call
  with `forbidden_or_not_found`, module code `STUDIO-STORE-001`, reason `store_no_grant`, and a
  `deny` record in the decision log. When several grants match, the widest row scope wins.
- Every row carries `_owner_sub` (the creator's `sub`). For `rows: own` the gateway appends
  `_owner_sub = <sub>` to every statement of the operation, including the label probes, and sets
  `papaia.owner_sub` for the transaction; a PostgreSQL row-level policy (`papaia_own_rows`,
  forced for the table owner) enforces the same rule in the database. Without the setting (erasure,
  retention) the policy lets every row through.
- Rows written before the column existed keep `_owner_sub = NULL` and are reachable only through
  `rows: all`. `_created_by` (pseudonym) is still written for retention and erasure tooling.
- The capability diff reports grant changes as `store_grant`. A grant that allows a new operation
  or widens `own` to `all` is reviewed at least at tier T (the table's class tier when higher);
  narrowing is reviewed at tier G. A display-label change is no capability change.

### Consequences

- Good: a refused write or read never reaches the storage; the rule holds in the database too.
- Good: "more rights" in a released app always means a new review (STU-08-A4).
- Neutral: existing apps with tables and no grants are usable by their owners only after the
  upgrade; authors declare grants in the builder and submit a new version.
- Follow-up: grants bound to share roles (`viewer`, `editor`) follow with the share table; the
  launch descriptor and the blocks will show actions without a right as inactive; the data class
  of a writable table will be checked against the reading functions; old rows can be assigned
  from their pseudonym once the principal directory is available to the gateway.

### Amendment 2026-12-25

[ADR-0104](0104-entries-handed-over-to-a-process.md) adds the row scope `involved` between `own` and `all` (rows
the person created or that are assigned to them), the grant `assign`, and a second row-level policy, for tables
whose entries are assigned to people. Other tables and existing grants are unchanged.
