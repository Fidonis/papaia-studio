# Training curriculum

> **Licence:** The learning content in `docs/training/` is © Fidonis GmbH and contributors and is
> licensed under the Creative Commons Attribution 4.0 International licence (CC-BY-4.0) in
> addition to the repository's MIT licence. You may copy, adapt and redistribute it, also
> in commercial learning systems, provided you give appropriate credit and indicate changes.

This curriculum defines the micro-modules behind the qualification levels
([qualification-model.md](../governance/qualification-model.md), QUA-08). It states learning goals,
duration, content outline and the knowledge check for each module. Organisations adapt examples to
their context and deliver the modules in their LMS or through the built-in module player (quiz
evidence up to Q2).

## Design principles

- **Short**: 10–30 minutes per module; Q2 is achievable in 30 minutes.
- **Practical**: each module ends with a task in the sandbox against the demo connector
  (synthetic customers, invoices, employees).
- **Enablement**: no scores stored; a check can be repeated without record (QUA-04).
- **Accessible**: WCAG 2.1 AA, captions and transcripts for media, plain language; German and
  English (UX-06).
- **Co-determined**: content and delivery agreed with the works council where applicable
  (§ 98 BetrVG); taken during working time.
- **Evidence**: completion produces level, date, module version — evidence for the literacy
  obligation of Art. 4 Regulation (EU) 2024/1689.

## Overview

| Module | Level | Duration | Required for |
|---|---|---|---|
| A0 Using apps safely (optional awareness) | Q0 | 10 min | — (recommended for all users of assistant apps) |
| B1 Your first private app | Q1 | 10 min | Optional; required in preset `strict` |
| T1 Sharing with your team | Q2 | 15 min | Q2 |
| T2 Data classes and what they allow | Q2 | 15 min | Q2 |
| T-P Practice task: first team app through review | Q2 | — | Q2 (or placement test) |
| D1 Personal data in apps | Q3 | 20 min | Q3 |
| D2 Prompt injection | Q3 | 20 min | Q3 |
| D3 Confused deputy and reach | Q3 | 15 min | Q3 |
| D4 Phishing apps and UI honesty | Q3 | 15 min | Q3 |
| D5 Target-value tests for calculations | Q3 | 15 min | Q3 |
| D6 Egress and LLM routing | Q3 | 15 min | Q3 with egress/LLM scopes |
| R1 Reviewing capability changes | Q4 | 30 min | Q4 |
| R2 Social engineering against reviewers | Q4 | 15 min | Q4 |
| X1 Special categories and professional secrecy | attribute | 20 min | `special` / `professional_secret` |

## Modules

### A0 Using apps safely (Q0, optional, 10 min)
- **Goals**: read the frame bar; recognise draft vs. reviewed apps; know that apps never ask for
  passwords; understand that language-model answers can be wrong; know what is logged.
- **Content**: frame bar walkthrough; three examples of suspicious apps; "report problem".
- **Check**: identify the suspicious app among three screenshots.

### B1 Your first private app (Q1, 10 min)
- **Goals**: build from a template; use sample data; understand that uploads stay private and
  expire; find the app in the inventory.
- **Task**: change the checklist template and run it.

### T1 Sharing with your team (Q2, 15 min)
- **Goals**: explain owner and deputy; choose reach; fill the data sheet (purpose, retention); set
  criticality; follow the review status.
- **Task**: request publishing of the practice app to a test group.

### T2 Data classes and what they allow (Q2, 15 min)
- **Goals**: name the classes; recognise `partner_contact` vs. `personal`; know why uploads cannot be
  shared and how a data owner provides a view; know export rules.
- **Check**: classify six example data sets.

### T-P Practice task (Q2)
Build and submit your first team app; passing review completes Q2. Alternative: placement test.

### D1 Personal data in apps (Q3, 20 min)
- **Goals**: purpose limitation, minimisation, retention; store columns flagged personal; subject
  rights; why fixtures must be synthetic; employee data only aggregated; blocked purposes.
- **Task**: redesign an app that stores more than needed.

### D2 Prompt injection (Q3, 20 min)
- **Goals**: explain direct and indirect prompt injection; recognise instructions hidden in
  documents; know why connector data is untrusted, why LLM output is rendered as text and why tools
  are off by default; know that the builder can never publish.
- **Task**: in the sandbox, observe an injected instruction in a demo document fail to exfiltrate
  (no network, no image URLs) and identify which control stopped it.

### D3 Confused deputy and reach (Q3, 15 min)
- **Goals**: explain why an app must not use the viewer's rights beyond its approval; the author
  ceiling; why reach beyond the author's rights needs the data owner.
- **Check**: scenario — a colleague's app opened by the head of HR.

### D4 Phishing apps and UI honesty (Q3, 15 min)
- **Goals**: recognise apps that imitate login pages or ask for bank details; why password fields
  are blocked; why the frame bar exists; how to report.
- **Task**: review two demo apps and find the dishonest one.

### D5 Target-value tests (Q3, 15 min)
- **Goals**: write expectation tables with normal, boundary and error cases; involve the business
  owner; read a failing test after a change.
- **Task**: add three cases to the calculator template that catch a rounding error.

### D6 Egress and LLM routing (Q3, 15 min)
- **Goals**: each egress channel is a scope; allowlists; why data class decides LLM location; budgets.
- **Check**: which backend may receive which data.

### R1 Reviewing capability changes (Q4, 30 min)
- **Goals**: read a capability diff; apply the reviewer checklist; use demo-data previews; separation
  of duties; write a helpful rejection.
- **Task**: review three sample releases (one acceptable, one over-broad, one bait-and-switch).

### R2 Social engineering against reviewers (Q4, 15 min)
- **Goals**: recognise urgency and authority pressure; know escalation paths; never preview with own
  rights.

### X1 Special categories and professional secrecy (attribute, 20 min)
- **Goals**: Art. 9 GDPR data; § 203 StGB obligations; local-only LLM routing; DPIA triggers.

## Maintenance

Modules carry a version. Policy changes, new data classes or incidents trigger delta modules
(5–10 minutes) for affected levels (QUA-05). Contributions are welcome under CC-BY-4.0.
