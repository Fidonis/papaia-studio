---
status: proposed
date: 2026-12-25
decision-makers: papaia Studio maintainers
consulted: ADR-0057 (offline queue), ADR-0071, ADR-0077, ADR-0092, ADR-0095 (papaia Flow), ADR-0076, ADR-0093 (table rights), ADR-0079, ADR-0082 (confirmation, model output)
informed: papaia-flow maintainers, authors of apps with forms, administrators, data protection officers
---

# Entries handed over to a process or assigned to a person, and confirmed effects after a model answer

## Context and problem statement

Lorry drivers record orders on the road; each order goes on to papaia Flow for approval. A form could only
save an entry, and the block "Start workflow" could only start a run without keeping an entry. Building both
from two calls leaves gaps: saved but not started, started but the answer lost, a dead spot in between. A
photo belongs to the order, and Flow has no field for a file. The dispatcher sees all orders, a driver only
their own.

Orders travel the other way as well: the dispatcher records an order, or takes one a driver recorded, and gives
it to a driver, who sees it on the phone and confirms it, accepted and done, with the time and perhaps a photo.
"Own entries" means created by the person, so a driver could not see such an order at all, or would have to
see everybody's.

Besides, ADR-0082 left a gap: after an answer of a language model a mail, a webhook, a start in Flow, a
change of an app table and a step decision were refused, because the shell had no dialog for them. An app that
reads a delivery note with a model could not pass the result on.

## Decision drivers

- No order is lost and none starts two processes, whatever fails and whoever tries again.
- The person always reads which state an entry is in and what they can do.
- What runs in Flow is what was saved; a photo does not become readable to whoever has a link.
- Nothing follows from a model answer without a person who saw the real target and content.
- Without Flow, or before a process is enabled, the app is still of use.
- A driver reaches what is theirs to do and nothing else, on every way to a row, and cannot give themselves
  an order or change what it says.
- An assignment is a statement about a person. It names somebody of the directory and is treated as such.
- No second record about people, and no copy of Flow's state (ADR-0092).

## Considered options

1. The app frame calls `store.insert`, then `flow.start`, then `store.update` with the run number.
2. Flow reads the entries from Studio.
3. A table of hand-overs in the control plane.
4. The gateway stores the entry and hands it over in one call; the state stands in the row.

## Decision outcome

Option 4. In option 1 every gap between two calls is a lost or a second start, and the app needs the right to
change entries for the bookkeeping. Option 2 needs a connection from Flow to every app table. Option 3 is a
second record of who sent what, with its own retention, export and erasure.

### One entry, at most one process

- `store.insert` takes `process`: a declared start target, names of the process mapped to columns, optionally a
  field for the entry's address, and a key the form chose. The row is stored first; what follows never fails the
  call. The answer says `started`, `open` or `unclear`. `flow.submit` hands a stored row over later or again.
- The state stands in the row (system column `_flow`): target, time, run id, and the input while no answer
  came. The mark `sent` is committed before the request leaves the gateway, under a lock of the row.
- The key for Flow is derived from tenant, app, table, row and target. Every frame, session and device repeats
  the same key, and Flow answers a repeat with the first run.
- **An unanswered start is repeated only as it was**: same key, stored input, within 23 hours, because Flow keeps
  a key for 24. Later nobody can tell without Flow, and Studio says that instead of trying.
- **A refusal counts as "not started" only when it proves it.** For the first attempt every refusal does. For a
  repeat only the check of the input does, because Flow looks at rights and quotas before the key.
- Only the person who entered a row hands it over: the run belongs to them, and Flow keeps keys per person.
- The gateway reads the input from the row. An app names columns, never values.
- The form's key counts for the person who entered the row. The same key of somebody else stores their own row and
  finds nobody's.
- A repeated insert finds a row that may have changed since. It is not what the person has just typed, so the repeat
  hands over without asking only what has already left with the same content. Otherwise the entry stays open
  (`confirmation_required`) and the button for it asks, showing the row as it is now. An app without a model
  asks as well when the stored values differ from the typed ones in a field of the process: the row remembers that
  (`ask` in `_flow`) until the start, because the call of the button cannot know it. If they are equal, nobody is asked.
- An entry that was deleted stays deleted: a repeat of its key says `duplicate`, also under a receipt from before keys
  counted per person, which is recognised by its content when no row names its author any more.

