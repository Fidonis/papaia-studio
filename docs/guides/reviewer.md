# Reviewer guide

For champions, supervisors, data owners, DPOs and ISOs who approve app releases. The rules behind
this guide are in [review-matrix.md](../governance/review-matrix.md).

## Your role

![Review queue](../screenshots/en/reviews-light-desktop.png)

You decide whether a **capability change** of an app is acceptable: new data access, new reach,
new egress, new prompts, new store fields. Everything else is automated. You are not expected to
read every line of code; the platform shows you what matters.

You may review only up to your own data class. Releases you authored, forked or requested you
review only while the platform's four-eyes setting is off; the audit log then marks the approval
as `selbstfreigabe` ([four-eyes.md](../governance/four-eyes.md)). The platform enforces this.

## My tasks

"Meine Aufgaben" ("My tasks") lists everything that waits for your decision (your own submissions
only while the four-eyes setting is off): reviews you may decide or have claimed, overdue reviews of someone you stand in for, emergency stops to confirm,
rule-set, configuration, branding and catalog proposals, function changes and data-subject requests.
The number next to the menu entry counts them. The list never decides: every entry opens the page
where you see the facts and give a reason. When the workflow module (Flow) is connected, its tasks
for you appear in a second list and open in Flow (ADR-0066).

## The review screen

| Section | What to look at |
|---|---|
| Summary | Who requested it, team, version, purpose, data class and who can use the app |
| Capability diff | Each added or widened permission. Is it necessary for the stated purpose? |
| Plain-language summary (0.2) | Business-level description of the change |
| Data sheet | Purpose, retention, reach, data classes |
| Check report | Traffic light; `block` findings already prevent approval; read `warn` findings |
| Expectation tests | For calculators: pass/fail and the table itself — are the cases realistic? |
| Accessibility | axe results |
| Earlier decisions | Role, outcome and the name of the person who decided |
| Code changes | The commit under review; visible while the review is open and you can decide it |
| Preview | For post-release and sample reviews, "Open the app" runs the live version. Before approval there is no preview |

The role picker offers only roles you hold or were delegated for this review; the claim button
names the role. In the queue you can select several reviews and claim them at once; decisions stay
one by one.

## Checklist

1. **Purpose**: specific and legitimate? Not a blocked purpose (ranking, scoring, evaluating
   employees, emotion inference)?
2. **Minimality**: could a view or an aggregate replace row data? Is write access necessary?
3. **Reach**: does everyone in the audience need the app?
4. **UI honesty**: does the app ask users for data it does not need (bank details, passwords,
   personal identifiers)? Does it look like another system?
5. **Model**: system prompt sensible? Untrusted data not treated as instructions? Notice visible?
6. **Retention and criticality** set and plausible?
7. **Your area**: data owners check use of their views; DPOs check legal basis and DPIA trigger;
   ISOs check egress targets.

If unsure, use **Request changes** (reviews before release only): the version goes back to the
author with your comment and is not released, without counting as a rejection. A new version is
reviewed again. Reject when the purpose or the data access is not acceptable as such.

## Pressure

If someone urges you to approve quickly ("management is waiting"), do not shortcut the checklist.
Overdue reviews escalate to the organisation automatically; that is the system's job, not yours.
Report unusual pressure to the ISO.

## Sampling

Releases without capability changes are promoted automatically; a share of them is sampled into
your queue after promotion. Check them like any other review; if you find a problem, reject — the
app is rolled back or frozen.

## Time budget

Reviews are working time. Organisations with a framework agreement grant reviewers a time budget
([works-council.md](../compliance/works-council.md#reviewer-time-budget)).
