---
status: accepted
date: 2026-12-24
decision-makers: papaia Studio maintainers
consulted: ADR-0042 (offline entry), ADR-0063 (favourites and recent apps), ADR-0087 (erasure journal), ADR-0092 (started and requested processes)
informed: gateway, control plane and console maintainers, operators, privacy coordinators
---

# Refuse writes during a platform update, erase a person's lists, keep the reason of a decision

## Context and problem statement

Three things worked in tests and fell short in daily operation.

1. The papaia core sets a write lock (`write-lock.json`) before it saves the data of a staged update.
   What is written after that is lost if the update is rolled back. papaia Studio mounted the folder and
   read only the emergency halt from it.
2. An erasure by the privacy coordinators removed rows of app stores. The lists the platform keeps
   itself stayed: started processes, requests to enable a process, favourites and recent apps.
3. The reason for rejecting a request went into the audit trail. The person who asked never saw it.

## Decision drivers

- Nothing a person saves may disappear with a rollback; a new route must not be forgotten.
- Reading, signing in and asking a model change nothing and go on. An emergency stop always works.
- An erasure covers all the platform keeps for a person and nobody else's data, also after a restore.
- A text written for one person is shown to that person only and can be deleted.

## Considered options

1. Answer every request with 503 while the lock is on.
2. Check the lock at each writing route.
3. Refuse all writing requests in one place, with a closed list of exceptions.

For the lists:

4. Delete by subject when the erasure is approved.
5. Record the row ids at the search, and delete and journal exactly those.

## Decision outcome

Options 3 and 5.

**Update.** The gateway reads the lock only through the contract package
(`papaia_kit.halt.write_lock_active`): no file is no lock; a damaged file, a link or a missing folder
counts as locked. There is no parser and no setting of our own; without `PAPAIA_STUDIO_HALT_DIR` nothing
changes. The file is read for every writing request and never cached, so work goes on with the first
request after the lock is gone.

A middleware refuses every request that is not `GET`, `HEAD` or `OPTIONS` with `503`, `Retry-After: 60` and
`STUDIO-HALT-003`. The exceptions are a closed list: signing in and out, device sign-in, opening an app,
app calls, security events, speech, the builder's answers, the simulator, the frame's own forms, the
assistant's questions, and setting an emergency stop. Lifting one waits. App calls are decided one by
one: everything that changes, sends or starts something is refused as `unavailable`, model calls are
not. Mails wait in the control plane. The halt stops more than an update and wins where both are set.

The console shows a quiet line, not the red notice of the halt. An entry into a table with offline entry
that was refused for this reason stays on the device under the id of the first attempt, and is stored
once afterwards.

**Lists.** A search resolves the identifiers to subjects by exact match on subject, person id, user name
and external id. A display name resolves to nobody, because two people may share it. The
platform knows user name and external id only from a directory (SCIM); a sign-in gives subject and person id. The
request therefore keeps how many accounts were recognised, and with none the console says that the lists are not
covered instead of "nothing found". The user name is not recorded at sign-in: it would be one more
personal attribute, kept for this search only. The request keeps the
row ids; coordinators see a number per list before they approve. Each row gets a line
`list:<tenant>:<table>:<uuid>` in the erasure journal before it is deleted. The three tables are a closed set;
lines written earlier stay valid. Restore and "re-apply the journal" delete by id, so an entry the person
made later stays. The copy under Art. 15 contains the lists.

**Reason.** `subject_requests.answer` holds the reason. Only "My data" and the export of the personal area
show it, and the coordinator reads this before writing. The trail records that a reason was given, no
longer the text: the trail cannot be erased and others read it.

### Consequences

- Good, because a new writing route is refused during an update until somebody decides otherwise; a test
  walks all routes and compares with a second copy of the list.
- Good, because an erasure is complete for what the platform keeps outside the apps.
- Bad, because pages that save in the background get a `503` for some minutes and have to say so.
- Bad, because auditors no longer read why a request was rejected. The case file of the coordinators
  holds it; trail entries written before keep their text.
- Neutral, because background jobs of the control plane go on. The core stops the stack right after it
  has set the lock.
- Neutral, because started processes themselves stay in papaia Flow, and a request opened before this
  version names no lists; it has to be opened again to cover them.

### Confirmation

`test_write_lock.py` (gateway) covers the lock file, each kind of request and the list of all writing
routes. `test_subject_lists.py` (control plane) covers search, copy, erasure, restore, the reason and
migration 0036. `platformHalt.test.tsx`, `offlineQueue.test.ts` and `corrections.test.tsx` cover the console.

## Amendment 2026-12-25: rows a person wrote

The gateway records with every row who created it. The search covers these rows as results of their own
(`written`): counted in "My data", shown to the coordinators, contained in the copy. An erasure does not
delete them. They are records of the app, such as an order or a report, often about others, and
one approval for a whole table would destroy them beyond recall. Both sides are told so before and after.
The copy also contains profile, evidence and responsibilities of the accounts found.
