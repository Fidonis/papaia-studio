# Template: voice-app

Customers and notes, operated by voice or typed text (ADR-0090). "customers in Musterstadt" sets a
filter, "how many customers" has the figure read out, "add a note" opens the form and "text ..."
puts the following words into the field.

| | |
|---|---|
| Permissions | `tool` (read): `demo/search_customers`, `store:customer_notes`, `media` (speech, class `internal`) |
| Store | `customer_notes` (internal, no personal columns) |
| Risk tier as shipped | G with internal tools, private reach |

- The platform records after a press of the button and returns text. The app never gets the
  microphone or a recording, and no command saves anything: the person checks the form and saves.
- Without a speech model on the platform, the text field for commands remains.
- `voice.class` says how sensitive the spoken words are. Raise it, and the class of the table, when
  people dictate more than internal information. The form asks people not to write about persons.

## Files

`app.screens.json` is the app in German, `app.screens.en.json` the same app in English. The app
uses `app.screens.json` only. For English, replace its content with that of `app.screens.en.json`
and set `lang` and `<title>` in `index.html`; the permissions stay the same. The other file can
then be deleted. How the start-up files, the generated files and the vendored runtime work is
described in [block-app](../block-app/README.md).

```sh
npm run build -w @papaia-studio/sdk && npm run build -w @papaia-studio/blocks
node templates/scripts/vendor-sdk.mjs templates/voice-app
node templates/scripts/vendor-blocks.mjs templates/voice-app
```

## Data

Customers come from the demo connector (`services/demo-connector`, class `internal`, invented
companies without contacts); notes are kept in the app's own table. `fixtures/gateway.json` also has
a few spoken sentences under `speech` for the mock of the SDK.

The answers in `fixtures/gateway.json` are those of the demo connector. A test
(`services/demo-connector/tests/test_template_fixtures.py`) compares them and says how to refresh
them.
