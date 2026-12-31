---
status: accepted
date: 2026-12-31
decision-makers: papaia Studio maintainers
consulted: ADR-0061, risk assessment (works council route)
informed: app authors, works councils, data protection officers
---

# Staff data is classed "employee", which the builder proposes

## Context and problem statement

A usability review found that apps about the organisation's own staff (leave requests, cover plans,
working time, attendance) went to review as ordinary "personal" data. The works council, which has
a say in tools that can monitor staff, was then not among the reviewers. The review asked for a
separate data class for employee data, or, if that was too invasive, a marker that adds the works
council to the required reviewers.

## Decision drivers

* The works council must be asked whenever an app processes staff data, not only when the author
  remembers it.
* No new concept for authors to learn, and no second path beside the data classes.
* Existing releases, presets and policies keep working unchanged.

## Considered options

1. A new data class "employee data".
2. A marker "Beschäftigtendaten" on tables or apps, beside the class.
3. Use the class `employee` the core already has and let the builder propose it.

## Decision outcome

Chosen option: 3. The core already ranks `employee` between `personal` and `confidential`, and the
risk assessment already adds the works council to the required reviewers when a table of that class
is present and the organisation's preset brings the works council in (`_works_council_route`). What
was missing is that authors find it: the simple builder now proposes the class when a table's
columns name staff matters (employees, staff numbers, leave, sickness, working time, shifts,
attendance, cover), with one action to take it. Number columns ("Anzahl Mitarbeiter") do not count.
The proposal does not block submitting; the class can still be chosen by hand like any other.
Where an author may not raise the class of a shared app (below the level for personal data), the
proposal names the level instead of offering the action.

### Consequences

* Good: no schema, manifest or core change; the works council route that exists is used.
* Neutral: like any higher class, `employee` can keep a table from offline use or from assistant
  queries where the preset's limits are lower; the proposal says so.
* Neutral: the word list is a heuristic, like the one for personal columns (SK-4); it proposes, the
  author decides.
* Neutral: code apps and apps from the CLI or the builder MCP server get the column check for
  personal data (`store.personal_undeclared`), whose fix hint points staff data to the class
  `employee`; they get no separate proposal for the class.

## Rejected options

* Option 1 would duplicate the class that exists.
* Option 2 would add a second, parallel way to describe data that every policy, export and review
  screen would have to learn, and the marker could disagree with the class.
