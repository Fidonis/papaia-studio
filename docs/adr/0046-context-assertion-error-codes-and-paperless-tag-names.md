---
status: accepted
date: 2026-11-15
decision-makers: papaia Studio maintainers
consulted: ADR-0034 (app context assertion); ADR-0041 (document classification); release 0.2 contract §5 S1, §5 S4, §8 EXT-1 to EXT-3
informed: gateway, core and deploy builders, operators of the MCP servers, product owner
---

# App context assertion error codes, and tag names in Paperless results

## Context and problem statement

The external MCP servers (contract §8) were built before the shared verifier package and its test
vectors (§5 S1) existed. S1 lists the error codes and the order of the checks, but leaves open
which code some failures report: a wrong `typ`, a `nbf` in the future, an `aud` given as a list, an
algorithm other than ES256, an unreachable gateway JWKS, and whether structural defects are
reported before the signature check. Two implementations that choose differently would disagree
on the same input, and the vectors are meant to be the shared truth.

EXT-3 asked to "add `tags` (names)" to Paperless document results. Paperless already returns
`tags`, as ids; the write tools (`update_document`, `upload_document`) take ids. Replacing the ids
with names would break existing clients. S4 also models one `items` key per connector, while the
Paperless tools differ: `search_documents` returns documents under `results`, `get_document` and
`get_document_content` return one document at the top level, and `get_document_content` carried no
tags at all, so OCR text of an HR document could not be classified.

## Decision drivers

- One verdict and one code per input across every implementation.
- Fail closed: a missing key, an unreadable tag or an unknown format never lowers a label.
- No breaking change in the published MCP servers.

## Decision outcome

**Error codes (S1).** Checks run in this order, each failure with this code:

| Step | Failure | Code |
|---|---|---|
| 0 | header absent or empty | `missing` |
| 1 | not three segments, segment not base64url or not a JSON object, `typ` not `papaia-studio-context+jwt`, a required claim (`ty_app`, `ty_ver`, `ty_tenant`, `ty_scope`, `ty_tok`, `jti`) not a non-empty string, `iat`/`nbf`/`exp` not a number | `malformed` |
| 2 | `alg` not ES256, `kid` missing or unknown, key not an EC P-256 signing key, signature not 64 bytes or invalid, gateway JWKS unreachable | `signature` |
| 3 | `iss` differs | `issuer` |
| 4 | `aud` not a single string or not accepted | `audience` |
| 5 | `now > exp + leeway` or `now + leeway < nbf` | `expired` |
| 6 | `exp <= iat`, `exp − iat > 60` or `now + leeway < iat` | `lifetime` |
| 7 | `jti` seen before (recorded only after every check passed) | `replay` |
| 8 | `ty_tok` differs from SHA-256 of the presented bearer | `token_binding` |
| 9 | `sub` differs from the bearer's `sub` | `subject` |
| 10 | `ty_scope` not `tool:<connector>/<tool>:<access>`, or names another tool | `scope` |

The vector file built to this table ships in each external server repository as
`tests/vectors/studio_context_v1.json` (30 cases, fixed `now`, public key only). The core verifier
package adopts it unchanged as `packages/context-verifier/vectors/v1.json`; if the core package
needs another case, it is added to all copies.

**Paperless tag names (EXT-3, S4).** `search_documents`, `get_document` and
`get_document_content` keep `tags` (ids) and add `tag_names` (names, same order), resolved as the
calling person sees them. `get_document_content` also returns `tags`. A document whose tags cannot
all be resolved gets no `tag_names` key, so S4's `when_unreadable` applies instead of the document
looking untagged. The Paperless example for S4 therefore uses `attribute: tag_names`,
`match_on: name`.

**Items per tool (S4).** `document_classification.items` accepts either one string for all listed
tools or a mapping from tool name to item key (`""` = the result is one item), for example
`{search_documents: results, get_document: "", get_document_content: ""}`. Tools whose results
carry no tags (`download_document`, `get_document_metadata`, `get_notes`) are not listed for
classification; their catalog class must already be the highest class of any rule, or they stay
out of app catalogs.

### Consequences

- Good, because the servers and the core verifier agree on every vector case before the core
  package exists.
- Good, because no Paperless client breaks and an unresolvable tag raises, never lowers, a label.
- Bad, because S4's model gains a second form for `items` (core and console must accept both).
- Neutral: one extra Paperless request per document tool call (tag lookup, chunked by 100 ids).

### Confirmation

Each external repository runs every vector case in its test suite; the Paperless repository tests
the result shape (`tag_names` order, omission on unresolved or refused lookups, chunking).

## More information

Contract §5 S1, §5 S4, §8. The external branches are named `feat/studio-context-assertion`;
the contract's `feat/papaia-studio-context` describes the same change.
