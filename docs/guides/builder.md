# Building apps

*German version: [de/app-bau.md](de/app-bau.md).*

This guide is for people who build apps without being professional developers. Developers find
the CLI and SDK in [developer.md](developer.md).

## Your first visit

The **Overview** is Studio's start page. On your first visit it shows the welcome with **Start
the tour** and **Skip**; it appears only once, you can stop the tour at any time and start it again
from the command palette. Below, **Your first app** shows the way in three steps: choose a
template, add a column, share and submit. **New app** starts it.

If you may not build apps yet, the overview says so in one sentence and offers **Request build
right**; the request goes to the administration.

## Start in minutes

![New app from a template](../screenshots/en/new-app-light-desktop.png)

You can build an app **for yourself** right away — no course, no ticket, no review:

1. Open **Build** in the menu.
2. Choose a template: *Form with approval*, *Metrics dashboard*, *Calculator*, *Document search*,
   *Checklist*, *Summary assistant*.
3. Describe in the chat panel what you need, e.g. "Add a field for the cost centre and show the
   total per month". The build helper changes the app; the preview shows the result with **sample
   data**.
4. Use it. Private apps are listed in the inventory automatically so they do not get lost.

The build helper never shares anything and never gives an app more rights. Only you can do that,
with a button in the platform's own dialog.

## Building with the keyboard

- In the preview each building block is **one** tab stop: the arrow keys (and `Home` and `End`)
  move between building blocks, Enter selects one. Screen readers name it like the outline, for example "Form: New
  report", and say which one is selected.
- Fields and buttons in the preview only respond once **Try out** is on.
- In the outline the arrow buttons move a building block within the page; the button with the right arrow
  moves it **to another page**.
- **Undo** (Ctrl+Z, ⌘Z) and **Redo** (Ctrl+Shift+Z, Ctrl+Y) say what they undid or redid.
- On a phone the building blocks and the outline come first; the **Go to the preview** link jumps to the
  preview.

## Using real data

| You want to | You need | Review |
|---|---|---|
| Use sample data | nothing | none |
| Upload your own spreadsheet | nothing | none — but the file stays **private to you** and is deleted after 30 days |
| Read internal data you already have access to | Level *Build for me* (automatic) | none for private apps |
| Share with your team | Level *Build for my team* (30 minutes) | Team reviewer, ≤ 2 working days |
| Use personal or confidential data, write data, use a language model with data | Level *Build with data* | Data owner, ≤ 5 working days |
| Use employee data, special categories | *Build with data* + additional attribute | Data owner + data protection officer (+ works council) |

When you hit a limit, the platform tells you which level you need and how long the module takes.
Your draft is kept.

### Why your upload cannot be shared

Uploaded files are often exports from other systems with data that needs protection. So uploads
stay private. If your team needs the data, ask the **data owner** of the source to provide it as a
*view* — then it can be shared safely and stays up to date.

### When no integration is enabled yet

While no integration is enabled for apps, the **Data** tab says "No integration is enabled for
apps yet." under *Connected systems*, with the contact point of your installation. **Request
enabling** creates a task for everyone who enables integrations; it stays open until an
integration is enabled for apps. You can still create your own tables.

## Starting from files

If you already have an app as a folder or ZIP file (for example made with a chat assistant), choose
**Start from files** on the new-app page and upload it. The platform runs the same checks as for
every app and shows a report in plain language. Many findings come with a **Fix** button (for
example "load the chart library from the vetted copy instead of the internet"). Nothing is
published by uploading.

To have a chat assistant outside the platform produce something that passes the checks, give it
the **prompt pack** ([templates/prompt-pack](../../templates/prompt-pack/)): the build rules in
English and German, a system prompt, two example apps, and the list of **vetted libraries**
(Chart.js, uPlot, Preact with htm, Pico CSS) that apps may include as files. Never paste real data
into an external assistant.

Building in LibreChat instead: see [builder-chat-clients.md](builder-chat-clients.md).

