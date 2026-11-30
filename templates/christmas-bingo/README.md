# Template: christmas-bingo

Bingo for the company Christmas party. The host draws numbers on the laptop
at the projector, everyone else plays on their phone. It shows what a small
app on papaia Studio can do without any company data: shared state in the
app store (read and write from many devices at once), a phone view and a
big-screen view in one bundle, fair random draws, and privacy by design.

| | |
|---|---|
| Permissions | `store:rounds`, `store:players`, `store:draws`, `store:claims` |
| Store | four tables, class `internal`, no personal columns |
| Retention | 30 days (`metadata.retention_days`); the host can delete a round at once |
| Risk tier as shipped | G, private reach (T once shared with a team) |
| SDK calls | `user.me` (locale only), `app.info`, `store.query/insert/update/delete`, `ui.setTitle`, `ui.navigate` |

## How it plays

- **Host (Spielleitung).** *Start a new round* creates a round with a
  festive name (“Zimtstern 17”) and a six-digit host code, shown once and
  masked until revealed. The projector view shows the current number as a
  big ball, the last five numbers, the board of all 75 numbers (B 1–15,
  I 16–30, N 31–45, G 46–60, O 61–75) and the bingo calls. *New round* ends
  the round and offers every player a one-tap button to join the next one.
- **Players (Mitspielende).** Pick the round, a nickname and a symbol, get a
  5×5 card with a free star in the centre. Drawn numbers get a gold ring and
  are marked automatically (switchable: tap to mark by hand). The *Bingo!*
  button lights up only when a row, a column or a diagonal is complete with
  drawn numbers.
- **Calls.** The host sees each call with a verdict computed from the
  recorded draws (“Valid: row 3, complete since number 29”), confirms or
  rejects it, and a celebration appears on the projector and on the
  winner's phone.

Every device polls the store (players every 3 s, the host every 2.5 s, with
jitter; paused while the tab is hidden; backing off on `rate_limited`). A
hundred phones stay well below the gateway's per-app rate limit.

## Fairness

- Draws use `crypto.getRandomValues` with rejection sampling (no modulo
  bias), uniformly among the numbers not drawn yet.
- Each draw is recorded with a sequence number before it is shown; every
  screen derives the same order from the store. Duplicate or out-of-range
  rows are ignored (`normaliseDraws`).
- A card is derived from a random 128-bit seed stored with the player row
  (`cardFromSeed`, xoshiro128\*\* after a splitmix32 scramble), so the host
  re-creates every card exactly and checks a call against the draws.

The rules live in `bingo.js` without DOM or SDK and are unit tested in
`tests/e2e/templates.unit.spec.ts` (cards, lines, claims, no repeats,
uniformity, no modulo bias).

## Privacy

- The tables hold a self-chosen nickname, one of twelve festive symbols, a
  random card seed and the game state. No real name, e-mail address or user
  id is written. The app calls `user.me` only for the language and never
  reads the display name.
- The platform keeps the creator's pseudonym in a system column
  (`_created_by`) for retention and erasure; the app cannot read it.
- The host code is stored only as a SHA-256 hash with the round id.
- Rounds and everything in them expire after 30 days; *Delete round* removes
  a round with its cards, draws and calls immediately.
- No connector, no data view, no language model, no photos, no export.

The nickname hint asks for “no real names”. If your organisation expects
real names, mark `players.nickname` as `personal: true` in the manifest; the
check pipeline then raises the risk tier and the data sheet asks the right
questions.

**The host code is a convenience, not access control.** The app store has
no per-row rights: everyone who can open the app can write rows of its
tables through the SDK. That is fine for a party game among colleagues; do
not reuse this pattern for anything with stakes.

## Demo script for the party

Before the party (5 minutes):

1. In the console, *New app* (*Neue App*), pick the template *Christmas
   bingo* (*Weihnachts-Bingo*), slug for example `weihnachts-bingo`.
   Publish it and widen the reach to the team or department that
   celebrates (the reviewer sees four store tables, no personal columns,
   tier G, T once shared).
2. Make a QR code for the app link, `https://<console>/a/weihnachts-bingo`,
   with the QR tool you trust, and put it on the welcome slide or the
   tables.

At the party:

1. On the projector laptop, open the app, press **Neue Runde starten**.
   Reveal the host code only while the projector is muted, note it, then
   press *Notiert*. (The browser's own full-screen mode, F11, gives the
   cleanest picture; apps cannot request full screen themselves.)
2. Ask everyone to scan the QR code, pick the round shown on the projector
   (“Runde Zimtstern 17”), choose a nickname and a symbol, and press
   **Karte holen**. The player count on the projector goes up.
3. Press **Nächste Zahl ziehen** (keyboard focus stays on the button, so the
   space bar works too). Call out the number; phones mark it automatically.
4. When a phone shows the glowing **Bingo!** button and the player presses
   it, the call appears on the projector with its verdict. Press
   **Bestätigen**: Bingo celebration on both screens.
5. **Neue Runde** for the next game; players join with one tap.
6. At the end, **Runde löschen** removes the round at once (otherwise it
   expires after 30 days).

If the projector laptop reloads: open the app, *Als Spielleitung
fortsetzen*, pick the round, enter the host code. A player who left by
mistake finds *Zurück zu meiner Karte* on the start page (same browser tab).

## Deep links

`/a/<slug>/round/<id>` preselects a round (a join link), `/round/<id>/card/<player>`
is a player's card and survives a reload, `/round/<id>/host` opens the
*continue as host* form.

## Adapting

- Other games: `bingo.js` is the place for rules; a 90-ball variant needs a
  different `cardFromSeed`, `LINES` and board.
- Prizes per line type: store the verdict's `lines` in `claims.line`
  (already written on confirmation) and show them in the winners list.
- Teams instead of people: add a `team` column to `players` and group the
  winners.
