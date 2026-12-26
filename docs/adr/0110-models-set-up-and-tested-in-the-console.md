---
status: accepted
date: 2026-12-26
decision-makers: papaia Studio maintainers
consulted: ADR-0030 and ADR-0035 (four eyes for addresses and keys), ADR-0085 and ADR-0086 (model routes), ADR-0090 (speech), ADR-0099 (chat clients), ADR-0103 (documents)
informed: console, gateway and control-plane maintainers, operators through deploy/papaia-addon/README.md and docs/guides
---

# Administrators set up models in the console, and the gateway tests what is in force

## Context and problem statement

The console listed models and could not add one. Reading documents needs a model that reads images, so
a customer needed the seed directory, the API or a shell for a main feature. Whoever got that far
could not tell whether the entry worked: a wrong name, a key that does not open the model and a model that
sees no images all ended in "the document could not be read".

A test means that the gateway sends a request to an address an administrator typed. ADR-0030 and ADR-0035
exist so that one administrator alone cannot make it do that.

## Decision drivers

- A model can be set up without a shell, and by the same rules as today.
- No request leaves the gateway for an address that a second person has not approved.
- A key is never stored or shown by Studio, also when somebody pastes it into the wrong field.
- The result helps a person who does not know status codes, and carries nothing of the answer.

## Considered options

1. Test only entries in force, named by alias and the id of the address.
2. Test the values of the form before they are proposed.
3. Test a pending change, for the second person before they approve it.
4. No test; a guide for finding errors.

## Decision outcome

Option 1.

**Setting up.** The tab "Language models" of the data catalog adds, changes and switches off models. It sends the
document `PUT /api/v1/config/llm-models/{alias}` that `papaia-studio admin apply` sends, so checks, diff,
four eyes and trail are the same. New entries and changes wait for a second person; the switch applies at once
(ADR-0030). Changing the switch now withdraws a change that still waits: it carried the old switch and would
have undone the new one at its approval, as ADR-0099 found for chat clients.

**Keys.** The form asks where the key is (a setting or a file of the gateway) and holds only the name behind the
namespace. Text that is no such name never enters the state of the page. The control plane refuses

- an address with a user name, a password, a query or a fragment;
- known forms of keys in alias, id, model name and reference, and a reference with twenty or more letters and
  digits in a row.

The refusal does not repeat the value. No check recognises every key in a field that takes any model name; the
key field itself takes none.

**Testing.** `POST /gw/v1/admin/models/test` takes `{alias, backend}` and nothing else.

- Role `platform_admin`, session, CSRF token and a recent sign-in: what proposing the address asks for.
- The gateway looks both names up in the policy bundle, which holds only entries in force. A new entry or a
  changed address can be tested after its approval, a model that is switched off cannot.
- `POST /internal/v1/llm-model-tests` then asks the control plane, for the person's assertion. It checks role,
  entry and address again and writes `llm_model.tested` (alias, id of the address). Without that answer nothing
  is sent, so there is no test without a trail entry.
- The operator's host list, the class of the route in the platform catalog, the locations of the preset, the
  platform halt and emergency stops for the tenant, `llm` or `llm:<alias>` apply. Redirects are not followed.
- Five tests at once and four per minute afterwards, for the whole tenant.
- What goes out is fixed: a short question; for a backend marked `images` the shipped picture through the request
  of `document.read`, with its schema; for the alias of `PAPAIA_STUDIO_SPEECH_MODEL` a tone instead of both. The
  class of the request is `public`.
- A model passes the picture only when its answer has the agreed form and names the number in the picture: some
  models answer in form without ever having seen an image.
- After a refusal without a known code the gateway asks `GET {base_url}/models` with the same key to tell an
  unknown model from a wrong path.
- The answer is one word of a closed list, the step and the seconds. The words separate "key refused" from "key
  does not open this model" by the code `key_model_access_denied`. No text of the address reaches the browser or
  the log. The gateway's security event `model_tested` keeps the word with the names and a pseudonym.
- The tokens of a test count for no app's budget.

**papaia platform.** The add-on declares a third model need, `papaia-documents`, so that Studio's own key opens a
model for documents next to `papaia-chat`. The core accepts it without a route: it makes the key and prints a
warning at the start of the add-on. The name has to start with `papaia-`, because the platform catalog lists only
such names and Studio closes a route the catalog lacks (ADR-0085). The seed does not create the entry: sending
pages with names on them to a model stays a decision of two people (ADR-0103).

### Consequences

- Good, because administrators set up a model with nothing but a browser, once the model runs.
- While the platform setting `approvals.four_eyes` is off (ADR-0106), one administrator approves the own entry. An
  address then reaches the gateway on the word of one person; the operator accepted that with the setting.
- Good, because the test gives one administrator no address they could not already have apps call.
- Bad, because a typing error is found only after a second person agreed, and correcting it needs them again.
- Bad, because an administrator learns whether an approved address answers. They could learn it from an app.
- Bad, because every start of the add-on warns until the operator sets up `papaia-documents`.
- Bad, because an address with a query, which never worked, or with a password is refused now, also in the seed
  directory. A stored one keeps working and has to be corrected with the next change.
- Neutral, because the test says that a model sees and answers in form. How well it reads real papers is
  measured with `tests/document-check/measure.py`.

### Confirmation

- `services/gateway/tests/test_model_test.py`: every word, roles, sign-in, entries that wait, the refusal of the
  control plane, host list, closed route, stops, rate; key and answer never appear.
- `services/control-plane/tests/test_model_setup.py`: pasted keys, the switch, the trail entry and who gets it.
- `apps/console/test/admin/models.test.tsx`; `deploy/tests/test_addon_no_egress.py` for the third name.

## Pros and cons of the other options

- Option 2 is the most convenient and lets one administrator send requests from inside the network to any address,
  with any key reference, and read from the result what is there. That is what ADR-0035 closed.
- Option 3 would find a wrong entry before it is in force. But the gateway would call an address nobody approved
  yet, on the word of the person who is asked to judge it, and with four eyes switched off on that of one. It can be
  added if wrong entries turn out to be a burden.
- Option 4 leaves the customer where the trial installation ended.