### What the form does

The form keeps the key until it knows the outcome. Without an answer it locks the fields and sends the same entry
again, or starts over. When the process refuses the content, the fields stay and the next "send" corrects the
stored entry. In every other case the form is free for the next entry, and a button hands this one over.

`requests` gets an optional `table`: it lists the entries the person may read with their state, also those not
handed over yet. The state of an own run is read from Flow now. For entries of others the list says "handed
over" and no more: Flow decides who may see a run.

### Offline

`offline: true` of a form puts its table into `spec.offline`. The process waits in the encrypted queue with the row
and carries the form's key, so the replay stores and starts once. An attempt without an answer for 20
seconds counts as a lost connection. In an app with a language model the replay stores the row and leaves the
start to the person, because the fresh frame of a replay cannot know what the first one held.

### Photos

Flow takes text, numbers, dates and yes/no. The process gets the address of the entry instead
(`/a/<app>/<page>/<entry>`). It carries no right. A photo is now readable for the person who took it and for
whoever may read a row that holds it, by the grants and the row scope of the table. Until now every user of the
app could read a photo whose id they knew. The id of a photo one may not read is refused in a row as well,
otherwise writing it into an own row would open it.

### A row its writer could not read

A row takes the label of the frame that writes it (ADR-0020), and a frame can rise above the person's clearance:
a model or a voice route, a photo, the class of a table read for a dictation. Such a row was saved, the app said
"saved", and every read then withheld it from the very person who wrote it, without a word, also in an installation
without clearance levels, where the catalog gives most people `internal`.

Two answers keep the class rules: refuse before storing, or store and say that the row is above the person's
clearance. Storing leaves an entry its author can never read, correct, hand over or delete, and with `rows: own`
nobody else can either. So `store.insert` and `store.update` refuse a write whose label the writer could not read
back (`ifc_store_above_clearance`), with the frame's label before anybody is asked and with the full label (photos,
the table's class of an assigned entry, an offline entry) before the write. Nothing is stored. The answer names no
class: the label is neither shown nor lowered. The app says "Ihre Freigabe reicht für diese Daten nicht. Der Eintrag
wurde nicht gespeichert …" and keeps the typed values. An administrator sets a clearance level (four eyes) for the
people who need it.

### Rights

For the hand-over `rows: own` for the drivers and a group with `rows: all` for the dispatcher (ADR-0076) say
everything that is needed. The assignment needs a little more.

### Entries assigned to a person

The smallest change that holds on every way to a row:

- A table may declare `assignment: {confirm: [columns]}`. The assignment itself is no column but a system column
  (`_assignee_sub`), so no insert, update or import of an app can name it.
- The row scope `involved` lies between `own` and `all`: rows the person created **and** rows assigned to them. It
  is a condition in every statement (query, figures, export, photo, hand-over states, labels, withheld rows) and
  a second row-level policy in the database, joined with the one for `own`.
- **The policies in the database protect reading only.** Which columns and which rows a person may write is decided in
  the gateway, by conditions in the same statement as the change. Policies for writing were considered and left out: a
  row policy knows no columns, so "only the confirmation columns" would need a trigger that compares old and new,
  and the gateway itself has to write `_flow`, `_trail` and labels into rows the person may not change. The
  policy would have to allow what it is there to prevent.
- The grant `assign: true` allows `store.assign` and nothing else does. It needs `read` and `rows: all`, because
  whoever distributes the work sees all of it. Without declared grants the owners have it.
- Below `rows: all`, a write depends on what it touches. Only confirmation columns: rows assigned to the
  person. Anything else, and deleting: rows the person created, and only while they are assigned to nobody. An
  order somebody drives does not change under them, not even by the driver who wrote it.
- Assigning is the release to the driver: before it no driver sees the order. An approval in papaia Flow stays a
  decision of its own, with Flow's evidence.
- When somebody else gets the row, its confirmation columns are emptied: the confirmation belongs to the person
  who gave it. It stays in the trail.

- The rule against writing down holds: a page that has read data above the class of the entry cannot assign it,
  because the choice of a person would tell them something. A new row starts at the class of its table, so that a
  photo of that class can confirm it.

