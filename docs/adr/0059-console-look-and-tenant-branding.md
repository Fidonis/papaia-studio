---
status: accepted
date: 2026-11-18
decision-makers: papaia Studio maintainers
consulted: ADR-0024 (console design system and shell), ADR-0027 (administration console pages), ADR-0030 (four eyes for configuration changes), ADR-0042 (kiosk terminals), papaia manager branding settings
informed: console, control-plane and gateway maintainers
---

# Console look of the Fidonis website and tenant branding

## Context and problem statement

The console looked like a generic chat product: a cool grey page, a filled navy pill for the
active navigation row, sparkle icons on the main actions and a centred composer on the builder
start page. papaia Studio is a Fidonis product and should look like the Fidonis website and the
other papaia apps. Organisations that run it also ask to show their own name, logo and colour, as
the papaia manager already allows. ADR-0027 deferred branding because the tenant settings had no
fields for it.

## Decision

1. **The website's look, at token level.** A white page with warm paper panels (`#f6f5f0`,
   `#efeee7`) and warm hairlines (`#e4e2d8`), ink text, gold as the action colour and the Fidonis
   blue for focus. Manrope 800 with tight tracking for display headings, IBM Plex Sans for text,
   and IBM Plex Mono (vendored, latin 400/500) for eyebrows, group labels, kickers and tags.
   Shared classes `eyebrow`, `kicker`, `icon-tile` and `highlight` carry the patterns; primary
   calls to action get a trailing arrow (`Button arrow`). A faint gold and blue glow, drawn with
   CSS gradients, appears only behind start-page heroes.
2. **Gold that meets AA.** The website's gold `#a87820` carries white text at 3.9:1, so primary
   fills use `#94691c` (4.9:1) and gold text uses the website's `#89621a`. Dark mode is the
   papaia manager's `fidonis-dark` (owner decision, replacing a first warm variant): cool
   graphite surfaces, the manager's blue as the filled action colour with white text, its
   light blue for links, focus and the active row, and gold only as a highlight (heading word,
   eyebrow rule, the mark's gold tile). The theme switch is the manager's sidebar row, stored
   under the manager's key `papaia-theme`. `test/contrast.test.ts` checks every pair.
3. **Branding is a control-plane resource of its own** (`tenant_branding`, one row per tenant),
   not part of `TenantSettings`: it carries a binary logo and is presentation only, so it never
   bumps the policy version. Once approved, a change is trailed as `branding.changed` with the
   action, the change id and the changed fields (never the texts).
   - `GET /api/v1/branding` (every signed-in person) returns the effective name, tagline,
     accent, accent fill and text colour and a logo URL that contains the content hash.
   - `GET /api/v1/branding/logo` serves the logo with its detected type,
     `X-Content-Type-Options: nosniff` and, for SVG, the policy
     `default-src 'none'; style-src 'unsafe-inline'; sandbox`. The gateway now passes an
     upstream `Content-Security-Policy` through.
   - `GET/PUT /api/v1/admin/branding`, `PUT/DELETE /api/v1/admin/branding/logo`,
     `POST /api/v1/admin/branding:reset` and `GET /api/v1/admin/branding/pending-logo` are for
     platform administrators. `PUT` carries the version it is based on and answers 409 when it
     is stale.
   - Kiosk terminals (ADR-0042) show the branding too: the gateway's kiosk allowlist admits
     `GET /api/v1/branding` and `GET /api/v1/branding/logo`, read-only. The administration
     routes stay closed to a kiosk session. The signed-in kiosk start page shows the name,
     tagline and logo and applies the accent; the signed-out page has no session and keeps
     the product defaults.
4. **The same rules as the papaia manager.** Name at most 40 characters (blank: product name),
   tagline at most 60 (`null`: default line, empty: hidden), logo at most 512 KiB, PNG, JPEG,
   WebP or SVG detected from the leading bytes; an SVG with scripts, foreign objects, event
   handlers, `javascript:` URLs, entity declarations or frames is refused. The console shows a
   logo only through `<img>`.
5. **Accent colours.** Presets "Fidonis gold" (default) and "Fidonis blue" are token blocks in
   `tokens.css` (`data-accent="blue"`), checked by the contrast test. A custom colour must carry
   white or ink text at 4.5:1; server and form both refuse it otherwise and pick the better text
   colour. In the dark theme both presets fill actions with the manager's blue (gold keeps the
   gold highlight, blue a blue one); a custom colour is lightened until it stands out from the
   graphite page and raised surfaces and still carries AA text. The console derives hover,
   text, tint and highlight roles per theme from it
   (`lib/brandColor.ts`) and sets them on `<html>` through the CSSOM, never as a style attribute
   in markup, so the shell CSP keeps `style-src 'self'`.
6. **Four eyes for every branding change** (owner decision, ADR-0030). The branding is what
   every person and terminal sees, so a single administrator must not be able to change it
   alone. Saving name, tagline and colour, uploading or removing the logo and resetting only
   *propose*: the route answers 202 with the waiting change, or 200 when nothing would change.
   The proposal is a `ConfigChange` of the collection `branding` (name `console`) with a
   unified diff of the settings, exactly like a weakening `TenantSettings` change, so it shows
   up in the configuration change list as well. A second platform administrator approves or
   rejects it with `POST /api/v1/config-changes/{id}:approve|reject` (approval needs a
   step-up sign-in); the proposer can do neither (`four_eyes_required`, compared by person,
   not only by account). A newer proposal supersedes the waiting one. A proposed logo is not
   copied into the change document: it waits in `tenant_branding.pending_logo` and the change
   carries its SHA-256; approval moves it into place only when the hash still matches, and a
   rejection or a newer proposal discards it. The trail has `config.proposed`,
   `config.approved` / `config.rejected` and, on approval, `branding.changed`. The appearance
   tab shows the waiting change with its proposer, time, a preview of the result and the
   diff, and "Approve" / "Reject" for every platform administrator but the proposer.

## Consequences

- Good: the console reads as a Fidonis product, in light and dark mode, and stays AA.
- Good: an organisation can put its own name, logo and colour on the console without a
  rebuild; a broken or unsafe logo cannot run script in the console's origin.
- Neutral: the logo lives in the database (small, rarely read, cached by URL).
- Good: no single administrator can rebrand the console; who proposed and who approved is on
  the trail.
- Neutral: kiosk terminals read the effective branding (name, tagline, colour, logo); that is
  no more than a person standing at the terminal sees anyway.
- Bad: an organisation with a single platform administrator cannot change its branding until
  a second one is appointed.
- Bad: a custom colour changes the look of buttons for everyone; the preview in the form is
  the only guard against a poor (but readable) choice.
