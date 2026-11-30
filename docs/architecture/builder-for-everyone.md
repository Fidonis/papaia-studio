# Builder for everyone: concept

Status: proposal (input for ADRs). Owner: Fidonis GmbH.

## Goal

As many employees as possible build their own app whenever it makes sense,
the way they build tools in Excel today, but with an assistant, with live company
data, and with read **and** write access. Building must be fast and fun.
Free hand-written code always stays possible.

This concept consolidates four independent reviews of the current code
base from four perspectives:
- three typical Excel power users: an accounting clerk, a shift supervisor and a sales team lead;
- assistant engineering;
- security, data protection and the works council;
- low-code product design.

File references point at the state of `main` on 2026-11-17.

## Findings in one paragraph

The runtime (sandbox, gateway, information-flow control, author ceiling,
review tiers) is sound and does not need to change. Three other parts are
not ready for mass use:
- The **builder experience** is a developer IDE. Users land on a file tree,
  a code editor, YAML, commit notes, a separate preview tab and an "apply"
  step for every assistant proposal.
- The **assistant engine** is a first draft:
  - the model is never told the SDK or the platform rules;
  - whole-file rewrites are cut off at 4096 tokens and silently dropped;
  - there is no constrained output and no repair loop;
  - the model only gets thin data schemas;
  - the builder model sits outside the LLM catalog.
- The **write path and the governance at scale** have gaps:
  - writes have no confirmation and no rate limit of their own;
  - an unconstrained write is only an INFO finding;
  - an LLM-driven write is only caught if the app declares it;
  - anyone with the helpdesk role can query a person's activity without break-glass;
  - retention is optional;
  - `principal` columns do not count as personal data.

## Target experience

### Mental model

> Describe it. You get a live app on your data, and you can tune it.

An app has three parts, and every screen shows the same three:
- **Data:** company data sources plus "my tables".
- **Screens made of blocks.**
- **Rules:** who uses the app, who approves, what happens on submit.

There are three ways to work on the **same** app, and the user can switch
between them at any time:

