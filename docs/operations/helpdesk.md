# Helpdesk (L1) guide

*(Resolves RF-10.)* "Report problem" goes to the app owner and deputy (OPS-09). When both are
unavailable, or when the user calls the helpdesk directly, L1 staff need to tell whether the
problem is the app, the platform, the user's permissions or a deliberate stop — without seeing
business data. The `helpdesk` role (OPS-11, 0.2) provides a diagnostics view for that.

## What the diagnostics view shows

| Field | Example | Why it is safe |
|---|---|---|
| App status | `released`, `frozen`, `archived`, `killed` | Governance metadata |
| Kill-switch state and level | `killed (connector)`, reason category | Reason text is visible only to admins; L1 sees the category |
| Active release, date | `v14, 2026-11-02` | Metadata |
| Owner and deputy availability | "Owner: absent until 2026-11-20; deputy: available" | Availability only, no reason |
| Error codes in the last hour (aggregated) | `rate_limited: 12`, `schema_drift: 0` | Aggregated, no user ids |
| User's own denial codes (with the user on the phone) | `user_forbidden` for scope X | Shown only when the user opens a support code from their notice |
| Quotas | Store 82 %, LLM budget 100 % | Aggregated |
| Platform health | Maintenance mode, connector outages | Operational |

It never shows store content, call arguments, other users' activity or pseudonyms.

## Support code

Every error notice in the shell shows a short support code. It encodes app, release, reason code
and a timestamp — not the user identity. The user reads it to the helpdesk; the diagnostics view
resolves it.

## Triage

| Code / state | Meaning | L1 action |
|---|---|---|
| `killed` | Deliberately stopped | Explain that the app is paused for safety; no workaround; refer to the notice text. Critical app: give emergency contact |
| `frozen` | Read-only (owner left, recertification missed, qualification expired) | Reading works; changes are paused. Inform owner's team |
| `user_forbidden` | User lacks the underlying right in the source system | Normal access request process for that system |
| `unapproved` / `undeclared` | App tries something it is not approved for | App bug: ticket to owner |
| `author_ceiling` | Unreviewed app tries to use data the author cannot see | Owner should request review |
| `constraint` | Arguments outside allowed range | App bug or misuse: ticket to owner |
| `rate_limited` | Too many calls | Wait; repeated: ticket to owner (possible loop) |
| `schema_drift` | Connector changed; app waits for re-pinning | Ticket to platform admin |
| Quota 100 % | Storage or LLM budget exhausted | Ticket to owner / cost centre |
| Maintenance mode | Platform update | Inform about the maintenance window |

## Escalation

1. App problem → owner, then deputy, then team lead (from the owner model).
2. Platform problem → platform team on-call.
3. Suspected security incident (phishing app, unexpected data shown, data requested that should not
   be) → ISO immediately; do not try to reproduce with real data
   ([incident-response.md](incident-response.md)).