**Trail.** Every row of such a table keeps who assigned, took back, changed and confirmed it, and when, by the
clock of the platform (`_trail`). Who assigned and took back stays for good; of changes and confirmations the last
200 stay, so nobody can push out who gave them the entry. That history must not grow without end either: after 500 steps
of assigning and taking back, the gateway refuses to assign the row again and says so. Nothing is dropped, the
person who has the row still confirms it, and it can be taken back once more. The decision log has them all. The time a person's
device writes into a confirmation column is what they say; the trail is what the platform saw.

**People.** `store.assignees` lists the active personal accounts that may open the app **and** whose grants let
them see and confirm the row. An app gets a reference that is only valid in this app, and the display name, never
the subject. Two people who can take a row and share a name get the first six characters of this reference behind it, in
the list and in the dialog. It does not say who is who. Department, account or groups would, but they are not in the
answer of `store.assignees` and would be a new disclosure about people to every app with the right. Names go only to whoever may assign. The control plane checks that right as well, against the release in
force. Owners also try out versions that are not in force; for them it relies on the gateway. Everybody else sees the steps with "you" or "somebody else".

**Class, copy, erasure.** A table with `assignment` holds personal data: the check asks for a retention period.
A search for a person finds rows assigned to them now or earlier and rows they worked on, together with those
they wrote. The copy says what they did and when and names nobody else. It holds the content of a row for whoever
created it, is named in it or has it assigned now. Somebody who had it earlier gets the row id and their own steps: what
was entered since is about others. An erasure leaves these rows, as it leaves
rows a person wrote, because they are the app's records, and tells both sides so; the retention period
ends them. **The row keeps its class.** Raising it to `personal` would close the orders to every driver without
that clearance and forbid the offline form, although the content is unchanged. The names in the answer count as
`internal`: they are shown to a person with a reviewed right to them, who can see them in the directory of the
company as well.

**The task.** An entry assigned to a person and not confirmed yet is an item in "My tasks" (ADR-0066), so the console,
the personal area and Work show it as well. The control plane computes it per request from the rows, which it may
read already for search and erasure; it reads the row id and the time of the assignment and nothing else. The item
names the app, opens the person's list in it (`assignment.screen`, derived from the screens), and is gone with the first
confirmation, when the entry is taken back, or when the person can no longer open the app. There is no second record.

A notice by mail or chat (ADR-0080) is left out. That queue belongs to the control plane and its decisions on
releases and shares; an assignment happens in the gateway, many times a day. It would need a kind of its own in the
table (a migration), an event in the governance trail per assignment, and rules for bundling, so that a dispatcher who
plans thirty orders does not send thirty mails. That is worth a decision of its own once somebody asks for it.

**Pages for some people.** `onlyFor` of a screen leaves it out for people without a right, so that drivers do not see
"Assign orders". It uses the rights `app.info` names. It is a convenience and no protection: the gateway decides on every call.

**What it does not do.** There is one person per row, and a confirmation needs a connection.

### Confirmed effects