| Level | Who | What changes |
|---|---|---|
| Blocks (drag and drop, inspector) | everyone | `app.screens.json` |
| Assistant (chat, click-to-edit in the preview) | everyone | `app.screens.json`, or code in an ejected app |
| Code (today's editor, upload, CLI, MCP) | developers, power users | any file |

How the levels connect:
- **Custom-code block:** one block holds hand-written JS/HTML with a typed
  `ctx` (its data bindings and the SDK). The rest of the app stays visual.
- **Eject:** turns the whole app into plain code. This is one-way, with a
  snapshot to roll back to.

### Flow

1. **Start (`/builder`).**
   - One prompt box ("What should your app do?") with suggestion chips.
   - Three doors: *Start from Excel*, *Remix a template or app*, *Empty with code*.
   - Below: a gallery of real apps with "Remix" buttons.
   - Name, slug and team are inferred and asked for only at share time.
     The CLI card moves to "For developers".
2. **Workspace with three panes.**
   - Chat on the left, an always-on live preview in the middle (desktop,
     tablet and phone toggles), an inspector on the right (Block | Data | Rules).
   - Assistant changes are applied to the draft at once, with undo. Drafts are not
     live; publishing stays the gate.
   - Autosave. A history of steps in plain language that can be restored.
   - Code sits behind a toggle.
3. **Trial run.**
   - Demo data by default.
   - "Test with real data" runs a private trial release under the author's
     own rights.
   - Writes go to shadow copies of the app tables, which can be reset with
     one click.
4. **Share.**
   - Pick named people or groups.
   - One traffic light replaces the checks and diff tabs: *ready* /
     *1 thing missing* / *needs approval by X, about N days, because Y*.
   - The data sheet is reduced to plain questions with defaults.
   - Qualification modules are offered inline at the moment they are needed.
5. **Live.**
   - Link, QR code for kiosk use, "add to catalog".
   - The owner is notified on approval, first use and problem reports.

The assistant states the governance consequence **before** it builds, for example:
"An LLM on customer data makes this tier H, about 5 days. Without the LLM
it stays tier T."

### Block kit v1

| Block | Main settings |
|---|---|
| KPI | source, aggregate, field, comparison period, format, thresholds |
| Chart | source, x, y, series, type; an accessible table alternative is generated |
| Table | source, columns, sort, filter, search, inline edit per column, row actions, export |
| Form | target (store table or write action), fields from the schema, validation, dropdown options (static or from a view), photo, kiosk "clear after submit" |
| Checklist | items, done-state table, progress, note or photo per item |
| Approval | source, status column, approver (group or claim), approve/reject with reason, notify |
| Detail card | one record, fields, edit |
| Document search | connector tool, filters, result fields |
| assistant | model alias, reviewed prompt, context sources, output as text or prefilled fields |
| Filter bar | fields; drives the other blocks on the screen |
| Text, image, button | content; actions navigate, insert, export, notify |
| Custom code | JS/HTML with declared inputs and outputs |

Layout and rendering:
- 12-column grid with snap widths. Blocks stack below 640 px.
- "Shop-floor mode" per screen: 56 px touch targets, kiosk, offline.
- Rendered by a **vetted, hash-pinned block runtime** (Preact + htm,
  already among the vetted libraries) inside the existing sandbox, talking
  only through the SDK. The bundle stays static.

### Data

- **Data sources.**
  - Cards for views and tools: plain description by the data owner, a
    five-row masked or demo sample, the data class in words, and who may see it.
  - Binding a source **derives** the manifest permission deterministically.
    `params.from_claim` is offered as "only my department".
  - Sources out of reach are shown greyed out with "Why not?" and a
    "Request from data owner" button that shows the request status.
- **My tables.** A spreadsheet-like editor over store tables: add columns,
  mark them as personal data, paste rows, see who changed what (history).
- **Excel import.** Sheet and header row, detected types, a personal-data
  suggestion. The result is a store table plus a generated table + form app.
  Formulas become computed columns, or they are listed as "rebuild manually"
  (MIG-03 stays: formulas are not translated).

## assistant engine

1. **System prompt.** The prompt pack (`core/prompt_pack/rules.*.md`) plus a
   compact SDK reference go into the server-side system prompt as a cached
   prefix. Today `SYSTEM_PROMPT` in `gateway/builder.py` has five generic rules.
2. **Edit format.**
   - Search/replace patches per file; a whole file only for new small files.
   - Check `finish_reason` and report truncation.
   - Raise `builder_llm_max_tokens` (`config.py:227`).
   - Mark files dropped from the context budget (`builder.py:289`).
3. **Constrained decoding.** For the declarative screens, constrain the
   output to the JSON Schema (LiteLLM `response_format: json_schema`). This
   is what makes 7–14B local models usable.
4. **Grounding.**
   - Rank catalog entries for the prompt and pass the top few with typed
     columns or input JSON Schema, required fields, enums, data class and
     params, plus five synthetic sample rows (≤ `internal`, ADR-0008).
   - Feed in the knowledge-map hints (`/builder/knowledge-hints`).
5. **Repair loop.** Auto-fixes, then the check pipeline, then a headless
   smoke run (renders, no console or CSP errors, SDK calls declared). At
   most two repair rounds.
6. **Models as LLM-catalog aliases.**
   - `builder.spec` (small, local) and `builder.code` (30B+ or EU frontier),
     with routing, budgets, usage records, streaming, and location/class
     enforcement (`config.py:224`).
   - Free code is offered by the assistant only when a capable model is configured.
7. **Evaluation.**
   - About 150 golden prompts (German and English) against a fixed demo catalog.
   - Metrics: no blocking findings, smoke pass, task assertions,
     over-permission rate, repair rounds, latency.
   - Recorded responses gate every PR; real models run nightly.
8. **Language models inside apps: declared prompt functions.**
   - Each has a name, a versioned prompt, input/output JSON Schema, a model
     and a token limit.
   - The gateway validates the output.
   - LLM output only *prefills*; a person submits.

## Write-back

The minimum before writes are opened to many builders:

1. Citizen apps write only through **admin-curated write actions** (the
   write counterpart of data views): narrow tools with fixed fields. Generic
   CRUD tools stay forbidden for them. Store tables of the app itself are
   the default target.
2. **Constraints are mandatory** on every write permission. This is BLOCK
   instead of INFO (`manifest_lint.py:104`). New operators `range` and
   `fields_allowlist` (ADR-0009).
3. A **shell-native confirmation with a diff preview** per write, rendered
   outside the app. Today deletes are refused outright (`rpc.py:1460`) and
   other writes are not confirmed.
4. **Write rate bucket:** for example 1/s and 200/day per user and app
   (today only 20/s for all calls).
5. **Idempotency keys and compensating operations** with an undo window,
   declared in the catalog.
6. Tools flagged `high_impact` (amounts, master data, status changes) need
   **four-eyes per call**.
7. Write + `llm with_data` is **tier K regardless of `tool_use`**
   (`risk.py:371`).
8. For apps with mutating scopes, every code change needs review
   (`any_change`, `diff.py`).

## Governance

**Red lines, unchanged:**
- sandbox and gateway floors;
- `employee` data only aggregated, with k ≥ 5;
- local-only LLMs for `special` data and professional secrecy (§203);
- K never post-reviewed;
- forbidden purposes;
- write requires Q3;
- approver ≠ author;
- builder context ≤ `internal`;
- publishing is a human click;
- kill switch.

**Fast lane (new, extends `risk.py:323-336`).** Apps built only from vetted
blocks are approved automatically, with post-registration, only when **all**
of these hold:
- only vetted blocks, and the bundle hash matches the block kit;
- no mutating scope, no egress, no `llm:*:data`;
- class ≤ `internal`;
- no personal or `principal` columns;
- reach ≤ team and ≤ 25 people;
- purpose category on the preset's `allowed` list;
- retention set.

Everything else falls back to the normal tiers. A private app that reads
personal data only through user-token views (no service views, no store,
no export) may become tier G with post-registration.

**Sharing with colleagues.**
- Uses the existing test-group mechanism: named people only, recorded in the
  trail, expires after 90 days.
- The link is a deep link, never a bearer token, and never widens reach.
- Shows a "private, not reviewed" banner.
- No writes in unreviewed shared apps.
- The author ceiling is refreshed from the current principal (today it is a
  release-time snapshot, `access.py:106`).

**Works council and data protection.**
- A **framework agreement** covers:
  - the purpose categories as the only per-app gate;
  - the fast lane as deemed consent by category;
  - the data the platform itself produces;
  - the ban on per-person evaluation of `_created_by`, `principal` and actor fields.
- Per-person activity queries (`/gw/v1/admin/decisions?user_sub=`, role
  `helpdesk`, `routes_admin.py:45-150`) move behind break-glass with a
  justification, four-eyes and a works-council notification.
- `principal` implies `personal`. Actor fields (assignee, author,
  `modified_by`) count as employee-related.
- `purpose_category` is confirmed by the reviewer.
- One platform DPIA plus modules per write action and per personal-data
  source. The DPIA publish gate from `gdpr.md` is implemented (it is
  documented but not enforced).
- **Retention is mandatory for every store**, with a default (today it is
  optional and enforcement skips tables without it, `store.py:1189`).
- The records of processing are generated per app, including private apps
  aggregated by purpose.

## Roadmap

| Phase | Content |
|---|---|
| 0: fixes (days) | assistant engine: system prompt with prompt pack and SDK reference, truncation handling, patches, context marker. Governance: break-glass for per-person queries, `principal` → personal, mandatory retention default, unconstrained write → BLOCK. |
| 1: builder MVP (~2 weeks) | Fidonis design, guided tour, manifest form editor (in progress). Prompt-first start page with remix gallery. Simple workspace (chat, live preview, auto-apply with undo, history, code toggle). Share sheet with traffic light. Data-sources drawer. |
| 2: blocks (4–6 weeks) | ADR and block runtime with `app.screens.json`, derived manifest, inspector, first blocks (KPI, chart, table with inline edit, form, checklist). The assistant generates screens with constrained decoding, builder models in the LLM catalog. Excel import, "my tables". Fast lane (ADR plus framework-agreement text). Eval suite. |
| 3: write and scale | Write actions, shell confirmation, write bucket, idempotency, high-impact four-eyes. Real-data trial run with shadow tables. Sharing with named colleagues. Remix from the catalog. Approval, document search, assistant and custom-code blocks, eject. Declared prompt functions. |
| 4 | Multi-screen navigation, computed columns, workflow triggers, usage insights for owners, inspiration pages per role. |

## Decisions needed

1. **Block runtime and `app.screens.json` as the main layer** for
   non-developers, with free code via the custom-code block and eject.
   Recommendation: yes (ADR).
2. **Fast lane** with automatic approval for block-only apps under the
   criteria above. Recommendation: yes, together with the framework-agreement
   text.
3. **Auto-apply assistant proposals to drafts** (undo instead of an apply click).
   Recommendation: yes; publishing stays the gate.
4. **Builder models:** local only, or EU-hosted frontier models allowed for
   the code tier (context ≤ `internal`).
5. **Start with phase 0 and phase 1 now.**