## Templates added in 0.2

| Template | For | Note |
|---|---|---|
| `form-capture` | Inspections and defect reports with photos and a PDF printout | The photo comes from the platform's capture dialog; the PDF is made by the platform |
| `shift-checklist` | Shift handovers on shared terminals and phones | Large targets, no names stored, entries can be added offline |
| `datev-deadlines` | Deadline lists from a nightly DATEV export | Shows "Data as of …" and warns when the export is stale ([datev-csv-pattern.md](datev-csv-pattern.md)) |
| `christmas-bingo` | Bingo at the company Christmas party | Host view for the projector, cards on phones, shared state in the app store, nicknames only, rounds expire after 30 days |

**Photos** need the permission `media` with `capture: [photo]` and a class; photos of people or
their workplaces are at least `personal`, which means a review at level H. **Offline entry** needs
`spec.offline.tables` and works only for tables up to `internal` ([offline.md](offline.md)).

### How photo capture works

The app never touches the camera. `studio.media.capturePhoto()` asks the platform, which opens its
own dialog on top of the app:

- **Use camera** shows a live picture (the rear camera on phones) and **Take photo** keeps the
  current frame. The browser asks once whether the platform may use the camera.
- **Choose photo** opens the file chooser; on phones it can also open the camera app. Desktops
  without a camera, and people who do not allow the camera, use this.
- The platform shrinks the picture (longest edge 2048 pixels unless the app asks for 640 to 4096)
  and saves it again as JPEG. Location (GPS), camera model, owner name and comments are removed;
  the dialog says so next to the preview.
- **Use photo** stores it for the app; **Cancel** or Escape gives the app "no photo"
  (`MediaCancelledError`), which apps should treat as a normal outcome, not an error.

The photo is stored with the class of the `media` permission **and** of everything the app had
read before, whichever is higher. The app gets an attachment id; `studio.media.read(id)` returns
the picture, and `export.create({format: "pdf", layout: "form", ...})` puts it into the PDF.
Everything in the dialog works with the keyboard and in German and English.

## Sharing

1. Click **Submit for approval**. The platform shows:
   - what changed in terms of data access (the *capability changes*),
   - a short **data sheet**: you answer *what is the app for?* and *how long must entries be kept?*,
   - the check results (traffic light).
2. Choose who should use the app: test group (up to 5 people), team, department, organisation.
3. Submit. You can follow the status like a parcel. If someone rejects it, you see why.
   In organisations with a works council, some apps also wait for the works council's objection
   period: the status then says "Waiting for the works council until <date>".

**Criticality:** for team apps and above you choose how bad it would be if the app were
unavailable (*low*, *medium*, *high*). For *high*, name an emergency contact.

## Changing an app

Every change creates a new version. If the change only affects texts or layout, it goes live
without a new review (some are checked afterwards by sampling), unless the app is marked **Review
every change** (audit-relevant apps, for example under ISO 9001 or IFS); then every change is
reviewed. If it changes what data the app
uses, adds form fields that save data, or changes who can use it, a reviewer checks it again.

You can always go back to an earlier version under **Versions**. If a newer version changed the
table structure, the platform warns you and keeps a copy of the data first.

## Calculators: target-value tables

Calculator apps need a table of examples with expected results ("for these inputs the result must
be ..."). It runs after every change. If a change breaks a result, you see it immediately. Ask the
person who knows the business rule to check the table.

## Rules

- No passwords or sign-in forms in apps. They are blocked.
- No real personal data in examples or test tables — use made-up data.
- Some purposes are not allowed at all, for example ranking or evaluating colleagues.
- Apps that use a language model show a notice to users automatically.

## Ownership

Shared apps need an owner **and** a deputy, both with the right level. If you change jobs or leave,
your team gets a task to hand the app over. Once a year (twice for sensitive apps) you confirm that
the app is still needed and correct.

## Learning

The modules for each level are short (10–30 minutes) and can be done during working time. See
[training/curriculum.md](../training/curriculum.md).
