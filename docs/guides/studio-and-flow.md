# Studio and Flow

*German version: [de/studio-und-flow.md](de/studio-und-flow.md).*

papaia Studio and papaia Flow split the work: **Studio owns screens and data, Flow owns processes.** An app
collects and shows entries; a workflow decides, waits, asks people and calls other systems. Neither copies the
other's records.

## Who does what

| | papaia Studio | papaia Flow |
|---|---|---|
| Keeps | apps, their pages, app tables, photos | workflows, runs, decisions, notes |
| Decides | who may open an app and read or change entries (grants, row scope, data class) | who may start a workflow, who decides a step, who may see a run |
| Shows | forms, lists, the state of a person's own runs | tasks, runs, the history of a run |
| Is set up by | builders (apps), administrators (start targets, four eyes) | the administration of Flow (workflows, folders, service accounts) |

## How data crosses

- **As the person.** An app starts a workflow with the token of the person who clicked, exchanged for Flow's
  audience ([ADR-0071](../adr/0071-apps-start-flow-workflows-as-the-person.md)). Flow records who started the run
  and applies its own rules. A confirmation that goes on runs as the person who confirmed
  ([ADR-0113](../adr/0113-dispatching-orders-with-flow.md)).
- **Only what was approved.** An app names a *start target*; the target fixes the workflow and the highest data
  class. Every target is approved by two administrators. An app never chooses an address or a workflow.
- **Labels.** Data leaves an app only when its label fits the target's `max_class`
  ([ADR-0020](../adr/0020-information-flow-labels.md)). Every start carries `X-Papaia-Origin-Label: Studio / <app>`.
- **Once.** Every start carries an `Idempotency-Key`. An entry handed over is started at most once, whatever
  fails and whoever tries again ([ADR-0104](../adr/0104-entries-handed-over-to-a-process.md)).
- **Photos stay in Studio.** Flow gets the address of the entry (`/a/<app>/<page>/<entry>`), which carries no right.
  Whoever opens it signs in and sees what the app's rights allow.
- **The other way, as the person the run acts for.** A workflow assigns an entry through the operation
  `assign_entry` of the integration `studio.api` (`POST /api/v1/apps/{app}/tables/{table}/entries/{entry}/assignment`).
  Studio takes only the exchanged token of a run (`azp` `flow-engine`) and checks the same grant, row scope and class
  rules as in the console. Flow calls it as REST with the person's token, the run's data class and a key per step
  (Flow ADR 0227); `entryLink(link)` takes an entry's address apart.
- **Steps in apps.** A Flow step names an app in `app_ref`; the app shows the step and sends the decision once
  ([ADR-0077](../adr/0077-apps-serve-flow-steps-and-read-their-own-runs.md)).

```mermaid
flowchart LR
  subgraph Studio
    A[App: form, list, page]
    T[(App table)]
  end
  subgraph Flow
    W[Workflow]
    R[(Run)]
  end
  A -- "start / hand over (as the person, label, Idempotency-Key)" --> W
  W --> R
  R -- "state, decision, notes (own runs only)" --> A
  W -- "assign_entry (as the person of the run)" --> T
  W -- "step with app_ref" --> A
  A --- T
```

## The links in both directions

**In Studio.** The section **Workflows** in an app's settings and on the review page lists every link of the app with
Flow, derived from the release, never kept by hand:

| Kind | Direction | Runs as |
|---|---|---|
| Request with approval (building block "Start workflow") | App starts workflow | the person who sends |
| Entries go on to a workflow (form or document) | App starts workflow | the person who saved the entry |
| Confirmation goes on to a workflow (assigned entries) | App starts workflow | the person who confirmed |
| Reads own requests back (building block "My requests") | App starts workflow | the person, own runs only |
| Workflow assigns entries (`assign_entry`) | Workflow uses app | the person the run acts for (who started it or its owner) |
| App shows a step of a workflow (`task.complete`) | Workflow uses app | the person the step is assigned to |

Each line names the workflow of the start target in force, the fields that go over (field of the workflow and the
column it gets, or what the person types), the data class and a link into Flow's console for the workflow
(`<flow>/workflows/<name>/versions`). For "Workflow uses app" the workflow is set in Flow; Studio cannot know which one.

The page **Workflows** (`/processes`) lists the same for every app: administrators, reviewers and compliance readers
see all apps, builders their own. Filter by direction or workflow to see what a change to a workflow affects. Runs and
people never appear there: only the person reads their own runs (ADR-0092).

**Your workflow is missing?** "Request a workflow" offers the workflows of Flow you may start that are not enabled for
apps yet; requesting one gives the platform administration a task (ADR-0092). A workflow that does not exist yet is set
up by the administration of Flow: describe inputs, outputs and purpose, copy the text and pass it on.

**State of a run.** Wherever an entry or a request went to Flow, the app shows the same states: in progress, waiting for
a decision, approved, rejected, completed, ended without a result, and "handed over" for entries of others. The person
who started a run opens it in Flow at `<flow>/runs/<id>`; Flow shows it only to people who may see it.

**In Flow.** A workflow names Studio through its start target (the app starts it), through `app_ref` of a step and
through the operation `assign_entry` of `studio.api`.
