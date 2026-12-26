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

## Who may approve

Every approval names who may give it, for example "Pia Maier, Quality or Information security". One of them is
enough. Two approvals on the page are two decisions.

- What counts is whether you belong at the moment you decide. After a change of your groups, sign in again.
- An approval you hand to somebody else counts only while you belong yourself. If your groups change afterwards, sign in
  again and hand it over once more. You cannot hand it to anybody who
  worked on the version.
- **Approved by the author** means that the person who built the version also approved it. That is possible only while the
  platform's four-eyes setting is off.
- When nobody can decide any more, for example because a group was deleted, administrators change the rule and choose
  **Reassign** on the review page. They give a reason; approvals given so far no longer count.

- If another version went live while you were deciding, your approval does not replace it. The app's owners are told and
  can put the approved version live.
- After you reject a version, every new one is reviewed before use until one is approved.

## My tasks

"Meine Aufgaben" ("My tasks") lists everything that waits for your decision (your own
submissions only while the four-eyes setting is off): reviews you may decide or have claimed, overdue
reviews of someone you stand in for, emergency stops to confirm,
rule-set, configuration, branding and catalog proposals, function changes, data-subject requests and
requests to enable a process for apps.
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
| Earlier decisions | Role, outcome, the name of the person who decided and the reason they gave |
| Code changes | Everything that changed since the last version a review approved, named above the list; for an app that was never approved in a review, its whole content. Versions that went live without a review in between are included. Visible while the review is open and you can decide it |
| Preview | For post-release and sample reviews, "Open the app" runs the live version. Before approval there is no preview |

The role picker offers only roles you hold or were delegated for this review; the claim button
names the role. In the queue you can select several reviews and claim them at once; decisions stay
one by one.

## Checklist

1. **Purpose**: specific and legitimate? Not a blocked purpose (ranking, scoring, evaluating
   employees, emotion inference)?
2. **Minimality**: could a view or an aggregate replace row data? Is write access necessary?
3. **Reach**: does everyone in the audience need the app?
   **Rights to the entries**: the capability diff says per table who may read, add, change and delete,
   and whether that covers all entries or only the person's own. "Everyone who may open the app"
   follows the reach: does everyone need to see all entries? A warning that only the owners reach a
   table means that the others cannot use that part of the app.
   **Hand-overs and checks**: the diff also says which value goes into which field of a workflow, and
   which check of read documents is new, changed or dropped. Does the field of the workflow mean what
   the value says?
   **Values for a connection**: which values of a row, fixed values or typed values a function or a workflow
   gets. Does the function get the right one?
   **Other wording**: a table, a field, a value or a step that people already know gets another label. The
   confirmation of Studio speaks these words. Do they still say what is stored? Watch for two fields with
   the same label and for labels that have changed places.
4. **UI honesty**: does the app ask users for data it does not need (bank details, passwords,
   personal identifiers)? Does it look like another system?
5. **Model**: system prompt sensible? Untrusted data not treated as instructions? Notice visible?
6. **Retention and criticality** set and plausible?
7. **Your area**: data owners check use of their views; DPOs check legal basis and DPIA trigger;
   ISOs check egress targets.

If unsure, use **Request changes** (reviews before release only): the version goes back to the
author with your comment and is not released, without counting as a rejection. A new version is
reviewed again. Reject when the purpose or the data access is not acceptable as such.

## Dashboards, display apps and voice

| You see | Check |
|---|---|
| A filter | Nothing is protected by it: the browser has all entries. Rights belong into the view, the table or the integration |
| Sums over large sources | Figures over the app's own tables cover every entry the person may read. An answer of a view or an integration can be cut; the app says so. Is the figure still useful, or should the view add up? |
| A display app (section `display`) | It contains nothing that writes, sends, exports, records or asks a model. Does the class suit a screen that passers-by see? An app over its own tables still lists the ordinary table permission; that is a limit of the manifest |
| The permission `media:speech` | New or widened: this app wants to record speech and turn it into text. Is speaking necessary? Is the class high enough for what people will say (persons: at least `personal`)? |
| Voice commands | They can open, filter, reset, refresh, read aloud and fill in; none of them writes. Is anything read aloud that others in the room must not hear? |
| `media:speech` together with `llm`, mail or workflows | The app may pass the spoken text on. Follow where it goes |

Whether speech may be recorded at the workplace is decided by the organisation, not by this review
([works-council.md](../compliance/works-council.md#voice-input)).

## Data-subject requests

Privacy coordinators find requests under **Data protection**. Every request shows until when the
person must have an answer: one calendar month after it came in. After that it counts as overdue, also
in the task lists of the other modules.

- **Access and erasure** need an approval, by a second person while four eyes are on. Search with the id of the person from the identity
  provider (sub) where you can. When the request says **Person not recognised**, started workflows, favourites and
  recently used apps are not covered: open a new request with that id before anybody approves.
- **Correction**: the page names the person and shows their description. Have the entry corrected in
  the app, then choose **Close as done**, or **Reject with a reason**. The person reads the
  reason under **My data**; the audit log records only that one was given. A correction starts no search and never leads to an export or a
  deletion. You cannot close your own request.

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
