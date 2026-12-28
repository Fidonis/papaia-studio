---
status: accepted
date: 2026-12-25
decision-makers: papaia Studio maintainers
consulted: ADR-0020 (information flow), ADR-0042 and ADR-0057 (device features through the shell), ADR-0058 (block apps), ADR-0082 (model output is data), ADR-0085 and ADR-0086 (model routes), ADR-0090 (second model operation)
informed: SDK, blocks, console, gateway and control-plane maintainers, operators, data protection officers
---

# Documents: a model reads, rules check, a person confirms

## Context and problem statement

Somebody receives a delivery note on paper or as a PDF. The app should take over number, date,
supplier and goods, and say whether dangerous goods may be in the consignment. The builder has no
developer. A model that sees images can copy such a paper, but it also misreads, leaves lines out and
invents values that look right. A document can hold sentences that address the reading program. And a
wrong "no dangerous goods" can hurt people.

## Decision drivers

- Nothing a model wrote becomes a record before a person compared it with the document.
- A value that was not read is visible as not read.
- The result on dangerous goods rests on rules that can be read, tested and reproduced.
- The app never says that a consignment is free of dangerous goods.
- Class limits, budgets, kill switches and audit hold as for every other model call.
- The gateway keeps storing one kind of picture and parses no PDF.

## Considered options

1. A block with a gateway method of its own: declared fields in, checked values and the copied text
   out; rules in the block runtime work on the text.
2. `llm.chat` with images, and the app writes the prompt.
3. A text recognition service (OCR) next to the gateway and rules on its output.
4. The model decides whether goods are dangerous.

## Decision outcome

Option 1.

**Capture.** `studio.media.captureDocument()` opens a dialog of the shell for up to eight pages
(default four): photos one after the other, picture files, or a PDF. The shell draws the pages of a
PDF and uploads each as a JPEG with the rules of ADR-0057, so storage, limits, erasure and
retention stay as they are. The limit is shown in the block and in the dialog. A longer document is
refused as a whole: a part of it would look like all of it, and the missing page may be the one with
the UN number.

**PDF reader.** pdf.js (`pdfjs-dist`, see `THIRD_PARTY_LICENSES.md`) is loaded when somebody chooses a PDF, never with
the console. It runs in a worker of the shell's origin. The shell's CSP stays unchanged: no
WebAssembly (the plain script decoders for JBIG2 and JPEG 2000 are delivered with it), no generated
code, no fonts from memory. Fonts for PDFs that carry none are delivered with the console. Scripts,
forms and links in a PDF have no effect.

**Reading.** `document.read` takes a model alias, the attachment ids, up to 40 fields and the checks
the app runs. No parameter is a prompt; labels and hints go into the request as quoted data.

- The pages must be photos of this app **and** of the calling person.
- Their labels raise the frame before the backend is chosen. Then the scope `llm:<alias>:data` is
  decided as for `llm.chat`, and only backends marked `images` in the model catalog are asked. An
  alias without one is refused with a text that says what the administration has to do; `app.info`
  tells the app beforehand (`image_models`).
- The request carries the form of the answer as a JSON Schema. A backend that refuses it is asked for a
  JSON object instead. The checks below apply either way.
- The answer has to be one JSON object with exactly the agreed keys, else nothing of it reaches the
  app. A value that does not fit its field is dropped and reported as `unusable`, not repaired.
- Every value is compared with the copied text. One that is not there gets `in_text: false`. So does one the
  text shows in a way that can be read twice: `2.350` is 2350 or 2.35 and only the other numbers of the
  document tell which; `02/12/2026` is December or February; `1 250` may be one number or two; a number below
  a limit (`< 0,05`) is no value. Signs, times, whole words and the case of units (`Mg`, `mg`) count. The
  value is marked, never changed.
- The text is untrusted and long. It is taken apart once, in time linear to its length, so that no document
  can hold up the gateway; a test holds the time.
- Models that give one string per line instead of one per page are understood: the lines are joined. With
  several pages it is then unknown where a page ends, so the copy does not count as complete.
- An answer cut off by the token limit is no reading. Its tokens count.
- The answer is model output (ADR-0082): foreign addresses are removed, and the frame carries the
  mark.

**Confirming.** The block shows the pages next to the fields. What was not read is an empty field
with a note; a yes/no nobody read stays open instead of "no". Saving is a `store.insert` of a new
row with the values as they stand in the fields, which ADR-0082 allows after a model answer. Page,
text, result and signs can be stored with it, and every further page in a column of its own.
With `process` the block hands the saved entry over to papaia Flow (ADR-0104): the shell shows target and content first,
because the frame holds a model answer, and whoever declines has saved and sent nothing. The pages do not go to
Flow. Whoever decides there opens the entry through its link, and sees the pages when they may read it.

**Dangerous goods check.** Plain rules in the block runtime (`packages/blocks/src/checks`) look at
the copied text and at the fields as the person left them: UN numbers, transport entries, class,
packing group, tunnel code, limited quantities, hazard statements and words in German and English.
A list of the customer (article and UN number, a table of the app) is one more source. Each sign
names its words and its place.

