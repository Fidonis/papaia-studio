---
status: accepted
date: 2026-11-30
decision-makers: platform product owner (Marko Boehm), papaia Studio maintainers
consulted: ADR-0008 (builder data ceiling), ADR-0020 (information flow), ADR-0021 (builder channel), ADR-0034 (app context assertion), ADR-0044 (knowledge map, find), ADR-0058 (block apps), papaia-assist ADR 0006, 0007, 0027, 0029, 0030, 0032
informed: papaia-assist, papaia-flow and papaia core maintainers
---

# Apps as assistant capabilities

## Context and problem statement

papaia-assist embeds assistants in the channels people already use: Microsoft Teams (direct chats
and group rooms), mail and the suite's chat client. People ask them things a Studio app already
answers ("how much toner is left?", "which defects are open?") or want a new app ("build me a
leave list"). Studio apps today run only in the console: app code is JavaScript in a sandboxed
frame, and every data call goes through the shell bridge with a cookie session. No Studio surface
accepts an assistant's identity, and nothing says which app data may leave the console towards a
chat room.

The product owner's clarification: assistants are the channel, Studio apps are capabilities of
those assistants. Defaults: group rooms receive public content only (refined by the owner
decision below: smallest common denominator up to 100 members); every assistant write needs a
confirmation card; exposing an app needs the app owner's consent and Studio's review; Studio audits
each call while Assist only counts calls.

## Decision drivers

- An assistant never sees more than the person it works for, and never more than the room allows.
- Nothing becomes reachable from a channel without the app owner's opt-in and a review.
- App code never runs outside the console frame; assistant access must be declarative and executed
  by the gateway with the same policy engine, labels and kill switches as browser calls.
- No new long-lived credentials; the assistant uses the person's own token (Assist ADR 0027).
- Works council: Studio keeps the per-call record (like a browser call), Assist only counts
  (Assist ADR 0032 point 10).
- Assist's tool contract (ADR 0032): MCP over streamable HTTP, one audience per server, typed
  read-only tools, stable fingerprints, one page of tools, at most 256 kB per answer.

## Considered options

1. Let assistants call the existing builder MCP server or the shell RPC.
2. Run app code server-side for assistants.
3. Declarative capabilities in the manifest (`spec.assistant`), executed by the gateway on a new
   channel `assistant` that accepts only the person's token exchanged for Studio's assistant
   audience plus Assist's signed context.

## Decision outcome

Chosen option: 3. Option 1 fails on identity (builder tokens are gateway-issued and bound to a
registered builder client; the shell RPC needs a cookie session and a frame) and on governance
(nothing says which data an app agrees to answer outside the console). Option 2 would put
unreviewed author code on the server side of the information-flow boundary.

The work is split into five phases; phases 1 and 2 are decided here and implemented, phases 3 to 5
are the proposed direction and need their own decision when they start. The acceptance of this ADR
(2026-11-30) covers phases 1 and 2 with the owner decisions and the amendment below; it does not
decide phases 3 to 5.

### Phase 1 (decided): read path

1. **Manifest `spec.assistant.queries`.** Optional; absent means the app is invisible to
   assistants. Each query has a `name` (`^[a-z][a-z0-9_]{1,30}$`), a `title` and optional
   `description` in German and/or English, example phrases per language (at most 12, 1 to 80
   characters), a `source` (exactly one data `view` or one store `table` of the app), `params`
   (view parameters or equality filters on table columns) bound `from_claim`, `from_input` or to
   a fixed `value`, typed `inputs` (string, integer, number, boolean; at most 12; string length,
   choices, minimum and maximum), the selected `columns` (1 to 20) and `max_rows` (1 to 50,
   default 20).
2. **Narrow only.** The model refuses a query whose view has no view permission, whose table is
   not declared with a store permission, whose parameters are already bound by the view
   permission (those bindings stay authoritative for every caller), whose columns are unknown or
   hold attachments or JSON, and whose inputs are unused or undeclared. `spec.assistant` never
   widens what the app may read.
3. **Scope `assistant:<query>`.** A new scope kind. It is part of the declared and approved scope
   set, the capability diff, the kill list (kill level `scope`) and the decision log like every
   other scope.
4. **Data class derived, decided at check time.** A view query takes the view's catalog class, a
   table query the table floor joined with the selected columns. The preset field
   `assistant_max_class` (default `internal`, floor: never above `personal`) caps it: a query
   above it is a blocking finding (`manifest.assistant_class_too_high`); personal answers and
   queries without example phrases are warnings.
5. **Review.** The trigger `assistant_exposed` raises the tier to at least T (team review); the
   query's own class raises it further (personal: H). A changed query definition is the change
   kind `assistant_query`. The review page says in plain words which questions assistants may ask
   and from which source. The owner's consent is the opt-in in the manifest, written by the owner
   in the settings form ("Für Assistenten bereitstellen"); a query is offered only from the app's
   **current, reviewed** release whose approved scopes contain it.
6. **Channel `assistant` (gateway).** Off by default (`PAPAIA_STUDIO_ASSISTANT_ENABLED`). A call
   carries:
   - a bearer token from the identity provider: signature against the configured JWKS, `iss` the
     configured issuer, **exactly one** audience equal to `PAPAIA_STUDIO_ASSISTANT_AUDIENCE`
     (default `papaia-studio-assist`), `azp` in `PAPAIA_STUDIO_ASSISTANT_AUTHORIZED_PARTIES`
     (default `assist-gate`), lifetime at most 300 s, `sub` present. Tokens with `client_id`
     (service accounts) are refused, also when they carry a person id: an assistant always acts
     for a person. Claims are mapped with the gateway's claim mapping, including `person_id`
     (CORE-P01);
   - `X-Papaia-Assist-Context`: compact JWS, `typ` `papaia-assist-context+jwt`, ES256 only, key by
     `kid` from `PAPAIA_STUDIO_ASSISTANT_CONTEXT_JWKS_URL` or `_CONTEXT_JWKS` (`_FILE`), `iss` equal to
     `PAPAIA_STUDIO_ASSISTANT_CONTEXT_ISSUER`, `aud` equal to the Studio audience, lifetime at most
     60 s, `jti` used once (shared store), `ty_tok` the SHA-256 (base64url) of the bearer, `sub`
     equal to the token's subject, `act.sub` of the form `assist:<id>`, and `ty_room` `direct` or
     `group`. A missing room counts as `group`. The context never names members
     (`ty_participants` is refused, see decision 20);
   - in a group room, `X-Papaia-Room-Participants`: the signed participant list (decision 20).
   The context is required whenever the channel is on; there is no switch to skip it.
7. **Room ceiling.** Group rooms without a member list, or with more than 100 members, receive
   `public` answers only (Assist ADR 0007); group rooms with a signed list follow the smallest
   common denominator (owner decisions below); direct conversations at most
   `assistant_max_class`. The gateway compares the label of the actual
   answer (after field masking and row labels), not only the declared class, and refuses
   (`room_class`) without returning data.
8. **`/gw/v1/assistant/mcp`.** Streamable HTTP, stateless, JSON responses only (no event stream,
   no session id), protocol versions `2025-06-18` and `2025-03-26`, one page of tools:
   - `find_apps` in the suite's find contract `papaia.find/1` (same input bounds as the builder's
     tool; score: share of the purpose's words found in name, purpose, query titles and examples,
     with the simple stem rule of Flow ADR 0091), only apps the person may open that offer at least
     one query;
   - one typed read tool per offered query: name `<slug>-<query>` (a shortened slug plus a hash
     when longer than 48 characters), `inputSchema` from the inputs, `annotations.readOnlyHint`,
     `_meta` with `papaia/data_class`, `papaia/contract_digest` (over name, title, description,
     examples, source, parameters, inputs, columns and limit, not over the release, so a re-release
     with the same contract keeps Assist's pin) and `papaia/app`.
   Results carry rows, the columns, `truncated` and the label class (`papaia/data_class`).
9. **Same enforcement as the browser.** A tool call resolves the app's current release as the
   person (reach, test group, owners), checks the kill switches (tenant, app, release, owner and
   the scope `assistant:<query>`), requires the scope to be approved on a reviewed release, then
   runs the underlying `view:` or `store:` call through the RPC service's own decision path
   (downstream rights, author ceiling, data-class policy, clearance and masking, row reader
   clauses, volume guard, rate limits). Claim-bound parameters come from the person's claims; an
   input can never set them.
10. **Audit.** Every call is one decision-log record with channel `assistant` and method
    `assistant.query` (pseudonymous, no arguments, no results) and one access-log record; refusals
    of tokens and contexts are security events. Assist keeps counts only.
11. **Limits.** Per person `PAPAIA_STUDIO_ASSISTANT_RATE_PER_MINUTE` (default 30) on top of the
    per-app RPC buckets; request body at most 64 kB; answers at most `max_rows` rows.

### Phase 2 (decided): build from a channel

12. **`POST /gw/v1/assistant/drafts`** (same channel checks) takes a plain-language description
    (and an optional name). It refuses people without the qualification to build private apps
    (`qualification_required`, from the control plane's `qualifications/me`), applies a per-person
    limit (`PAPAIA_STUDIO_ASSISTANT_DRAFTS_PER_HOUR`, default 5) and the builder's own limit, and
    runs the existing describe-to-block-app step (`builder_screens`) as the person with the
    builder's class ceiling (ADR-0008). The result is compressed and sealed (AEAD, purpose `assistant-draft`,
    bound to tenant and subject, valid 24 hours) into the fragment of a console link
    `/my-apps/new#assistant-draft=<sealed>`. The fragment never reaches a server log.
13. **Created in the console, never published.** Opening the link signs the person in; the console
    sends the fragment to `POST /gw/v1/assistant/drafts:open` (session and CSRF), which opens the
    seal only for the same person, and creates the **private** draft through the same creation
    path as the start page (block runtime, derived manifest, private reach). Publishing stays a
    console action with review and step-up; the console shows the prepared draft and creates it
    only when the person presses "Entwurf anlegen". The vendored block runtime exists only in the console
    build; this is why the console, not the gateway, writes the files.
14. The answer to the assistant is `{status: "prepared", link, name, tier, approver, reasons,
    expires_at}`. A confirmation card before the call is Assist's part (its effect class
    `private_scope`); Studio still never creates anything the person did not open.

