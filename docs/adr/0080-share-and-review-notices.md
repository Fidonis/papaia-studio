---
status: accepted
date: 2026-11-23
decision-makers: platform product owner, papaia Studio maintainers
consulted: information security (group member lookup, RE-98), works council (no names in records)
informed: authors and recipients through the notices, auditors through the governance trail
---

# Notices of review results and shared apps

## Context and problem statement

Authors learned about a review result only in the console, and people an app was shared with
learned nothing (S-14 no. 5, 6; UXA-S02, UXB-S07). Notices must follow each person's preference
in the core (`prefs`, PLT-84), look like every other notice of the platform (PLT-78 with Ä-32),
never carry a rejection's reason, and a group's member list must never be stored (RE-98).

## Decision drivers

- The control plane has no network path to the relay, `prefs` or the assistant (ADR-0056).
- Group members may only be asked with a person token of `papaia-studio-gateway`, at most 50,
  and the list lives only in memory.
- One notice per person and event; nothing in a record names a person.

## Decision outcome

- When a review is decided the control plane queues one row per event in `studio_notices`:
  `review_result` for the person who requested the release, `app_shared` for the shares that took
  effect with an approval (named people and group ids; rows copied from the manifest reach are
  marked `from_manifest` and give no notice, because those people could open the app before).
  The payload never holds the reason or a member list.
- The gateway claims notices over `/internal/v1/studio-notices:claim`. Right after it proxied a
  review decision it claims that person's notices and looks group members up at
  `papaia-people` with the person's token exchanged for `papaia-people`; its background run
  (every `PAPAIA_STUDIO_NOTICE_MAIL_INTERVAL`) takes notices older than 120 s and without a token
  treats groups as "task entry only". More than 50 people, the whole organisation or no
  `PAPAIA_STUDIO_PEOPLE_URL` (until MN-16 passed): no channel notice, only the task entry.
- Preference: `GET /api/v1/preferences/{sub}` with `svc-studio-notify` (client credentials,
  audience `papaia-prefs`; the token endpoint must be https and on the gateway's token endpoint
  allowlist, like every other exchange), exactly the five fields, cached 300 s; anything else counts as no
  answer and the defaults apply (chat window, then mail). Quiet hours: named people are handed
  back with `not_before`; group members keep only the task entry.
- Channel: preferred, and at once the fallback when it fails. Mail: subject "Aufgabe: …", first
  line "Aus Studio", footer naming Studio and the way to "Benachrichtigungen", sender name the
  installation's name. Chat window: CloudEvents `studio.notification` at
  `assist-api /hooks/studio`, Standard Webhooks signature with Studio's own key.
- The gateway reports counts; the control plane writes one trail event
  (`studio.share.notified` or `studio.review.notified`) with the app, the version and the counts
  per channel, then empties the payload. A notice still open after five claims is given up with
  one such event (`given_up: true`, the named people counted as `failed`, no names).
- "App ansehen: <Titel>" in "Meine Aufgaben" is computed per request from the shares in force
  and the session for 14 days, until the person opens the app. Opening is recorded in
  `shared_app_views` only for a person who has that task (a share made by hand in the last 14 days
  admits them, not from the manifest); people who could open the app before leave no record. The
  periodic job `shared_app_views_purge` removes rows older than 14 days.
- "The whole organisation" is a flag in the review result; the gateway words it in the
  installation's language.

### Consequences

- Good: no member list and no reason is stored; the trail shows that and how a notice went out.
- Bad: mail needs the person's IdP-verified address, which the gateway knows only from the
  person's own sessions since it started (in memory, like assist-api); without one the fallback
  channel is used. A durable address source is a plan decision. Amended for several gateways: an
  address not in memory is read from the person's running session in the database, where it is
  already kept. Nothing further is stored, and it is gone when the session ends.
- Bad: the kit vendored at the time had no mail renderer; the text follows the kit template's structure and moves to
  `papaia_kit.ui.mail` with the kit adoption.
- Neutral: the "fallback after N minutes unless opened" step of the assistant is not repeated;
  Studio sends one notice and the task entry stays.
