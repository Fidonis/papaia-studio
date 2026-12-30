# Kiosk and shift-terminal mode

Shared terminals in production and warehouses have one hard requirement: **the next person must
never work under the previous person's name**. Release 0.2 adds a kiosk mode for registered
devices (contract §5 S9, [ADR-0042](../adr/0042-device-features-through-the-shell.md)). The
template [`shift-checklist`](../../templates/shift-checklist/) is built for it.

## What changes on a kiosk device

| | Personal device | Registered kiosk device |
|---|---|---|
| Sign-in | Normal single sign-on | Always a fresh sign-in (`prompt=login`, `max_age=0`), optionally badge, NFC or smart card through the identity provider |
| Session | 8 hours, 1 hour idle | The device's limits: idle 30 s to the preset's `kiosk_max_idle_seconds` (default 300 s, never more than 600 s), at most 5–720 minutes |
| End of session | Sign-out | "Switch person" button, idle countdown (20 s warning), server-side idle timeout; the identity provider session is ended too. Taps and key presses inside an app count as activity (see below) |
| Apps | Catalog by reach | Only the apps allowed for the device |
| Export, mail, copy, external links | As the app's permissions allow | Refused (`kiosk_not_allowed`); export only if the device allows it |
| Offline queue | Allowed for declared tables | Refused on kiosk devices |

The server enforces all of this; the kiosk start page only makes it visible.

## Set up a device (administrator)

1. **Administration → Kiosk devices → Add device.** Name ("Hall B terminal 2"), location, allowed
   apps (search by name and pick them; at most 50, apps without a release are marked), idle
   seconds (30–600; the active rule set may allow less), maximum session minutes, export allowed
   (default no).
2. **Create an enrolment code.** Shown once, valid for 10 minutes (`XXXX-XXXX`).
3. On the terminal, open `https://<shell>/kiosk/enrol` in the browser that will be used, enter the
   code. The device receives a long-lived, HttpOnly device cookie; the platform stores only a hash
   of its secret.
4. Set the browser's start page to `https://<shell>/kiosk`. Signed out, it shows the device's name
   and location, so people know which terminal they stand at; only the enrolled browser learns
   them (`GET /gw/v1/kiosk/device` answers 404 to everyone else). Lock the browser in the operating
   system's kiosk or assigned-access mode (one app, no address bar, no other profiles).
5. Test: sign in, use an app, press "Switch person", sign in as someone else: nothing of the first
   person is visible (no form state, no history, no catalog).

Revoking a device (**Revoke**) deletes its sessions within one poll cycle (about 2 seconds) and
invalidates the cookie.

## Identity provider: badges and cards

The platform never reads badge data. Badge, NFC or smart-card sign-in is configured in the identity
provider, and the gateway asks for it with `acr_values` when `PAPAIA_STUDIO_KIOSK_ACR_VALUES` is
set. In Keycloak, for example:

- WebAuthn (security keys or NFC cards that act as FIDO2 authenticators) as a step in a browser
  flow bound to an ACR level, or
- X.509 client certificates on smart cards (Keycloak's X.509 browser authenticator), or
- an authenticator plug-in of the badge system's vendor.

Map the flow to an ACR value (for example `kiosk-badge`) and set
`PAPAIA_STUDIO_KIOSK_ACR_VALUES=kiosk-badge`. Without it, people sign in with user name and
password (and their second factor) at the terminal.

An **identity project at the customer** is a precondition, not a platform feature: people without a
personal account cannot use kiosk mode. Say so early in a pilot.

## Idle time and input inside apps

Apps run in a sandboxed frame whose input events never reach the console. So that a person filling
in a checklist is not signed out while working, the platform prelude of every app reports that
input happened (a tap, key press, touch or scroll; never what it was) at most every five seconds
over the app's bridge channel; every request the app makes counts as well. The console restarts
the idle timer on it. While the 20-second warning is shown, only "Continue" dismisses it. The
signal itself never reaches the gateway. Because the server ends an idle kiosk session on its own
(it counts authenticated requests, except those an open page sends by itself), the console then reads the session once, at most every third
of the idle time (and at least 10 seconds apart), so a person who works without any app call is
not signed out by the server either.

## Building apps for terminals

- Large targets (the console's kiosk controls are 56 px high; the template uses at least 48 px),
  high contrast, short texts.
- Do not keep state across people: clear forms after submit, do not show "last entered by". The
  session ends, but what an app keeps on screen until then is the app's responsibility.
- Do not rely on export, copy or links; they are refused in kiosk sessions.
- Record shifts, machines and tasks rather than persons where the purpose allows it; that keeps
  the app out of performance monitoring (works-council category `allowed`).

## Screens nobody touches

Kiosk mode signs people out after a short time without input and has no display view. For a screen
that only shows figures use a display app on a device that is not registered as a kiosk:
[display.md](display.md).

Voice input works on kiosk devices when the app has the permission for it. While a person records or
the recording is being turned into text, the terminal counts that as activity, so nobody is signed
out in mid-sentence. "Switch person" and the end of the idle time first stop the recording, the
recognition and anything read aloud; a text that comes back afterwards is dropped and never reaches
the next person ([ADR-0115](../adr/0115-voice-and-help-at-a-shared-terminal-and-a-manifest-by-address.md)).

## Help at the terminal

The template **Help at the terminal** answers questions from the wiki, with the pages the answer is
taken from. A question it cannot answer, the person passes on with a button; only the question is
kept, and the box is empty again for the next person. People who may assign hand the question to
somebody on their own device, who writes the answer into the wiki. For a terminal:

- give a **group** the right to add questions to the table "Questions passed on"; a grant to
  everybody the app is shared with does not count at a terminal;
- add the app to the device's apps;
- the integration function the app asks (by default `wiki/answer_question`) must be released for the
  app, and the questions table must have at least the class of that integration.

Nothing of this goes to a process of papaia Flow: terminals cannot reach Flow. At a terminal the app
shows only the question box; "Questions for me" and "Assign questions" are for personal devices. A
terminal refuses every assignment, so the platform tells the app (`assignments: false` in
`app.info`) and the app leaves out every screen with assigned entries, whatever the terminal's group
may read in the table. An app built from the template before release 0.4 carries the older block
runtime: publish it again to get this behaviour.
Nobody is told about a new question yet: whoever assigns looks into "Assign questions".

## Limits

- Badge or NFC reading inside the platform is not planned; it belongs to the identity provider
  (deferred register).
- A person who walks away without "Switch person" stays signed in until the idle timeout; keep the
  idle time short on open terminals.
- The browser and operating system lock-down are the operator's job; the platform cannot stop
  someone from closing a browser that is not locked down.
