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
2. Describe in one sentence what the app should do, or choose a start point: *Dashboard*, *Display*,
   *Voice app*, *Form / capture*, *Checklist*, *List / table*. *Request with approval* appears when
   papaia Flow offers a process that apps may start ([below](#request-with-approval)). Ready-made
   templates with example content are further down the page; the templates that contain code, among
   them *Form with approval*, are under **For developers**. *Dashboard* and *Display* first ask
   [where the figures come from](#where-the-figures-come-from).
3. Change the app with building blocks, or tell the build helper what you need, e.g. "Add a field
   for the cost centre". The preview shows the result with **sample data**.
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

## Ready-made apps from the catalog

**Build → Ready-made apps** (or **From the catalog** on the start page) lists apps you can take over
and adapt ([ADR-0116](../adr/0116-app-catalogs-pinned-bundles-taken-over-as-drafts.md)). Studio ships the
catalog "Fidonis Mikro-Apps": acceptance of mineral waste, delivery note with booking proposal, notes
by voice, orders for drivers, help at the terminal, defect report, visitor registration, leave
request with approval (a papaia Flow process), a key-figure dashboard and goods receipt. Further
catalogs come from vendors your administrators entered; each says who signed it, and each card names
the licence and how to reach the vendor.

- Each card says who made the app, its version and what it needs in plain words: a Flow process, an
  integration, a model, personal data, photos or speech.
- **Take over** makes the app a private draft that belongs to you and your team. Its files are
  exactly the catalog's (pinned by a checksum) and go through every check, like an upload. The page
  shows the result; on the app's page you adapt, share and submit it as usual. An app that needs an
  integration or a Flow process your installation lacks is still taken over; the check report names
  what is missing.
- The app's overview and the review page show its origin: catalog, version and whether the shown
  version is unchanged or adapted.
- When the catalog has a newer version, the card and the app's overview say **Upgrade available**.
  Applying it is your decision: it becomes one new state of the draft, every check runs again and
  **Versions** shows the change; your own adaptations can be restored from there. Name, team and
  sharing of the app stay as they are.

## Upgrading the building blocks of an app

An app keeps the building blocks it was built with
([ADR-0119](../adr/0119-existing-apps-get-the-current-block-runtime-through-a-draft-commit.md)). When
newer ones exist, the app's page shows **Building blocks** with the versions and what changes.
**Upgrade building blocks** makes one new state of the draft: screens, code and settings stay, only
the building blocks are replaced, and every check runs again. It goes live only through the usual
release path; until then the released version keeps running. Building blocks changed by hand are not
replaced. Administrators find apps with older building blocks at the end of the inventory.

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

### Files

A field of the type **File** keeps a document a person picks (PDF, picture, text or CSV, Word, Excel,
PowerPoint without macros). The platform checks it by its content, can scan it for malware and hands
it out only as a download. See [files.md](files.md).

## Where the figures come from

After **Dashboard** or **Display** the builder asks for the source. Nothing is created until you choose
**Create app**.

| Source | What you choose |
|---|---|
| **Function of a connected system** | A function that reads, for example a list of invoices. When its answer holds several lists, choose one. Required inputs, for example a year, are asked as fixed values. The app asks for as many entries as the function gives in one answer, mostly 100; you can change the number on the **Data** tab. Has the system more, counts, sums and charts cover only these and are marked as incomplete: narrow the entries down or use a data view. |
| **Company data source** | A data view your administration provides. A required filter takes a fixed value or an attribute from your sign-in, for example your department. |
| **Own table with a form** | What is recorded, separated by commas. You and others enter the figures in the app. Below it you read which fields were recognised as numbers, for example "Revenue" or "Hours"; only those can be added up. You can change the type of a field later on the **Data** tab. |

- An entry you may not use is in the list with the reason and cannot be chosen, for example "needs
  qualification Q3". A function that requires a more complex input cannot be used here.
- Without an enabled integration you can request one here, and your own table still works.
- **The first page uses the fields of the source**: the number of entries, a sum of the first number, a chart by the
  first choice or short text, the entries per month and a list with up to six fields; a dashboard also gets
  a filter. Change everything afterwards with building blocks.
- **When the source does not say which fields it returns**, the app starts with the number of entries and the list.
  Further building blocks then ask for the name of the field.
- You can change the list, the inputs and the filter values later on the **Data** tab.

## Number formats

Under **Number formats** on the **Data** tab you say how the numbers of a field look: number, whole number,
amount with currency, percent or unchanged, with decimal places and a unit where they fit. The same choice, without
places and unit, stands next to the field in the settings of key figures, charts, tables and states. A format
applies wherever the app shows the field; the data itself stays as it is.

- **Suggestions** come from the type and the name of a field, for example an amount for `grand_total`. They show an
  example and only apply after **Use suggestion**. Numbers that name something, such as a postcode, a customer
  number or a year, get none; choose **Unchanged** when they should look exactly as stored.
- **Percent** expects shares: 0.25 becomes 25%. When your data hold 25 for 25 percent, choose **Number** with
  the unit %. For whole numbers and fields of own tables the builder suggests exactly that.
- A key figure with a **Display** of its own keeps it; with "As set for the field" the format of the field applies.
  A **Unit** of its own takes precedence over the format of the field as well.
- When you remove a data source, the formats of its fields go too, unless another source has them.

## Building a dashboard

Everything here works without code, with building blocks in the builder. Start with **Dashboard** on
the new-app page and [choose the source](#where-the-figures-come-from), or start with the dashboard template. In the repository the templates are called
`management-dashboard`, `wall-display` and `voice-app` (`templates/README.md`).

![Dashboard with filters, key figures and charts](../screenshots/en/app-dashboard-light-desktop.png)

| Building block | What it does | Good to know |
|---|---|---|
| **Key figure** | Count, sum, average, smallest or largest value | Optional: a target, a comparison with the period before, a small trend line |
| **Chart** | Bars (upright, horizontal, stacked), lines, areas, pie, ring | Optional: combine dates by day to year, split into up to 6 data sets (the rest is "Other"), select by clicking a group |
| **Filter** | One choice for everything on the page: a value, several values, a period, a search | Kept only while the app is open. A building block without the field says "Not filtered by" |
| **States** | One entry per line with a state such as "Check" or "Fine" | The first rule that matches decides; every state has a text and a shape, never only a colour |

- **Comparisons are fair.** On 10 March, "month" compares 1 to 10 March with 1 to 10 February, not
  with the whole of February. Data that name only the month are compared with the whole month before,
  and the app says so. Without earlier values it says "no comparison". Comparing by day needs a time in
  the date column: without one the app shows today and the whole of yesterday next to each other and
  gives no verdict.
- **Better is** says which direction of a key figure counts as an improvement: a higher value, a lower value or
  no rating. With no rating the comparison says only "higher" or "lower" and the target only the gap. Until you
  choose, a key figure whose field or label names costs or expenses ("Materialkosten", `travel_expenses`) has no
  rating, every other one counts a higher value as better.
- **The large figure counts everything**, not only the period of the comparison. Comparison and trend
  line name their periods; a filter on their own date column does not change them, other filters do.
- **Periods show the latest.** A chart over time shows the latest periods up to its limit and says how
  many there are; months without entries count as 0. Other charts add up the smallest groups as
  "Other", pie and ring from the seventh group on.
- **Functions** of a connected system bring their field names along when the connection describes its
  answer; otherwise you type them. When the answer holds several lists, choose the one with the entries
  on the **Data** tab.
- **Codes of other systems** such as `paid` get readable names on the **Data** tab under **Names for
  values**.
- **Large preview** shows the page at the width of a real screen; the desktop preview is scaled to fit.
- **Figures of papaia Data** are calculated by Data, one figure per group. Sums and counts of groups
  add up, the smallest and the largest value are picked from them. An average or a number of
  different values cannot be calculated from groups: the building block then shows "This figure
  cannot be calculated from groups. Query it in Data without this split." instead of a wrong number.
  Pie, ring and stacked bars need figures that add up; the table below them always shows each group.
- **Lists show at most the latest 2000 entries** of an app table. Key figures, charts and counts cover
  all entries. If that is not possible, or a source reports that its answer is incomplete, the
  building block says so. For large sources outside the app, ask the data owner for a view that already
  adds up, or use a metric of papaia Data.
- **Download as CSV** writes the table as it is shown: the column labels as headings, the names for values
  instead of codes, numbers and dates in the notation of the language (in German with semicolon, decimal comma and
  `dd.mm.yyyy`), in UTF-8 with a byte order mark, so a spreadsheet opens it with a double click. Negative numbers
  stay numbers. Apps and systems that need the plain format call `export.create` without a layout.
- **Search and filter decide what the file holds.** While they hide entries, the table asks next to its buttons
  which entries go into the file: only the shown ones (the default) or all. This applies to the download and to an
  import file. Up to 1,000 shown entries of an app table can be chosen one by one; with more, narrow the search
  down or take all.
- **A filter is not a protection.** The browser has already received all entries, and a download of all entries
  contains them. What someone must not see has to be kept back by the view, the table's rights or the
  integration.

## Request with approval

Which workflows an app uses, in which direction and with which data, shows the section **Workflows** in the app's
settings; [Studio and Flow](studio-and-flow.md) explains how the two split the work.

Someone fills in a form, someone else decides, and the person who asked sees the answer. Two **building blocks**
do that together with papaia Flow, without code:

- **Start workflow** shows the fields of a workflow and sends them. After that it shows the state of
  the request while the page is open: in progress, waiting for a decision, approved, rejected,
  completed or ended without a result.
- **My requests** lists the person's own requests from this app with date, run number and state, newest
  first, for 90 days. Nobody sees the requests of others.

How to build it:

1. Choose the start point **Request with approval**, or add **Start workflow** in any app and then
   **My requests**.
2. Choose the **workflow**. The builder asks which one before it adds the building block; nothing is picked for
   you. The list holds the workflows of papaia Flow that you may start.
   Its fields are taken over: text, number, date, yes/no, choice. You can change labels, the title, the text of
   the button and the confirmation. **Your workflow is not in the list?** Then it does not exist yet: the
   administration of papaia Flow sets up new workflows. **Request a workflow** in the section **Workflows** helps you
   describe what it should get and give back.
3. If the workflow is marked "not enabled yet", choose **Request enabling**. The administration gets a
   task; two administrators enable the workflow. You can go on building meanwhile, but requests can
   only be sent once it is enabled. If the administration declines, the building block shows when and why.

Good to know:

- **To submit the app** you need the level *Build with data*, because it sends entries to another system,
  and the app is reviewed. Building and trying it out needs no level.
- **Who decides is set in papaia Flow**, not in the app. The workflow runs in the name of the person who
  sends the request; whoever decides gets the task in papaia Flow and in the task lists of papaia.
- **The workflow changes?** The building block says so and offers **Take over again**. Your labels stay.
- **A workflow that does not fit**, for example because it asks for a file, is named together with the
  details a building block cannot ask for. It can be used once the workflow no longer needs them.
- **Without papaia Flow** both building blocks stay in the palette, and one sentence says why they cannot
  be used. Apps that already have them stay as they are and say "State not available right now".
- **An entry the workflow does not accept** is marked in the form with the reason. The entries stay.
- When the app has read data above the class the target allows, nothing is sent.

## Entries that go on to a workflow

Use this when entries should stay in the app **and** somebody else has to act on them, for example drivers who
record orders. The template **Driver orders** shows it ready to use: key figures, the recorded orders with
their state, and a form with customer, pick-up, delivery, date, goods, dangerous goods and a photo. Two more pages
show each driver their orders for today and let the dispatcher assign them.

In the settings of a **form**, under **After saving**:

- **Hand over to a workflow**: every saved entry starts a workflow of papaia Flow. Switched on, it asks which
  workflow; nothing is picked for you. Then choose for each field of the workflow the column it gets; columns
  with the same name are matched for you.
- **A photo cannot be handed over.** Give a text field of the workflow **Link to the entry** instead. Whoever
  decides opens the link, signs in and sees entry and photo, if they may see the entry in the app.
- **Record without a connection too**: new entries wait, encrypted, on the device. This works up to the
  level "Internal" and without columns about people. Photos need a connection.

**My requests** can list the entries of the table instead of the sent requests alone. Every entry then says
where it stands:

| State | Meaning | What the person can do |
|---|---|---|
| Saved, not handed over yet | Nothing was started: the workflow is not enabled yet, papaia Flow could not be reached, or it refused the entry. Or somebody changed the entry before it was sent once more; Studio then shows what goes out and asks | **Hand over now** |
| Hand-over not confirmed yet | papaia Flow did not answer. The workflow may run already | **Check again**; it never starts a second one |
| In progress, waiting, approved, rejected, ... | The state in papaia Flow | nothing |
| Handed over | Somebody else's entry. What became of it is shown in papaia Flow to those who may see it | nothing |

**Before the workflow exists** you can use the app already. Entries are saved and wait in the list; once two
administrators have enabled the workflow, everyone hands over their own.

**Two example workflows** go with the templates:
[driver order](examples/flow-driver-order.yaml) for *Driver orders* and
[delivery note](examples/flow-delivery-note.yaml) for *Check a delivery note*. The administration of papaia Flow
puts in its own folder, service account and groups and releases the workflow there. Fields and link match the
templates, so nothing has to be assigned. In the task the link stands next to the values
(`details` of the approval step):

```yaml
details:
  Auftrag: "${trigger.data.order_link}"
```

Whoever decides needs the right to see the entries of the app, otherwise the link opens nothing.

**Who sees what:** when you share the app, choose "everyone adds entries and sees only their own". For
dispatchers, who see all of them, switch to **Code** at the top, open `papaia-studio.yaml` and there **Settings ›
Storage**. Choose their group under **Another group** if you do not belong to it, and tick it under *Who may read*. When
you submit, choose to keep the rights you set. Only the person who recorded an entry can hand it over.

### Entries for a particular person

Work also comes the other way: somebody plans it and gives it to a person, for example an order to a driver. Add
the building block **Assigned entries** twice:

- **What is assigned to the person, to confirm.** With a date column the list starts with today and with what is
  still open from before. Each step is one button, for example **Accepted** and **Done**; the time is recorded, and
  you can allow a photo per step.
- **All entries, to assign them.** Choose a person and press **Assign**. The list offers people who can open the app
  and may see and edit entries in it. **Take back** makes the entry free again. If you give an entry that is
  already confirmed to somebody else, the confirmation is removed; the history keeps it. People with the same name
  have a short code behind it, the same one in the list and in the question before assigning. After an entry
  has been assigned and taken back 500 times in all, it has to be entered anew.

A person finds a newly assigned entry in **My tasks** as well, also in the other modules of the platform, until the first
step is confirmed. The task names the app and nothing of the entry; there is no mail.

A step can go on to a workflow of papaia Flow: the starter **Driver orders** hands **Done** over once the driver
presses it, with the customer, the times and a link to the entry. If Flow does not answer, the entry shows
**Hand over now** to the driver until it went on; nothing starts twice. Whatever the workflow tells the driver at the end
appears under its state ([ADR-0113](../adr/0113-dispatching-orders-with-flow.md)).

While an entry is assigned, the person can only confirm it. Its content is changed by those who may edit all
entries. **History** shows who assigned, changed and confirmed it and when; names are shown only to people who
assign.

**Who may assign:** when you share the app and choose "everyone adds entries and sees their own and those
assigned to them", the people responsible for the app assign. For another group, such as dispatchers, open
**Storage** the same way and tick it under **Who may assign entries to a person**. That group sees all entries.

**A page only for some people.** In the settings of a page, **Show this page to** leaves it out for everybody who may
not assign (or add) entries. The template does this with "Assign orders". This keeps the app tidy and is no protection:
who may read and write is decided by the rights of the table, also when the page is hidden.

The app needs a retention period, because it now records who did what. Confirming needs a connection.

After an answer of a model in the app, Studio shows what is about to be saved and sent, and asks
first.

## Building a display app

A display app hangs on a screen and only shows data. Start with **Display** on the new-app page, or
turn an app into one with **Show only**; the builder first says what will be removed. It cannot
contain forms, checklists, workflows, own requests, assigned entries, question boxes, filters, own code, editable tables, row
buttons, exports or voice; the builder and the check refuse them.

**A display needs company data as its source**: a data view or a function of a connected system. The
start point asks for it. A table of the display app itself would stay empty: nobody can enter anything in
a display, and no other app writes into it. When you choose **Own table with a form**, or start from the template
or a description, you therefore get an ordinary app with a page for entries. After the approval, put it on the
screen with **Show on screen**; its buttons stay usable there. When you turn an app with its own table into a
display yourself, the builder says that the display stays empty.

You choose how often the data is read again, whether pages take turns, whether a clock is shown,
and light or dark. **Everyone in front of the screen sees the data with the rights of the person
who signed in there.** Choose data that suits the place. Setting up the screen:
[display.md](display.md).

## Building a voice app

People can operate an app by voice or by typing the same words. Start with **Voice app** on the
new-app page, or switch on **Operate by voice** in an app you have; the builder can suggest matching
commands. You need three decisions:

1. **How sensitive are the spoken words?** This is the class of the voice section. If people will
   talk about persons, choose at least `personal`. The recording may only go to a speech model
   approved for this class, and it can raise the review tier of the app.
2. **Which commands?** At most 40, each with 1 to 8 phrases. A command can open a page, set a
   filter, reset the filters, load the data again, read out a key figure or a status, or put words
   into a form field. Page titles, "Refresh", "Reset filters" and "Help" work without
   configuration.
3. **Dictation?** If you allow it, people can dictate into the text fields of forms.

**No command saves, sends or deletes anything.** After dictating, the person reads the text and
presses save. Commands are compared word for word (case, umlauts and punctuation do not matter);
the longest phrase wins, and nothing is guessed. When a question for a figure holds more than the
phrase, for example a town, the app gives no figure and says which words it did not understand. Choose phrases that sound different from each
other, and try them by typing.

Speech recognition needs a model that your administration sets up ([voice.md](voice.md)). Without
it the app still works: it says that speech recognition is not set up, and people type. With
**Try out** you can type the commands in the preview; it uses sample data and never records.

## Apps for the phone

- **Preview:** choose **Phone** above the preview. Screens move into a bar at the lower edge, and the rows
  of a table become cards. This happens by itself; you set nothing.
- Keep the titles of the screens short, and put the most used ones first: five fit into the bar. With six
  or more, four stay there and **More** lists the others.
- **Name, symbol and colour** for the start screen are under **Settings**, **On the phone**. They apply from
  the next published version. Without a choice the app has its own name and a plain symbol.
- **Open on the phone** above the preview shows a QR code once the app has a published version.
- People find **Save as an app on the phone** in the bar above the app. While the app is open, the status
  bar of the phone takes the colour of the app's symbol. The shell keeps the app clear of the notch and
  of the line at the lower edge of the screen; your app needs no insets of its own.
- Nothing of an app is kept on the phone except entries of tables you declare for offline use
  ([offline.md](offline.md#what-is-stored-on-the-phone)).
- Apps published before 0.3.0 get the new navigation and tables with their next version.

These are web apps: people add them from the browser, not from an app store.

## Help at the terminal or on the phone

The template **Help at the terminal** asks a function of the wiki integration and shows the answer with
its sources. In the question box you can name a table and a text column for questions **nobody could
answer**: the person then passes the question on with a button, and only the question is stored. The
template keeps them in "Questions passed on"; whoever may assign gives each one to somebody, who sees
it under "Questions for me" and in "My tasks", writes the answer into the wiki and confirms it. Pick the
integration function in the source of the question box. For a shared terminal see
[kiosk.md](kiosk.md#help-at-the-terminal).

## Reading documents and checking them for dangerous goods

The building block **Read document** lets people photograph a paper or choose a PDF. A model copies the
text and fills in your fields; the people compare every value with the page next to it, correct it
and only then save. The quickest start is the template **Check a delivery note**.

1. **Model.** You see the models that read images. If there is none, your administration has to set one
   up ([documents.md](documents.md)). You can build on; until then people fill in the fields themselves.
2. **Table and fields.** Every checked document becomes one new entry. Choose the columns to read. A hint
   such as "top right, starts with LS" helps the model and the people.
3. **Most pages.** One to eight. A longer document is refused, so that nobody takes a part for the whole.
4. **Keep picture and text**, if somebody may want to look something up later. Both can hold names: set
   the class of the table accordingly, because it decides which model may read the pages.
5. **Check for dangerous goods.** Fixed rules look for UN numbers, classes, packing groups, tunnel codes,
   limited quantities and other signs, in the text and in the fields. With a table of your own articles
   and their UN numbers the app also points out goods whose papers say nothing.
6. **Check for hazardous waste.** Looks for waste codes with an asterisk ("17 06 05*") and words such as
   asbestos or tar. When a code always has an asterisk and none was read, the app says so. This is another
   question than dangerous goods; switch on both if you need both answers.
7. **Traffic light from your own limits.** Enter rules, for example "Lead is greater than 700: Bad, too much
   lead". The first rule that fits decides, so order them from strict to loose, and end with a rule that means
   "Good". Name the field that holds the unit: units are compared exactly and never converted. A missing value
   or another unit gives *not decidable*, never a good result. So does a yes/no, or a choice that is not in the text
   word for word, until somebody has pressed **Value is right** or changed it. The limits are yours; papaia Studio delivers none. The template
   **Check laboratory values** has the fields ready and waits for your rules.
8. **Acceptance routes.** Instead of one traffic light, list the routes a material can take, best first, for example
   own recycling, backfilling, own landfill and an external landfill with a price. Each route gets a highest or lowest
   value per parameter; a new route starts as a copy of the one before. The app names the first route whose limits
   all hold and the values that rule out the better ones. A missing or unconfirmed value stops the check: *not
   decidable*. Limits and routes cannot be on together. The template **Check acceptance of mineral waste** comes with
   made-up example limits, marked as such; a qualified person replaces them before anybody relies on the app
   ([ADR-0112](../adr/0112-acceptance-routes-checked-in-order.md)).
9. **What is read.** Instead of a page, people can type a sentence such as "rubble for the north site, number
   plate …" and get a draft of the fields. They can dictate it when dictation is switched on in the voice settings.

Each check has four results: *signs found*, *possible*, *no indication found* and *not readable*. **It never
says that a consignment is free of dangerous goods or that waste is harmless.** A model can overlook a line, and the rules only see
what it copied. A qualified person decides; do not build a process that skips this person.

An app with this building block uses a model. After reading its tables, changing entries, ticking off a checklist
and sending wait for a confirmation. Put such parts into an app of their own when that gets in the way.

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
