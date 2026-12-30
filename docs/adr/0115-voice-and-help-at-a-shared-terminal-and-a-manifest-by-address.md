---
status: accepted
date: 2026-12-30
decision-makers: papaia Studio maintainers
consulted: ADR-0042 (kiosk sessions, S9), ADR-0070 (tool sources and the ask block), ADR-0090 (voice apps), ADR-0102 (what the company keeps), ADR-0104 (assigned entries and processes), ADR-0105 (apps on the home screen)
informed: console, blocks, gateway and core maintainers, operators through the CHANGELOG
---

# Voice and help at a shared terminal, and a web app manifest read from its address

## Context and problem statement

Three things did not work, or did not exist, for people at a shared terminal (S9) and on the phone:

1. **Speaking at a terminal.** The gateway already lets a kiosk session record in the apps of its device
   (`microphone=(self)` on the shell, speech through the same kiosk check as every call). But the idle
   timer of the terminal counts only pointer, key and touch events: a person who speaks for longer than
   the idle limit is signed out in mid-sentence. And when the next person takes over ("Switch person"),
   a recording, a recognition still on its way or a spoken answer of the person before could outlive
   the session and reach the next one.
2. **The manifest on an iPhone.** ADR-0105 links the per-app manifest with
   `crossorigin="use-credentials"`, and the route needs a session. WebKit reads the manifest without
   cookies all the same, gets `401` and puts a page without name, symbol or colour on the home screen.
3. **Help.** People at a terminal or on the phone ask the same questions again and again ("How do I
   book a weighing?"). The answers are in the company's wiki or documents. A question nobody has written
   an answer for should not be lost, and should reach somebody who writes it down.

## Decision drivers

- Nothing of one person may reach the next one at a shared terminal: no recording, no text, no answer.
- No new way to read data without signing in (S9, S-14).
- A terminal reaches neither Flow nor assignments (S9, ADR-0042); a solution must work within that.
- What the company keeps goes to models only without any egress (ADR-0102).
- Generic building blocks, not a special app: the help template is configuration.

## Considered options

For the terminal: (a) a longer idle limit while a recording dialog is open; (b) the recording counts as
activity, and the shell drops everything a person holds before the session ends.

For the manifest: (a) keep the route and hope for WebKit; (b) a manifest under a signed address; (c) a
manifest that is only its address written out, served without a session.

For help: (a) a free chat with a model over what the company keeps; (b) the existing question box over a
knowledge function of a connector, plus a way to keep a question in an app table; (c) the question goes
to a process of Flow.

## Decision outcome

**Terminal: option (b).** While the listening dialog records or recognizes, it reports activity at once
and every five seconds, so the idle timer and the keep-alive of the session go on as with typing. When the
dialog is closed, the normal limit applies again. Before "Switch person" (and the sign-out at the end of
the idle time) signs the person out, the shell sends a `papaia-studio:session-ending` event: the runner
stops reading aloud, ends the recording and answers the app's pending listen call with "cancelled", so a
text that comes back late is never handed to the app.

**Manifest: option (c), an amendment to ADR-0105.** `GET /gw/v1/home-screen-manifest` takes exactly the
five values that a manifest of ADR-0105 consists of (`app`, `slug`, `name`, `icon`, `color`) and answers
with the same document the control plane writes. It looks nothing up and needs no session, so WebKit
reads it like any browser. Each value is checked exactly as when the author saves it (canonical UUID,
slug pattern, name pattern up to 120 characters, the fixed lists of symbols and colours, every value
once, the address at most 1024 characters); anything else is `404`. The console links this address,
built from the app it already shows, without `crossorigin`. The authenticated route of ADR-0105 stays
for clients that use it.

Why no signature: the answer is a pure function of the address, so it tells a reader nothing the reader
did not write. A browser applies a manifest only when a page of papaia Studio links it, and those pages
link only the values of a published version; a made-up address with a foreign start address is ignored by the
browser, because start address and scope must be on the origin of the manifest.

**Help: option (b).** The question box (`ask`) gets an optional `unanswered: {table, column}`: an app
table and a `text` or `longtext` column of it. After an answer, or when there is none, the box offers to
pass the question on; only the person decides that, with a button. Pressing it inserts one row with the
question as it was asked (not what the field holds by then) and empties the box, so the next person sees
neither question nor answer. Both rule sets (TypeScript and Python, shared fixtures) check table and
column; the store permission names the table.

The template "Hilfe am Terminal" / "Help at the terminal" asks a wiki function (default
`wiki/answer_question`, the author picks another one) and keeps what it cannot answer in a table
`questions` with an assignment step "Answer is in the wiki". People who may assign hand a question to
somebody on their own device; that person sees it under "Questions for me" and in "My tasks", writes the
answer into the wiki and confirms it. Nothing goes to a process. "Questions for me" is shown only to
those who may read the questions, and `app.info` no longer reports `assign` in a kiosk session, where
every assignment is refused, so a terminal shows only the question box.

Not chosen: a chat over what the company keeps needs a model permission without egress (ADR-0102) and a
free text interface that block apps do not have; the question box over a connector function already
brings sources and the rights of the person asking. A process of Flow is closed at a terminal by design.

### Consequences

- Good: a person can speak as long as needed at a terminal, and nothing outlives the switch to the next
  person.
- Good: an app on an iPhone home screen gets its name, symbol and colour, without a new readable route.
- Good: questions without an answer are kept and assigned with means that exist; the template is only
  configuration.
- Bad: at a terminal a table grant to "everybody the app is shared with" does not count (ADR-0093); the
  questions table needs a grant for a group with `insert`. The template guide says so.
- Bad: the class of the questions table must be at least that of the connector it asks, because a
  question can repeat what the answer said. The template uses `internal`.
- Bad: nobody is told about a new question. It waits in "Assign questions" until somebody who may
  assign opens it; a notice to the responsible people, or a hand-over to a process from a personal
  device, is left for later.
- Neutral: whoever writes an address by hand gets back what they wrote, as a manifest. Nothing else.

### Confirmation

- Gateway: `test_home_screen.py` (the manifest is its address written out; every broken rule is `404`;
  values given twice are `404`), `test_console_frame.py` (a kiosk session may record in the shell, a
  signed-out terminal may not), `test_store_grants.py` (at a terminal a group grant admits the insert,
  assignments stay closed, and `app.info` does not offer `assign`).
- Console: `listen.test.tsx` ("at a shared terminal": speaking keeps the session, a switch drops the
  recording, a late text never reaches the app), `release02User.test.tsx` (the event comes before the
  sign-out), `homeScreen.test.tsx`.
- Blocks and core: `knowledge.test.ts` (only the question, only on the press, the box empties; the
  template validates and derives), fixtures `87-ask-unanswered` and `88-invalid-ask-unanswered`.
- Phone suite (`tests/e2e/phone`, Chromium and WebKit): the linked manifest is read without a session;
  every screen of the driver orders template fits a phone of 320 px and 390 px.

## More information

- Revisit the manifest route if a manifest ever has to carry something that is not in its address.
- A test on a real iPhone (Safari, "Add to Home Screen") is still open; the WebKit project of Playwright
  covers reading the manifest, not the home screen itself.
