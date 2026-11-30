---
status: proposed
date: 2026-11-14
decision-makers: papaia Studio maintainers
consulted: specification §3, §5, §6, §7; ADR-0002, ADR-0003, ADR-0006, ADR-0008, ADR-0016; internal security review 2026-11
informed: maintainers of the console, SDK, control plane and CLI; operators of pilot deployments
---

# Information-flow labels in the gateway: frames, row labels and checked sinks

## Context and problem statement

Role-based checks decide whether a person may *call* a tool or a view. They do
not decide where the *result* may go afterwards. An app that is allowed to read
HR data for an HR member could write it into a store table that colleagues
also read, paste it into a prompt for a model approved only for internal
data, export it, or send it to a webhook. The release-0.1 gateway tracked a
"data context" per session and release, which an app could reset by asking
the person to sign in again, and it treated store tables as a whole.

The question: how does the platform make sure that data an app has seen can
only flow to places that are at least as protected as the data, and how can
administrators see and prove this?

## Decision drivers

- No leaks through apps, provable by tests and visible to administrators.
- Works with untrusted app code: the app cannot be asked to label honestly.
- No new burden on authors; administrators label sources once, in the catalog.
- Denials explain themselves (reason codes) and are never silent.
- Fits the existing core policy (classes, presets, approvals, kill switches).

## Considered options

1. Keep the per-session data context; check store reads by table class.
2. Taint tracking inside the app runtime (instrumented JavaScript).
3. Coarse labels at the gateway: per *frame* labels that only rise, labelled
   store rows and a label check at every sink.

## Decision outcome

Chosen option 3, because the gateway sees every byte that enters or leaves an
app and the sandbox (ADR-0003) gives an app no other channel: no cookies, no
storage, no network except the bridge.

### The model

- **Label** = data class plus *reader clauses*: a set of group sets in
  conjunctive normal form. A source with ``required_groups`` contributes one
  clause ("any of these groups"); joining labels takes the higher class and
  all clauses. A reader may see a labelled value when their *clearance* is at
  least its class and they hold one group of every clause. Malformed stored
  labels parse as the highest class.
- **Clearance** of a person is derived from the catalog: the highest class of
  every source they may use directly, but at least the baseline (default
  ``internal``, ``PAPAIA_STUDIO_IFC_BASELINE_CLEARANCE``). A policy bundle may
  instead list explicit ``clearances`` (groups to class). Deriving keeps IFC
  consistent with RBAC: someone who may call the HR tool sees HR data anyway.
- **Result labels.** ``data.call`` and ``data.view`` results carry the source's
  label. With per-field classes (``ToolConfig.field_classes``,
  ``ViewConfig.column_classes``) fields above the reader's clearance are
  removed server-side, and the label is the highest class *declared* for the
  fields the reader may see (the schema, not the values present: an empty
  answer to an HR question is HR information too). Undeclared fields and
  nested structures carry the source's class. ``store.query`` results carry
  the join of the returned rows' labels; ``user.me`` is ``internal``.
  *Amended by ADR-0030:* every filtered store answer (query, count of an
  update or delete, export size) also carries the *probe label*, the join of
  every row the reader can see, and a failing tool or view call taints the
  frame like a successful one.
- **Frames.** A frame is one mounted app instance. The shell creates one per
  iframe (``POST /gw/v1/frames``) and sends its token with every call; it is
  bound to the session and the release and starts at the lowest label. Without
  a token the call uses the *implicit frame* of the person and release, shared
  by every tab and every sign-in, so signing in again does not reset anything.
  Its label is kept while the person keeps using the release (sliding expiry,
  ``PAPAIA_STUDIO_IFC_IMPLICIT_FRAME_TTL``, default 30 days).
  ``PAPAIA_STUDIO_IFC_REQUIRE_FRAMES=true`` refuses frame-less calls once every
  shell sends frames (*since ADR-0030 the console does, and the default is
  ``true``*). Labels only rise; the raise is an atomic upsert.
