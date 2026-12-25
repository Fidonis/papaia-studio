---
status: accepted
date: 2026-12-24
decision-makers: papaia Studio maintainers
consulted: ADR-0020 (information flow), ADR-0025 (browser exfiltration defences), ADR-0042 and ADR-0057 (device features through the shell), ADR-0082 (model output is data), ADR-0085 and ADR-0086 (model routes)
informed: SDK, blocks, console, gateway and core maintainers, operators, data protection officers
---

# Voice: the shell records, the platform recognises, fixed commands act

## Context and problem statement

People with gloves, at a machine or with limited use of their hands want to operate an app by
voice: open a page, set a filter, hear a figure, dictate a note. Speech recognition of browsers
often sends the recording to the browser's vendor. A microphone in an app frame would let app code
listen in a room. And a spoken sentence that a model interprets freely could trigger things nobody
meant.

## Decision drivers

- App code never gets the microphone or a recording.
- The operator decides which backend receives a recording; papaia Studio keeps none.
- A spoken word never writes, sends or deletes anything.
- Everything that works by voice also works by typing.
- One catalog decides which model may see which data.

## Considered options

1. The shell records, the gateway has the recording turned into text by a model of the existing
   catalog, and the runtime compares the text with declared commands.
2. The browser's own speech recognition.
3. A language model that chooses the action from the text.

## Decision outcome

Option 1.

- **The app declares it.** The section `voice` names the class of what is spoken, the language, up
  to 40 commands and whether dictation is offered. From it follows the permission
  `{kind: media, capture: [speech], class}`, scope `media:speech`. It is an entry of its own next to
  photos, because both can differ in class, and it appears in the capability diff like every new
  permission.
- **The shell records.** `studio.media.listen()` opens a dialog of the shell with a visible
  recording state, a button to start and stop, and an end after at most 60 seconds (default 15).
  The dialog opens with the focus on its title and takes no press in its first half second, so that
  a key meant for the app does not start a recording. An app gets the dialog only after the person
  did something, and not again right after they closed it. The microphone is released after every end, also when the page is hidden or the app is switched
  off. Only the shell documents allow it (`microphone=(self)`); the app frame and the app host keep
  `'none'`. The app receives text and language.
- **The gateway decides and recognises.** `POST /gw/v1/speech` checks session, CSRF, frame, rights,
  kill switches, limits and budget like every other call, and looks at the content of the file, not
  at its name. The model comes from the existing model catalog by the alias in
  `PAPAIA_STUDIO_SPEECH_MODEL`, with the same bounds for class and location. Without this setting
  the answer says that speech is not set up, and apps keep the text field; `studio.app.info()` tells
  them beforehand, so that they show no microphone. A recording is read into memory only once the
  call is allowed and a slot is free: two per session and a number for the process that follows from
  the size limit. Everything beyond gets 429.
- **Commands are a closed set.** Open a screen, set or reset a filter, refresh, read a figure or
  a status aloud, put text into a form field. None of them writes. After `fill` and dictation the
  text stands in the field and the person saves it. The comparison is fixed: case, umlauts,
  accents and punctuation do not count, the longest phrase wins, and an unknown or ambiguous
  sentence is answered with examples. A phrase inside a longer sentence counts, but words left over
  that may be a condition stop a figure and a reset; other commands run and name them. Words that do not fit a field are refused before another
  page is opened, and a filter of the current page is meant before a field of the same name on
  another one. No model chooses an action.
- **Reading aloud stays on the device.** `studio.ui.speak()` uses only voices installed on the
  device. It works only within 60 seconds after this frame has received a spoken text, so an app
  cannot start talking in a room by itself, and never while a recording is open, so that the device
  does not dictate to itself. Otherwise nothing happens, and the app is told so.

### Privacy

- A voice can identify a person, and a recording can catch bystanders. That is why it lives only as
  long as its recognition takes. It is not stored, not logged and not repeated in an error message.
- The text is not logged either. The decision log records that `media.listen` was called, by whom
  and with which result.
- Recording starts only after the person presses a button. There is no listening in the background
  and no wake word.
- The recording is used only to obtain the text. No speaker is recognised, and no mood or
  attention is derived.
- The class of the section `voice` applies to the recording on its way to the model, joined with the
  label of the frame. It raises the frame's label before the text is returned, so spoken
  confidential words cannot flow into a table for internal data.
- Whether employees may be recorded at work, even for seconds, can need an agreement and a
  notice in the room. The permission makes the use visible to the reviewer; it does not replace
  that decision.

### Why the spoken text does not set the model mark

After an answer of a language model the frame carries the mark `model` (ADR-0082): effects then
wait for a confirmation, because foreign content in the prompt can steer the answer. Recognition
also runs through a model, but its situation differs:

- The input is the person's own speech from a dialog of the shell, not a document, a mail or a
  search hit. There is no prompt that foreign text could enter.
- The result is what the person said. It is input like a typed sentence, and typed sentences do not
  set the mark either.
- With the mark, updating a row after a dictated note would be refused, although the person reads
  the note and saves it themselves. That would push people to switch voice off without making
  anything safer.

Two risks remain. Recognition can mishear; therefore the text is visible before it is used, no
command writes, and forms are saved by the person. Someone else in the room or a loudspeaker can
speak into an open recording; this can at most open a page, set a filter, have a figure read out or
fill a field. The mark stays necessary when an app sends the text to a language model: `llm.chat`
sets it as before.

### Consequences

- Good, because the sandbox, the label model and the model catalog stay as they are.
- Good, because typed commands serve people who cannot or may not speak, and work without a speech
  model.
- Bad, because operators need a speech model to use the microphone.
- Bad, because a backend outside the operator's platform receives the recording in full, with the
  voice and whatever else can be heard. The location in the model catalog says where that is.
- Bad, because free sentences are not understood. People learn the phrases of the app; "help"
  lists them.
- Neutral, because devices without an installed voice show the text only.

### Confirmation

- SDK and bridge: `packages/sdk/test/speech.test.ts` (only text reaches the app, limits, cancel, kill
  switch, the 60 seconds for reading aloud).
- Rules: `packages/core/tests/fixtures/screens` (cases 13, 14, 61 and 63) in both test suites;
  `test_speech_is_a_media_scope_of_its_own` in `packages/core/tests/test_manifest_release_02.py`.
- Gateway, headers and dialog are covered by the tests of those members. They have to show that
  neither recording nor text appears in logs and errors, and that the frame has no microphone.

## Pros and cons of the other options

- Option 2 needs no model, but some browsers send the recording to a service of their vendor
  without the operator being able to rule it out, and others offer nothing.
- Option 3 understands free sentences, but turns recognition errors and overheard sentences into
  actions, and its choice cannot be reviewed before release.
