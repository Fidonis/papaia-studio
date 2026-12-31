---
status: accepted
date: 2026-12-24
decision-makers: papaia Studio maintainers
consulted: ADR-0003 (sandboxed iframe bridge), ADR-0042 (device features through the shell), ADR-0058 (block apps), ADR-0088 (dashboards)
informed: blocks, console, gateway and core maintainers, operators
---

# Display apps show data and can do nothing else

## Context and problem statement

Teams want to put figures on a screen in a hall, an office or a meeting room. Such a screen runs
for hours without a person in front of it, often signed in with a person's session, and anyone who
passes by can touch it. An ordinary app on that screen could write, export or send with the rights
of the person who signed in. It also turns into a trap when the session ends: old figures stay on
the screen and look current.

## Decision drivers

- What stands unattended can change nothing and can take nothing out.
- This is a property of the app that a reviewer can see, not a setting of the screen.
- Old data never looks current.
- The app frame gets no new browser rights.

## Considered options

1. A section `display` in the screens file that makes the app show-only.
2. A setting at the link or in the console that hides the controls of any app.
3. A separate kind of app with its own runtime.

## Decision outcome

Option 1.

- **The presence of `display` decides.** Both validators then refuse the blocks form, checklist,
  workflow, ask, custom and filter, the options `editable`, `action` and `export` of a table,
  `drill` of a chart, `searchArg` of a document list, and the voice section. Custom blocks are
  refused because their code could do any of this. The check pipeline validates
  `app.screens.json` again and blocks a release that breaks the rules, also one that was committed
  past the builder.
- **The permissions follow.** They are derived from the blocks (ADR-0058). Without the refused
  parts there is no writing tool, no sending, no export, no model and no capture among them. The
  check refuses a manifest of a display app that asks for more than its screens read. The
  permission for the app's own tables has no read-only form in the manifest; the runtime of a
  display app contains no part that writes to them, and the grants of the table (ADR-0076) stay the
  limit at the gateway.
- **The mark in the catalog** ("only shows data") needs more than the word `display`: valid screens,
  no permission beyond them, and no code but the unchanged runtime with its usual start-up.
  `papaia_studio_core/vetted/block-runtime.json` lists the digests of the runtime per version (and
  `block-runtime-history.json` the builds a later one replaced, ADR-0119). A
  display app with other code can be released after its review, but carries no mark.
- **The runtime** uses large type, fills the screen and reads the data again every
  `refreshSeconds` (30 to 3600, default 300). With `rotateSeconds` it changes between the screens.
  Rotation can be paused by button and controlled with the arrow keys, and it does not start by
  itself for people who prefer reduced motion. The time of the data is always visible, and a
  failed refresh is shown as such.
- **The shell** opens the app with `/a/<short name>?view=display` (or `/run/<app id>?view=display`) without the console's frame. Full
  screen and the wake lock belong to the shell document. The app frame's permissions do not
  change. An exit is always reachable by keyboard and pointer.
- **The end of the session is a visible state.** The shell then shows a clear request to sign in
  and no longer the figures.

The view changes only the look. Any app can be opened in it, and only the section `display`
promises that the app writes nothing.

### Consequences

- Good, because a reviewer recognises a display app by one section and a short list of permissions.
- Good, because a touch on the screen can at most pause or turn a page.
- Bad, because whoever stands in front of the screen sees data with the rights of the person who
  signed in. The class of the data has to suit the place; the builder guide has to say so.
- Bad, because an app that both shows and records needs two apps on the same company data. An app's
  own tables belong to that app alone: a display cannot read the table another app fills, and
  nothing fills its own. The builder and the check say so; until apps can share tables, a display
  needs a view or a function as its source.
- Neutral, because the digests of the runtime have to be written again with every change of it
  (`templates/scripts/block_runtime.py`; `make test-templates` compares them).
- Neutral, because sessions end as they do elsewhere. A screen that has to run for days needs an
  operating decision about its account, not a longer session for everyone.

### Confirmation

`packages/core/tests/fixtures/screens` (cases 12, 60, 62 and 65) in both test suites;
`test_a_display_app_derives_reading_only` and
`test_every_acting_block_is_refused_in_a_display_app` in `packages/core/tests/test_screens.py`;
`packages/core/tests/test_checks_block_app.py` for the release and the mark.

## Pros and cons of the other options

- Option 2 hides controls, but the permissions and the code behind them stay, and the reviewer
  does not see where the app is used.
- Option 3 separates cleanly, but doubles runtime, builder and check rules for a difference that a
  list of refused parts describes completely.