### Owner decisions (2026-11-20)

15. **Group rooms: smallest common denominator, up to 100 members.** A room sees an answer only
    as far as every member may see it. Assist names the members in the signed participant list
    (decision 20, which replaces the earlier `ty_participants` claim). The gateway looks the
    other participants up by subject once per app and call
    (`POST /internal/v1/assistant/members` with `subs`: groups, roles, department, whether the
    member may open the app; only active personal accounts). An app that one participant may not
    open is not offered in the room, and a call to one of its queries is refused (`forbidden`,
    security event outcome `room_rights`) before any data is read. For apps every participant may
    open, the gateway evaluates each of them on the same path as the
    caller: reach, the policy for the `assistant:` and the source scope, clearance and reader
    clauses of the actual label, and claim-bound parameters (a member must have the same value
    as the caller); a person-bound view source counts as not shareable. A listed subject the
    directory does not know counts as without the right. Outcomes:
    - a participant may not open the app: refused, the app is not listed;
    - every member may see it: the full answer;
    - otherwise **abstracted**: only what `spec.assistant.queries[].group_summary` declares (the
      row count and distinct values of up to three columns at most `internal`; the lint blocks
      higher columns, the gateway re-checks the class per call and drops a column above it, and
      shows columns only when every member is known), always with a link to the app;
    - no list (Assist sends none above 100 members): public content only, as before.
    Privacy: a group answer always has the same keys (`room`, `abstracted`, `columns`, `rows`,
    `count`, `truncated`, `link`, `data_class`) and never names a member or says who lacks the
    right; every member is evaluated (no early exit). The decision log and the security event
    record only the member count and the outcome (`full`, `abstracted` or the refusal). Group
    answers have their own limit per person
    (`PAPAIA_STUDIO_ASSISTANT_GROUP_RATE_PER_MINUTE`, default 10); one call looks up at most 100
    people. Without the directory the tool list and the call are refused (JSON-RPC `-32603`), never
    guessed.
    Upstream: ASSIST-P02 (`docs/upstream/assist-p02-group-room-common-denominator.md`).