| Result | When |
|---|---|
| `found` | at least one clear sign |
| `possible` | only vague signs |
| `none` | no sign, and the whole document (and the whole list) was read |
| `unreadable` | no sign, but something could not be read |

- The view of the model is one vague sign. It can raise the result and never lower it.
- A sentence such as "no dangerous goods" is shown and proves nothing.
- Text that addresses a reading program is a vague sign: such a paper deserves a look.
- `none` has a neutral mark, no green one, and always comes with the sentence that a qualified person
  decides.
- A UN number is shown without the name of the substance. No list of substances is delivered: its
  source, licence and content would have to be checked and kept current with every edition of the ADR.

**Hazardous waste check.** Hazardous waste is another question than dangerous goods in transport, so it is
another set of rules in the same engine, with the same four results, evidence and sentences. An app can switch
on both. The rules look for codes of the European list of waste and for words on asbestos, tar and other
pollutants in German and English.

- A code with its asterisk is a clear sign. A code without one is looked up in the list the runtime carries:
  if it always has an asterisk, the app says that it is missing. Only a code the list holds as one that never
  has an asterisk is settled. An unknown or doubtful code is a vague sign.
- The list holds numbers only. Its sources are the German ordinance on the list of waste (as of 30 June 2020)
  and Delegated Decision (EU) 2025/934 on batteries, applicable from 9 December 2026. Where they differ, the
  stricter one counts. A test pins the counts; a new edition of the list means a change of
  `packages/blocks/src/checks/waste-codes.ts`.

**The customer's own limits.** The author enters rules for the fields (comparison, value, unit, result, reason)
with the operators of the status block; the first rule that matches decides. No limits are delivered,
not even as examples; the template for laboratory values starts without any, and without a rule every result is
`undecided`.

- The result is `good`, `warn`, `bad` or `undecided`. A rule whose value is missing or whose unit is another
  one stops the evaluation, because it might have been the one that matches. A good result needs every rule
  decided, also later ones. A value with `in_text: false` decides nothing until the person has confirmed or
  changed it. The same holds for `null`, which every yes/no has and a choice in other words: the text proves nothing
  there, so a rule "yes is good" would turn green on the word of the model alone. Only a field a limit looks at, or
  takes its unit from, asks for this; other forms get no extra press. Rules known to match are shown even when the result stays open.
- Units are compared, never converted: `mg` and `Mg` are nine zeros apart. The unit comes from a field of its
  own; a limit without that field is compared as a plain number, and the validator refuses a limit whose unit
  nobody reads.

**A text instead of pages.** `document.read` also takes a dictated (ADR-0090) or typed text. The answer has the
same checks, without the copied text, which is the text itself. Every model the app declares may read it. A
text has no label of its own, so the frame takes the highest class of the app's tables before the backend is
chosen. Dictation only fills the text field; the person starts the reading and confirms the fields.

**Model catalog.** A backend has the field `images` (default false). It is stored inside the existing
`backends` document of an alias, so there is no database migration. A change waits for a second
person like every change of a backend.

### Consequences

- Good, because the check works without trusting the model and can be repeated by anyone from the
  stored text.
- Good, because the same block reads any paper; the check is an option of it.
- Bad, because an error in copying is an error of the check. A line the model leaves out without
  saying so cannot be found by any rule. The comparison by a person is the only remedy, and the
  texts say so.
- Bad, because rules raise false alarms, for example for an article number written like a UN number.
  They are chosen to ask once too often rather than once too seldom.
- Bad, because the whole page goes to the model, with every name on it. The class of the table
  decides which model that may be.
- Neutral, because the block declares model access for its app. Reading any table of such an app sets
  the mark of ADR-0082, so changing rows, ticking off a checklist and sending wait for the
  confirmation of the person.
- Neutral, because the text of a PDF is not read directly but recognised from its picture. The gateway
  would otherwise have to trust the shell's text or parse PDFs itself.

### Confirmation

- Gateway: `test_documents.py` (fields, forms of an answer, ownership, class, budget, limits, no
  content in records), `test_documents_stub.py` (photos of the test set over real HTTP against a
  stand-in).
- Rules: `packages/blocks/test/dangerous-goods.test.ts`, on the true text of the test set and on single
  phrases; `hazardous-waste.test.ts` also on the waste papers, `limits.test.ts` on values. Block: `packages/blocks/test/document.test.ts`.
- Shell: `apps/console/test/device/documentDialog.test.tsx`, `runnerDevice.test.tsx` and `pdf.test.ts`
  (the PDFs of the test set with the real reader).
- Test set: `tests/document-check` with 28 made-up delivery notes and 17 waste papers and laboratory reports. The stand-in there recognises the
  pictures and cannot read; its results say nothing about reading quality. `measure.py` runs the set
  against a real model and lists misses, false alarms, lost
  asterisks and misread digits apart.

## Pros and cons of the other options

- Option 2 needs no new method, but every app would write its own prompt and its own check of the
  answer, and a prompt of an app cannot be trusted to name instructions in a document as content.
- Option 3 reads printed text reproducibly, but adds a service, a container image and a model per
  language, is weak on handwriting and skewed photos, and does not fill in fields. It can still be
  added behind the same method.
- Option 4 cannot be explained or reproduced, and a sentence in the document could change its result.