- **Sinks** check the frame label:
  - *store*: rows are written with the frame label (``_label``, ``_readers``)
    and the owner pseudonym; updates raise a row's label and never lower it.
    Reads, updates, deletes and table exports only see rows the reader may
    see (SQL predicate on class list and reader clauses); hidden rows are
    counted (``ifc_rows_withheld``) but never revealed. Legacy tables get the
    columns on first use, their rows the table's observed class.
  - *LLM*: the frame label is the data class of the prompt. Routing picks a
    backend approved for it or the core denies (``ifc_llm_label``).
  - *export*: the export scope must be declared and approved, the preset's
    class rule applies to the file's label (table exports: the exported rows;
    app-supplied rows: the frame), and every file carries a watermark:
    pseudonym, time and decision id (XLSX "About" sheet and document
    properties, PDF metadata page and page footer, CSV file name).
  - *egress* (workflow webhooks): the scope, the preset's
    ``egress_max_class``, the allowlisted target, its own ``max_class`` and
    its ``audience_groups`` must all allow the label; restricted data only
    goes to targets whose whole audience satisfies every clause.
  - *share*: sharing an app is a control-plane action on releases, not on
    data; it cannot move data between frames, so no extra gateway check.
  - *tool arguments and view parameters* (added by ADR-0030): data sent to a
    connector or a REST data source must be allowed to flow to that
    destination's label (``ifc_tool_argument_label``); stores refuse to
    update or delete rows below the probe label (``ifc_store_write_down``).
- **Denials** keep the core's error code (``data_class``, ``user_forbidden``,
  ``not_found`` for frame problems, ``quota_exceeded`` and ``killed`` for
  volume) and add ``reason_codes`` and ``decision_id`` to the error envelope
  (additive, the SDK ignores unknown fields). Each produces a security event
  (``ifc_denied``, ``ifc_frame_replay``, ``ifc_frame_cross_app``, ...).
- **Volume budgets.** Rows served per person and per app and day are counted;
  a budget refuses further reads (``volume_budget``). A day far above the
  7-day baseline raises ``anomaly.volume``; with
  ``PAPAIA_STUDIO_VOLUME_AUTO_FREEZE`` the app is frozen until an administrator
  lifts it (``POST /gw/v1/admin/freezes/{app}:lift``, step-up required).
- **Decision log.** Every call writes one pseudonymous record (who as keyed
  pseudonym, app, release, method, scope, decision, all reason codes, label,
  counts) to ``gateway.decision_log``. Administrators query it at
  ``GET /gw/v1/admin/decisions`` (searching for a person pseudonymises the
  given subject with the same key) and ask "what if" at
  ``POST /gw/v1/admin/simulate``.
- Security events are forwarded to the control plane
  (``POST /internal/v1/tenants/{t}/security-events``) in its schema.

### Consequences

- Good, because a leak needs a gateway bug, not a careless app: all attack
  tests in ``services/gateway/tests/test_ifc_attacks.py`` and the store tests
  in ``test_postgres.py`` play the attempts.
- Good, because administrators see every refusal with its reason and can
  search, simulate and lift freezes without seeing personal data.
- Bad, because labels are coarse: once an app instance has read HR data, all
  its later outputs are treated as HR data until the frame ends. Apps that mix
  sources should be split, or the shell must send one frame per iframe.
- Bad, because the implicit frame is shared per person and release: two tabs
  of the same app share one label until the shell sends frames.
- Neutral, because store rows written before this change get the table's
  observed class and no reader clauses.

### Confirmation

Attack tests (``test_ifc_attacks.py``, store tests in ``test_postgres.py``)
cover: HR rows in a shared store, personal data to an internal-only model,
confidential exports without the scope or against the class rule, employee
data to a webhook, laundering by re-login, by fresh frames and by reading
back stored rows, replay of another person's frame, use of another app's
frame, calls after a kill switch, unapproved releases and scope tampering.

## Pros and cons of the options

### Option 1: per-session context, table classes

- Good, because it exists.
- Bad, because a new sign-in launders the context, and a table is shared by
  everyone with access to the app, whatever each row came from.

### Option 2: taint tracking in the app runtime

- Good, because it is precise.
- Bad, because app code is untrusted and runs in the browser; instrumentation
  can be bypassed and would need a custom runtime.

## More information

Deferred, tracked for the next release: per-row reader clauses on *explicit*
sharing of single rows, an export of the decision log to the compliance
archive, flow observations to the control plane's flow register
(``/internal/v1/tenants/{t}/flow-observations``), mail and web-search egress
delivery (refused explicitly today), and a shell that sends a frame per
iframe (until then the implicit frame applies).
