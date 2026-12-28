# Design note: approved actions (writing to systems of record)

> Status: **design only**. Nothing in this note is implemented in release 0.2; there is no manifest
> field and no API for it (contract §6 C5, deferred register §9.3). It records the agreed shape so
> that later work starts from it. Roadmap: 2.x.

## Problem

Workshop participants asked for apps that change the systems of record: book a goods receipt in
the ERP, set an order status in the ERP, create a ticket. Today apps write only into their own store
tables and may call connector tools declared with `access: write`, which a connector exposes
however its server defines them. Free-form write tools are risky: arguments come from app code
(and possibly from an LLM), the effect is outside the platform, and a retry can book twice.

## Concept

An **approved action** is a write tool of a connector that an administrator has turned into a
narrowly defined operation:

| Property | Rule |
|---|---|
| Fixed argument schema | Every argument has a type, bounds and, where possible, an enumeration or a binding to a claim; no free JSON. Arguments outside the schema are refused by the gateway before any call. |
| Four eyes at configuration | Defining or changing an action is a protection-relevant catalog change: an administrator approves (a second one while four eyes are on), and the data owner of the target system is named. |
| Confirmation per call | The shell (not the app) shows a confirmation dialog with the action's name and the human-readable arguments; the person confirms. LLM-driven calls always need this confirmation. |
| Idempotency | The gateway generates an idempotency key per confirmed call and passes it downstream; the target system must honour it (or the connector must de-duplicate). A retry never books twice. |
| Trail | Every call writes a trail entry (`action.executed`): action, app release, pseudonymous person, argument hash, outcome. No argument values in the log. |
| Labels | The action's arguments are a sink: the frame label must not exceed the action's declared class (as for egress). |
| Kill switch | Actions have their own kill-switch level, so writes can be stopped while reads continue. |

## Open questions for the implementation

1. Which target systems support idempotency keys natively (OData services with `Repeatability-Request-ID`,
   ERP-specific APIs), and what the connector must do for the others.
2. Whether confirmation can be batched (for example "post these 12 receipts") without losing the
   per-item review.
3. How reversals are modelled: a second approved action, never an "undo" in the platform.
4. Review tier: probably H at least, K for actions on personal or financial data.

## Why not now

Release 0.2 concentrates on proving the read path with each person's rights (rights proof,
identity modes, revocation). Writing to systems of record multiplies the consequences of any
mistake in that path; it comes after the read path has run in pilots.