16. **WhatsApp:** out for now, possibly later as an add-on channel with its own review of the
    channel's guarantees.
17. **Draft links** valid 24 hours and leading to `/my-apps/new` are accepted as they are
    (Phase 2).
18. **Direct conversations** keep the tenant setting as ceiling (preset `assistant_max_class`);
    there is no per-assistant or per-app ceiling.
19. **Realm client.** The audience `papaia-studio-assist` and the token exchange permission for
    `assist-gate` belong into the core realm template (CORE-P03,
    `docs/upstream/core-p03-realm-assist-client.md`).

### Amendment (2026-11-23): signed participant list (S-20, ISB WS-14)

20. **`X-Papaia-Room-Participants`.** The members of a group room travel in their own compact JWS,
    signed by Assist's gate with the key of the context (same JWKS, ES256 on P-256, header exactly
    `alg`, `kid`, `typ: papaia-room-participants+jwt`). The claim set is closed: `iss` (the context
    issuer), `aud` (the Studio audience), `qid` (the question the list belongs to), `room_id`,
    `participants` (the `sub` of every member, caller included, distinct, at most 100), `iat`,
    `exp` (at most 60 s later) and `jti`. A list is accepted once: its `jti` is kept for 120 s
    (shared store), so every call of a question carries a fresh list. Refusals: `participants_invalid`,
    `participants_signature`, `participants_issuer`, `participants_audience`,
    `participants_expired`, `participants_lifetime`, `participants_caller` (403, the caller is not
    listed), `participants_replay`; all are security events (`assistant_auth_refused`). A list in a
    direct conversation is refused; a context that still carries `ty_participants` is refused
    (`context_invalid`). The once-only ids of context and list are recorded only after every other
    check passed. The security event of a group answer carries `qid` as `question` (Assist's id,
    not personal), never `room_id` or a member.
