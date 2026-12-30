# Setting up the reading of documents

*German version: [de/dokumente.md](de/dokumente.md).*

For administrators. Apps can photograph a paper or take a PDF, have a model fill in fields and look for signs
of dangerous goods. This is **off** until a backend of the model catalog is marked as able to read images. Apps
work without it: they say so, and people fill in the fields themselves. The decision behind it is
[ADR-0103](../adr/0103-documents-read-by-a-model-and-checked-by-rules.md).

## Where the pages go

```
photo or PDF ─► dialog of the platform makes pictures ─► gateway stores them for the app ─► model ─► text and values ─► person checks ─► entry
```

- **The whole page goes to the backend you mark**, with every name and signature on it. If the backend is your
  own, it stays with you. If a provider runs it, the page goes to that provider.
- What the backend logs or keeps is outside papaia Studio's control. Check it first.
- papaia Studio stores each page as a photo of the app. Neither page nor text is written to a log.

## What you need

1. **A model that reads images** behind an address that answers `POST {base_url}/chat/completions` with
   messages of the type `image_url` (JPEG as a `data:` address) and with `response_format: json_object`.
   papaia Studio ships no model.
2. **An entry in Studio's catalog** that says "The model reads images": *Administration → Data catalog → Language
   models → Add a model*. Enter the address, the model name, where the gateway finds the key (never the key itself),
   the location and the highest class. An administrator approves it under *Policies → Pending
   changes*, a second one while four eyes are on.

   The same as a document for `papaia-studio admin apply`:

   ```yaml
   apiVersion: papaia-studio/v1
   kind: LlmModel
   metadata: { name: documents }
   spec:
     backends:
       - id: main
         base_url: http://llm-proxy.internal/v1
         model: some-model-that-reads-images
         api_key_ref: env:PAPAIA_STUDIO_SECRET_MODELS
         location: local
         max_class: personal
         images: true
   ```

   In a `kind: LlmBackend` document, `images: true` holds for every alias of the document.
3. **The right class.** Delivery notes often hold names. The class of the app's table decides which backend may
   read the page; a backend below that class is not asked, and the app says that it is not allowed.
