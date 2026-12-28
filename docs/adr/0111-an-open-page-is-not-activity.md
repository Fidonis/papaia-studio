---
status: accepted
date: 2026-12-26
decision-makers: papaia Studio maintainers
consulted: ADR-0036 (deprovisioning and revocation), ADR-0042 (kiosk devices), ADR-0067 (load shedding), ADR-0089 (display apps)
informed: console and gateway maintainers, operators, people who run displays and kiosk terminals
---

# An open page is not activity

## Context and problem statement

Every visible page of the console asks `GET /gw/v1/halt` about every ten seconds, for the notice of the
platform halt and, with an app open, whether that app was stopped. Each question renewed `last_seen` of
the session. A page that was merely open therefore never reached the idle timeout, although the
configuration promises one, and on a kiosk only the browser ended an idle session. Each question also
read the session from the database. What counts as use, and what may an open page cost?

## Decision drivers

- An unattended workplace is signed out after the idle timeout, enforced by the server.
- Whoever fills in a form for an hour without any request is not signed out.
- A display runs without a person until the longest session time (ADR-0089).
- A sign-out or revocation shows at once.
- Hundreds of open pages must not take capacity from the people who work.

## Considered options

1. The console marks reads nobody caused; the gateway does not count marked ones.
2. The gateway excludes a fixed list of routes.
3. The console ends the session itself after a time without input, as on a kiosk.

## Decision outcome

Option 1.

- **The mark.** The API client sends `X-Papaia-Studio-Background: 1` with every read while there was
  no use for 15 seconds. Use is input on the shell, input inside the app frame (the bridge reports it
  for kiosks already), coming back to the tab, and an open display view. The halt question follows
  every input within 11 seconds, so it also renews the session of somebody who only types.
- **The gateway** reads the session of a marked request as usual, with all its checks, but does not
  renew `last_seen`. The mark can only shorten a session. Writes and the calls of an app are never
  marked: an app that refreshes its data by itself still counts as use.
- **The halt question from memory.** For this route only, the gateway remembers a session for 30
  seconds. Sign-out, revocation, back-channel logout and the end of a kiosk device remove it at once on
  the replica that handles them; another replica answers its flags for at most 30 seconds more. The
  route returns no data of the person or the app.
- **One interval.** Pages, displays and kiosks ask every 9 to 11 seconds, drawn once per page so that
  pages do not ask in step. A shorter interval for displays would show a stop some seconds earlier and
  change nothing about its effect, which the gateway enforces within 2 seconds.

### Consequences

- Good, because the idle timeout holds for open pages, and on kiosks without the help of the browser.
- Good, because the database is asked for a third of the questions or fewer.
- Bad, because people who left a page open are now asked to sign in again, and what they typed into an
  app without saving is lost, as at the end of any session.
- Neutral, because an ordinary app that refreshes itself keeps the session, as every call of an app does.
- Neutral, because a console from before the update marks nothing and keeps the old behaviour until it is
  loaded again.

### Confirmation

`services/gateway/tests/test_presence.py`, `apps/console/test/inUse.test.tsx` and
`apps/console/test/runner/appStop.test.tsx`.

## Pros and cons of the other options

- Option 2 misses the lists that refresh by themselves, and a person who types without any request would be
  signed out while working.
- Option 3 trusts the browser with the timeout.
