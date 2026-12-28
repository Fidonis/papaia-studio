# Showing an app on a screen

*German version: [de/anzeige.md](de/anzeige.md).*

For people who put figures on a screen in a hall, an office or a meeting room, and for the
administrators who run that screen. The decision behind it is
[ADR-0089](../adr/0089-display-apps-only-show.md).

## Two different things

| | Display app | Display view |
|---|---|---|
| What it is | A property of the app: the section `display` in `app.screens.json` | A way to open any app: **Show on screen** above the app, or the address `/a/<short name>?view=display` |
| What it promises | The app contains nothing that writes, sends, exports, records or asks a model | Nothing beyond the look: the console's frame is hidden |
| Use it for | Screens nobody watches over | A presentation, or a display app on its screen |

Put only **display apps** on a screen that stands unattended. An ordinary app keeps its buttons in
the display view, and they work with the rights of the person who signed in.

**Figures you record yourselves** need an ordinary app: a display app takes no input, so a table of its own
would stay empty. The builder creates such an app with a page for entries when you start with *Display* and choose
your own table. Enter the figures at a workplace and open the same app on the screen with **Show on
screen**. On a screen nobody watches over, sign in with an account that may only read the entries.

## What a display app shows

![Display app in the display view](../screenshots/en/app-display-dark-desktop.png)

- Key figures, charts, tables, status lists, documents and texts in large type.
- The time of the data ("as of"). The app reads its data again every 5 minutes, or as often as the
  app's author chose (30 seconds to 1 hour).
- One screen after the other when the author chose a time per screen (10 seconds to 10 minutes).
  Rotation can be paused by button; the arrow keys change the screen. For people whose device asks
  for reduced motion it does not start by itself.

When not all data can be read again, the app says "These figures are not up to date" with the time of
the last complete data and keeps trying. The bar above it says when there is no connection or the
platform does not answer. When a display cannot be opened because the platform does not answer, it
tries again every 30 seconds. A new version of the app appears after the page is loaded again. When
the session has ended, the screen asks to sign in and no longer shows
the figures.

## Set up the screen

1. Decide **who signs in**. The screen shows data with the rights of that person, to everyone who
   passes by. Use an account that may read only what may hang on that wall, not the account of a
   manager.
2. Check the **data class** of the app. `internal` figures belong in rooms only employees enter;
   data about people does not belong on a screen in passing.
3. Sign in on the device, open the app, choose **Show on screen** and then **Full screen**. Keep the
   address as a bookmark. The browser keeps the screen on where it can; "The screen may turn off"
   means that you have to switch off the device's energy saving yourself.
4. Lock the device in the operating system's kiosk or assigned-access mode, so that nobody can
   leave the app and use the session for something else. **Exit display** is always reachable; that
   is intended, and the platform does not lock the device.

**Sessions end** as everywhere else in Studio: a screen is not exempt from the longest session time.
Plan who signs in again. Studio has no permanent sign-in for screens. The idle timeout does not apply
while the display view is open: nobody touches a screen. The longest session time is 8 hours unless the operator sets
another (`PAPAIA_STUDIO_SESSION_TTL`, at most 7 days, for everyone).

A device registered as a **kiosk terminal** ([kiosk.md](kiosk.md)) has no display view and signs
people out after a short time without input. Do not register a screen nobody touches as a kiosk
terminal.

## What the platform cannot do

- It cannot see who stands in front of the screen, or stop anyone from photographing it.
- It cannot lock the browser or the operating system.
- A display app over its own tables still carries the ordinary permission for these tables in its
  manifest, because the manifest has no read-only form of it. The app itself contains no part that
  writes; who may write at all is decided by the rights of the table.