21. **Writes through the channel** stay undecided (Phase 3). A `tools/call` to an action of an app
    the room may use that is not one of its declared read queries is refused with
    `STUDIO-ASSIST-001` ("Diese Aktion ist nur in der App möglich." / "Öffnen Sie die App
    ‚<Titel>‘.", English for other locales), `target: studio:app_run` and the app link; security
    event `assistant_write_refused` without the action name.

### Phase 3 (proposed): write path

Declared actions (`insert`, `update_own`, `egress`, `flow`) with `GET /gw/v1/assistant/actions`
in the shape of Flow's exposed workflows and `:run` with the contract digest and an idempotency
key; every write behind Assist's confirmation card; trigger `assistant_write` (at least H for
personal targets or reach beyond a team). Needs ASSIST-P01 (persisted bindings) first.

### Phase 4 (proposed): notifications and approvals

Apps never address rooms: an egress `workflow` target starts a Flow workflow whose step
`assist/notify@1` posts through a team assistant under a send release in Assist; group rooms
public-only; task items as cards without decide buttons.

### Phase 5 (proposed): four eyes and app to assistant

Flow provider steps `studio/bind@1` and `studio/execute@1` for four-eyes actions; bridge methods
`assistant.ask` and `assistant.delegate` with a shell confirmation; derivation of queries and
actions from blocks beyond the obvious ones.

### Consequences

- Good, because people get answers from reviewed apps in their channels without new credentials,
  and Studio's whole enforcement path applies to each answer.
- Good, because exposure is visible: scope, trigger, capability diff, review text, kill switch.
- Good, because a group room never receives more than its least entitled member may see,
  checked on the real answer; rooms Studio cannot evaluate get public data only.
- Bad, because a group answer costs one directory lookup and is evaluated per member; the
  separate rate limit and the cap of 100 members bound this work.
- Bad, because an exposed app needs a review even inside a team, and changes to a query need a new
  review.
- Bad, because the identity provider must issue the `papaia-studio-assist` audience to
  `assist-gate` with exactly one audience per exchange (realm template, CORE-P03), and
  Assist must sign the context with the claims above.
- Bad, because drafts from a channel are created only when the person opens the link (one more
  click than a direct creation).

### Confirmation

Core tests cover the manifest rules, scopes, the trigger, the diff, the lint and the preset floor.
Gateway tests cover the token and context checks (wrong audience, several audiences, wrong
party, service token, expired, missing or forged context, replay, room), the MCP protocol, the
tool list and every refusal: unapproved and unreviewed queries, apps the person cannot see, killed
apps and scopes, answers above the room or the person's clearance, rate limits; group rooms
(`test_assistant_group_rooms.py`: full answer, refusal and intersected app list when a
participant may not open the app, abstracted when a participant may open it but not see every
row, the same answer whoever lacks it, unlisted rooms public only, every refusal of the signed
list including replay, audit without names; `test_assistant_mcp.py`: the four foreign calls of
STU-23-A4, the write refusal); and the draft
endpoints (qualification, limits, seal bound to the person, never a publish request). Console
tests cover the settings section, the review text and opening a prepared draft.