After a model answer `store.update`, `store.delete`, `egress.send` on every channel, `flow.submit`, `store.insert` with
a process and `task.complete` go through the dialog of ADR-0079. The gateway builds it from the call: target (for
a mail its recipients), action, object, and up to 20 entries of the content. A shortened value ends with "…" and says how many
characters are missing; entries, conditions and recipients left out are counted. Gateway and bridge count code points:
with two measures a text full of emoji was cut by one and refused by the other, and nobody could confirm it. For a hand-over the dialog shows the fields of the process
with their values and the link, not the columns of the row, so a misleading mapping is visible.
The dialog speaks the words of the app: labels of tables, columns and values from the screens of the release in force,
dates and yes or no in the language of the person. The name of the table, the column or the field of the process stands
below in small type, because a label alone could hide where a value lands: two columns may share one, and a label may
say anything. The conditions of a filter use only the names of columns, so no label reads like a condition ("id=42,
customer"), and a text with a comma, an equals sign or a quotation mark stands in quotation marks. A stored entry is named by its first two filled text columns, which the
gateway reads as this person, without columns above their clearance, and never takes from the call; the id stands below.
Without the right to read the entry only the id appears. The token covers the title, so another content behind the same id
needs another "yes". Titles and labels are data: one line of at most 120 characters, without control, direction or invisible characters; a title
of nothing else counts as none. In a value such a character is replaced by a visible mark, except where emoji and
joining scripts need it. The token fits
this session, frame, release and exact call, for 60 seconds, once. The gateway keeps the list of methods that
may ask (`EFFECT_METHODS`), and a test compares it with the list of the bridge.
Channels without a shell have no dialog and stay refused. An insert with a process asks before anything is
stored. `flow.submit` in an app with a language model always asks, because a stored row may hold an answer from
another frame.

### What a reviewer sees

A change of `assignment` is reported as a right (`<table>:assignee`) with the columns the person may fill in, at the tier
of the table, also when it is taken away. The hand-over stands only in the screens file, so the capability diff reads it from there:
`handover` for every field of a process and the column it gets. The checks, the limits and what a model reads from
documents (ADR-0103) are compared the same way (`screen_rule`, `document_reading`). The screens of the release in
force come from its stored bundle; if that is gone, everything counts as new. Looks do not ask for a review: titles, the
symbol on the home screen, and `onlyFor`, which protects nothing.

**What goes to a connection** is compared as well (`connection_call`), per function or process and at its tier: the
values a row action sends, from which source, its undo function and its access; the fixed arguments and the typed
question or search of a tool source; the inputs a start button asks for, with their labels, because only the label
tells a person what they send there. Which block does it is looks, so a second chart on the same data changes nothing.
A function that is new for the app is reported as a permission already.

**Other words are no looks** (`label`). The confirmation of the shell speaks the labels of tables, columns, values and
steps, so swapped labels, two columns with one label, or a label that looks like a condition would make a person agree
to something else. A label of something that existed before is therefore a change, also one that is added or taken
away. The diff had two kinds of display facts so far: the name of an app or of a group, on which nothing rests, is not
compared; the title of a question for assistants, by which requests are matched, is. Labels belong to the second kind.
The tier is G, as for a right that gets smaller, because nobody gains access. Like every entry of the diff it asks for
the review the app has anyway and never for a stricter one; the reviewer sees the old and the new words side by side.
Letter case and spaces do not count, and the labels of new tables, columns and options are part of what is new.

`test_diff_covers_manifest.py` names every field of the
manifest and of these blocks and fails for a new one nobody has decided on. A hand-written app has no screens
file; its code is checked, not compared.

### Consequences

- Good, because a repeat is always safe, so the person may press the button as often as they like.
- Good, because retention, erasure and row rights cover the state of the hand-over without further rules.
- Good, because apps that use a model can pass a checked result on.
- Bad, because an entry whose start stays unanswered for a day has to be looked up in Flow by hand.
- Bad, because the dispatcher does not see in Studio whether an order was approved.
- Bad, because photos and confirmations still need a connection.
- Bad, because a widened scope has to be thought of in every new way to read rows. It sits in `RowAccess`, which
  each of them takes, and the policy in the database is the second line.
- Neutral, because an entry changed after its start stays as it was in Flow.
- Neutral, because the column is added when a release is first used, like the other system columns, `_assignee_sub`
  and `_trail` included; there is no numbered migration.

### Confirmation

`services/gateway/tests/test_flow_submissions.py` runs every failure against PostgreSQL and a stand-in that keeps
keys as Flow does: refused, unreachable, answer lost, key expired, five at the same time, replay from the device,
model answer in the same and in another frame, two drivers and a dispatcher, foreign photos.
`test_assignment.py` does the same for the assignment: every way to read, every write a driver must not do, people who
cannot take an entry, the trail, a change of the driver, the row policy without any condition.
`test_injection_defence.py` and `test_flow_steps.py` cover token, changed content, another session and a second use.
`test_postgres.py` refuses a row above its writer's clearance, with and without clearance levels.
`packages/blocks/test/process.test.ts` covers what the person reads; `packages/sdk/test/process.test.ts` the bridge;
`apps/console/test` the builder, the dialog and the queue. `tests/e2e/suite/driver-orders.spec.ts` runs the whole way
in a browser and also against a real papaia Flow.

## Pros and cons of the options

### Option 1

- Good, because it needs nothing new in the gateway.
- Bad, because an app closed between two calls leaves an entry nobody can judge.

### Option 2

- Good, because Flow would pull what it needs.
- Bad, because it turns the direction of every right around.

### Option 3

- Good, because the row stays as the author defined it.
- Bad, because an entry and its record can disagree, and personal data exists twice.
