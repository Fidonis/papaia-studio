---
status: accepted
date: 2026-12-25
decision-makers: papaia Studio maintainers
consulted: ADR-0003 (sandboxed iframe bridge), ADR-0042 and ADR-0057 (device features and offline queue in the shell), ADR-0063 (app users on phones), ADR-0084 (console frame from the gateway), ADR-0089 (display view)
informed: console, blocks, gateway and control-plane maintainers, operators through the CHANGELOG
---

# Apps on the home screen, and block apps made for phones

> Amended by [ADR-0115](0115-voice-and-help-at-a-shared-terminal-and-a-manifest-by-address.md): the
> console links a manifest read from its address, without a session, because WebKit reads manifests
> without cookies. The route described below stays.
>
> Amended on 2026-12-30 ([amendment](#amendment-2026-12-30-the-phone-itself)): the phone view asks for
> `viewport-fit=cover`, the document names the app for Chromium and colours the status bar, and signing
> out empties the caches of the console origin.

## Context and problem statement

People use apps of Studio on phones: drivers record orders, somebody photographs a delivery note.
They look for the app under its name on the home screen, not for a platform with a catalog. Until
now only the console had a web app manifest, and since the gateway renders the documents (ADR-0084)
no document has named it any more, so on a phone nothing could be installed under its own name.

An open app was also hard to use on a phone. The runner was as high as the window but stood below the
page header of the frame, so the page and the app scrolled one inside the other. The screens of a
block app wrapped into several rows at the top, and tables had to be moved sideways.

## Decision drivers

- Sign-in, rights, kill switch, frame bar and sandbox stay as they are.
- A manifest must not tell anybody that an app exists who may not open it.
- Several apps of one origin have to be separate apps for the device.
- What an author chooses must not look like another product or the platform.
- No promise that a browser or a device does not keep.

## Considered options

For the manifest:

1. **One web app manifest per app, read with the person's session, linked by the console after the launch.**
2. The gateway links the manifest in the document it renders for `/a/<slug>`.
3. One manifest of the console with shortcuts to the apps.
4. An own origin per app.

For the symbol:

1. **A fixed list of symbols and colours, drawn by the gateway.**
2. An image the author uploads.

## Decision outcome

### One web app manifest per app

`GET /api/v1/apps/{app}/manifest.webmanifest` answers `application/manifest+json` from the current
release. It makes the same decision as the launch: a hidden, unreleased or unknown app is the same
`404`, without a session it is `401`, and a kiosk session does not reach the route. Reading it is no
use of the app and does not touch "recently used".

| Member | Value | Reason |
|---|---|---|
| `id` | `/run/<app id>` | the app stays the same app when its slug changes |
| `start_url`, `scope` | `/a/<slug>/` | the slash keeps `/a/orders/` apart from `/a/orders-stock/`: a scope is compared as the beginning of an address |
| `display` | `standalone` | |
| `name`, `short_name` | the author's choice, else the app's name | |
| `icons` | 192 and 512 px, `any` and `maskable` | what Chromium asks for |

The console sets the link after the launch has answered, together with `apple-touch-icon` and the
title for Apple's devices, and takes them back when the app is left. The link carries
`crossorigin="use-credentials"`: browsers read a manifest without cookies otherwise, also from their
own origin, and the route would answer `401`. The server puts nothing into the document, so a
document never names an app before the right to open it was checked.

The console itself links no manifest. A manifest with the scope `/` would cover every app, and
Chromium does not offer to install an app that lies inside the scope of an installed one. The file
`/manifest.webmanifest` stays for devices that already have it.

### Name, symbol and colour

`spec.home_screen` in the app manifest holds `name` (at most 30 characters, one line, no control or
direction characters), `icon` (24 symbols of Lucide) and `color` (eight, white on each reaches
4.5:1). All are optional. The change is appearance and needs no review, like the app's name.

The gateway draws the pictures: `/gw/v1/home-screen-icons/<symbol>-<colour>-<side>.png`. The address
names no app and needs no session, because devices read the pictures without one. The pictures lie in
the package as palette images, and colouring one writes another palette, so no imaging library is
needed. One picture serves every shape, because the symbol stays inside the safe zone of maskable icons.

### Installing

The frame bar offers "Add to start screen" on phones and "On the phone" with a QR code on computers;
the builder has the same code next to its preview. (The texts say "start screen", because the glossary
keeps "home" out of them; iPhones call the entry "Add to Home Screen", so the steps describe its symbol.)
The dialog uses the browser's own offer (`beforeinstallprompt`) where there is one. Otherwise it
describes the browser's menu, on iPhones the share menu, and inside other apps (chat, mail) it says
that it does not work there. The way is judged by the browser's name, because no browser says whether
it can add to the home screen. Shared
terminals, Flow tasks and stopped apps get no offer.

Every dialog says that the app needs a connection. Bundles stay uncached (ADR-0057).

### The page on a phone

Up to 40 rem an open app takes the whole page: the header of the kit's frame is hidden while the app
is open, its notices and the frame bar stay, and the bar then carries the page's heading. The shell keeps
clear of notch and home indicator with `env(safe-area-inset-*)`, because the app's document in its
frame cannot read these insets.

### Block apps on phones

All of it follows the width of the app's root (container queries), so the phone preview of the builder shows it too.

- **Navigation:** a bar at the lower edge with at most five places. With more than five screens four
  stay and "More" lists the others. It is the same list in the document at every width. A label breaks
  between words; a word is hyphenated only when it is wider than its place.
  Notices of the shell, such as the receipt of a confirmed action, stand below the frame bar, not over the navigation.
- **Refresh:** one line with a symbol, the age of the figures and a button behind which the automatic
  refresh is. A screen without figures, such as an entry form, has no such line. Wider screens keep the words.
- **Tables:** each row is a card with the label of the column in front of each value; a list replaces
  the headings for sorting. The table keeps its roles in the document.
- **Fields** have type of at least 16 px, in the shell as well, because Safari zooms into smaller ones.
- **Targets** are at least 44 px high with a coarse pointer.

An app gets this with its next version, because the block runtime is part of the bundle.

### Consequences

- Good, because an app is found under its own name and opens directly.
- Good, because the name of an app reaches nobody who may not open it.
- Bad, because an iPhone keeps the sign-in of a home screen app apart from Safari: people sign in once more there.
- Bad, because Chrome on Android has the installed package built by a server of its maker. Its
  documentation does not list what is sent; count on the contents of the manifest (name, address,
  colours, pictures). Data of the app are not part of it.
- Bad, because somebody who installed the console earlier gets no offer for single apps, only the browser's menu.
- Neutral, because a changed name or symbol reaches an installed app when the browser decides so; iPhones keep the old one.
- Neutral, because leaving the app (catalog, sign-in at the identity provider) leaves its scope: browsers show a small bar there.

### Confirmation

- `test_runner_status.py`: content, defaults, equal answers for hidden and unknown apps, no use noted.
- `test_home_screen.py`: every symbol and size, safe zone, contrast, closed list of names, kiosk.
- `packages/blocks/test/phone.test.ts`, `apps/console/test/runner/homeScreen.test.tsx`.
- `tests/e2e/phone/phone.spec.ts`: phone profiles of Chromium and WebKit, German and English, with axe.
- `tests/e2e/phone/install.spec.ts`: Chromium's own judgement that two apps of one origin are
  installable as separate apps, and that it gets no manifest without the session.
- Only a real device shows the entry on the home screen, the start from it, the sign-in inside an
  installed app, the insets, and the camera of the phone.

## Pros and cons of the other options

- **Link in the rendered document:** only the first document is the server's; moving on inside the
  console would need the client-side link anyway, so there would be two sources.
- **Shortcuts of one manifest:** no own name and symbol on the home screen, and not on iPhones.
- **Own origin per app:** the clean separation browsers recommend, but a certificate and a name per
  app, and a session per app.
- **Uploaded image:** can copy the mark of a bank or of the platform, needs decoding and checking of
  foreign files, and a review.

## More information

- [Building multiple PWAs on the same domain](https://web.dev/articles/building-multiple-pwas-on-the-same-domain) (nested scopes, missing prompts)
- [App identity with `id`](https://developer.chrome.com/docs/capabilities/pwa-manifest-id), [install criteria](https://web.dev/articles/install-criteria)
- [Web app manifests and credentials](https://developer.mozilla.org/en-US/docs/Web/Progressive_web_apps/Manifest)
- [Android architecture of Chromium's web apps](https://chromium.googlesource.com/chromium/src/+/main/components/webapps/docs/android_architecture.md) (server that builds the package)
- WebKit: [manifest icons and `apple-touch-icon`](https://webkit.org/blog/12445/new-webkit-features-in-safari-15-4/), [`id`](https://webkit.org/blog/13878/web-push-for-web-apps-on-ios-and-ipados/), [every site as a web app since iOS 26](https://webkit.org/blog/17333/webkit-features-in-safari-26-0/)

## Amendment 2026-12-30: the phone itself

A review of what an iPhone and an Android phone read showed four gaps between this record and a device:

1. **Insets were zero.** The documents of the kit frame carry `width=device-width, initial-scale=1`
   without `viewport-fit=cover`; only the development page had it. Without it a browser reports every
   `env(safe-area-inset-*)` as zero, so the padding of the phone view did nothing. The shell now adds
   `viewport-fit=cover` to the viewport while the phone view is shown, and puts the value back
   afterwards. It is not set on other pages: the kit's header has no insets of its own, and without the
   value the browser keeps those pages clear of the notch itself. WebKit applies a changed viewport.
2. **Head of the document.** Next to `apple-mobile-web-app-capable` and the title, the console now sets
   `mobile-web-app-capable` (the name Chromium reads), `apple-mobile-web-app-status-bar-style` `default`
   (an opaque bar: the page begins below it, so no top inset is needed) and `theme-color` in the ground
   colour of the app's symbol, the same value as `theme_color` of the manifest. The console keeps its own
   copy of the eight colours; `test_home_screen.py` keeps it equal to the core's list. All of it is taken
   back when the app is left, like the manifest link.
3. **Leaving the scope offline.** "Try again" on the offline page went to `/catalog`, outside the scope
   `/a/<slug>/`, so an installed app showed the browser's bar. The link is now empty: the browser loads the
   address the worker answered for. The page stays without script.
4. **Signing out.** Only the offline queue was emptied. The frame's sign-out and "Switch person" now also
   empty the Cache Storage of the console origin and the builder's place in the submit dialog
   (`submit.resume`), then ask the service worker to keep its offline page again. Both sign-out routes
   answer with `Clear-Site-Data: "cache"`. `"storage"` is not used: it would remove the conveniences of
   the browser and the queue's key in the middle of the console's own clean-up. The offline guide lists
   everything that stays on a device.

The way back after an ended session was already right: a document of `/a/<slug>/` without a session goes
through sign-in with `return_to` of the same address, slash included, and the console's sign-in screen
uses the same address and the same window. No link of the sign-in opens a new window.

The menu entry is now "Als App auf dem Handy speichern" / "Save as an app on the phone" on every width.
The steps still describe the symbol of the iPhone's entry rather than quoting its name, because the
glossary keeps "Home" out of the texts.

Still open, only a real device can show it: that WebKit applies the changed viewport inside an app opened
from the home screen, the sign-in at the identity provider inside that window (WebKit shows other origins
there with a small bar and returns to the app at `return_to`), the colour of the status bar, and the
install prompt of Chrome on an Android phone.

Confirmation: `homeScreen.test.tsx` (head and viewport), `runnerDevice.test.tsx` (sign-out empties the
caches), `offlineHints.test.tsx` (the retry link, the worker's precache message),
`test_console_frame.py` (the way back into the scope), `test_auth.py` and `test_console_forms.py`
(`Clear-Site-Data`), `test_home_screen.py` (colours), and `tests/e2e/phone/phone.spec.ts` in Chromium and
WebKit (the open app asks for the whole screen and names itself).