4. **Within the papaia platform:** the operator first gives a model that reads images the name `papaia-documents` in the
   platform's model gateway, with the highest class it may receive. Studio's own key opens only `papaia-chat`,
   `papaia-structured` and `papaia-documents`; any other name is refused, whatever Studio's catalog says. The
   form then has address, key and name filled in. The steps for the operator are in the
   [add-on README](../../deploy/papaia-addon/README.md#reading-documents-needs-a-model-that-reads-images).
5. **Room for long answers.** The model repeats the text of all pages. `PAPAIA_STUDIO_DOCUMENT_MAX_TOKENS`
   (default 8192) and `PAPAIA_STUDIO_DOCUMENT_TIMEOUT` (default 120 seconds) bound that; the context window of
   the model has to hold pictures and answer.

## Test the entry

*Administration → Data catalog → Language models → Test*, for models that are approved and switched on. The gateway asks a
short question and then shows the model a made-up picture, in the same way as an app does. It says in one sentence
what it found: works, nobody answers, key refused, the key does not open this model, model unknown, takes no images,
answers in another form, or did not see the picture. No data of yours goes out, neither key nor answer is shown, and
the test is recorded in the audit log.

A new or changed entry can be tested only after it is approved: until then the gateway does not
call an address on the word of one person ([ADR-0110](../adr/0110-models-set-up-and-tested-in-the-console.md)).

Three answers are for operations: an address that is not allowed has to be added to
`PAPAIA_STUDIO_OUTBOUND_ALLOW_HOSTS`; a missing key belongs into `PAPAIA_STUDIO_SECRET_<NAME>` or the file
`/run/secrets/papaia-studio/<name>` of the gateway, followed by a restart; a base address mostly ends in `/v1`,
without `/chat/completions`.

The test says that the model sees and answers in the right form. **It does not say how well it reads.**

## Measure the model before people rely on it

papaia Studio cannot say how well your model reads. The repository holds 28 made-up delivery notes, 13
waste papers and 4 laboratory reports, German and English, clean, skewed, dark, worn and written by hand, with and without dangerous goods and with traps:

```sh
make bootstrap
export DOCUMENT_CHECK_KEY=...        # only if the address needs a key
uv run --package papaia-studio-gateway python tests/document-check/measure.py \
  --base-url https://models.example.com/v1 --model some-model-that-reads-images --repeat 3
```

The report lists apart:

| Line | Meaning |
|---|---|
| misses | Dangerous goods in the note, and the app says "no indication found". **Should be 0** |
| false alarms | Harmless note, and the app says "signs found" or "possible". Two notes of the set do so on purpose |
| lost asterisks | Waste codes whose asterisk the model left out. The check notices most of them, but a person sees a wrong code |
| codes misread | Waste codes and UN numbers with a wrong digit. A wrong digit can give another valid code: **no rule notices that** |
| wrongly good | A laboratory report above the made-up limits that came out as good because a value was misread. **Should be 0** |
| not readable | The app gives no result. One note of the set cannot be read by anybody |
| fields wrong | Values that differ from the note, and how many the app marks by itself |

Add notes from your own work before you decide: the set is small and made up. Repeat the measurement when the
model changes.

Two open models measured this way (December 2026, llama.cpp on one Apple computer, every document twice). The
documents are made up; **real papers can do worse**, so measure with your own as well:

| Model | Dangerous goods missed | Hazardous waste missed | Limits wrongly good | Fields right | Median time |
|---|---|---|---|---|---|
| Qwen3.5 9B | 0 of 32 | 0 of 16 | 0 of 8 | 372 of 384 | 18 s |
| Qwen3-VL 8B | 0 of 32 | 0 of 16 | 0 of 8 | 323 of 384 | not compared |

Neither could read the deliberately blurred photo; the app then says so and the person fills in the fields. False
alarms were the same for both: 6 of 22 delivery notes, 2 of 10 waste papers. The backend should support answers
in the form of a JSON Schema (`response_format`), otherwise models more often answer in a form that is refused.

## What the check can and cannot do

- It finds signs in the text the model copied and in the fields: UN numbers, transport entries, class, packing
  group, tunnel code, limited quantities, hazard statements and words, and articles of a list the app keeps.
- **It cannot find what the model left out**, or goods whose papers say nothing and that are not on the list.
- The check for hazardous waste works the same way with waste codes and words such as asbestos or tar. It carries
  the numbers of the European list of waste, so that a lost asterisk is noticed. The report above counts how often your model
  loses one, also where it is small or smudged.
- A misread digit can turn one valid waste code into another. No rule notices that; the comparison by a person does.
- It never says that a consignment is free of dangerous goods. It does not replace the checks and the
  qualified person that the transport rules ask for.

## Acceptance routes and long laboratory reports

An app can name **where a material may go** instead of a single traffic light: the author lists acceptance routes
in the builder, best first (for example own recycling, backfilling, own landfill, an external landfill with a price),
each with a highest or lowest value per parameter. The app names the first route whose limits all hold, the values that
rule out the better routes, and the price. The decision behind it is
[ADR-0112](../adr/0112-acceptance-routes-checked-in-order.md).

- **A missing or unconfirmed value stops the check.** The result is "not decidable" with the list of missing values,
  until a person enters or confirms them. A later route is never named while a better one may still fit.
- **Units are compared, never converted.** Each number gets a field for its unit. Several numbers may share one unit
  field only if the report prints the same unit for all of them; otherwise a value in g/kg could be compared with a limit
  in mg/kg.
- **Values below the detection limit** ("< 0.1") are no value for the app. For a highest value the person may enter the
  detection limit and confirm it; the real value lies below. A lowest value cannot be decided that way.
- **Nothing is accepted automatically.** The result is a proposal for a qualified employee, and the screen says so.
- The template "Check acceptance of mineral waste" comes with **made-up example limits**. They are not legal values. A
  qualified person replaces them with the values of your own permits before anybody relies on the app.
- One reading takes up to 56 fields: about 25 parameters with a unit field each, more with shared unit fields. A long
  report with several pages needs room for the answer: raise `PAPAIA_STUDIO_DOCUMENT_MAX_TOKENS` if people see "More text
  than can be read at once".

## Dictated or typed text

Apps can also fill in fields from a sentence. That needs no model that reads images. The text goes to a backend
that is allowed for the highest class of the app's tables. Dictation needs speech recognition
([voice.md](voice.md)).

## Values matched against a list

A field can be matched against the rows of a source, for example customers and sites of a data view of the
business system ([ADR-0114](../adr/0114-values-matched-against-a-list-and-import-files.md)). The template
**Voice notes** works this way: somebody dictates "customer Musterbau, site Lindenweg, scaffold stays until
Friday", and the app files the note under customer number and site number.

```json
{ "column": "customer",
  "lookup": { "source": "customers", "labelField": "name", "keyField": "customer_no", "keyColumn": "customer_no" } }
```

- The person sees up to five suggestions and picks one. **Nothing is picked for them**, also not an exact match.
  A value without a pick is saved as it was said, its key column stays empty, and the app says that it is not
  matched.
- `within: {field, column}` narrows a list to the rows of another pick, for example the sites of the chosen
  customer.
- The list is read with the rights of the person, like any source of the app, and its view or function is part of the
  manifest. **The rows never go to the model.**
- At most 2,000 rows are read. For a longer list, give the app a view that narrows it (for example by branch); the
  app says when not every row can be suggested.
- A note can name people. The template keeps notes in a table of the class `personal`; the speech model and the
  model that fills in the fields need approval for that class.

## When something does not work

| What people see | Cause and remedy |
|---|---|
| "The model of this app cannot read images" | No backend of the alias has `images: true`, or the alias is missing |
| "This app is not allowed to do this" | The class of the page is above that of the backend or of the platform catalog |
| "More text than can be read at once" | The answer reached the token limit: raise it, or use fewer pages |
| "The document could not be read" | Test the model in the administration first. The backend failed, took too long or did not answer in the agreed form; the gateway's log names the kind of failure without content |
| "This PDF is protected with a password" | Use a copy without a password, or photograph the pages |
