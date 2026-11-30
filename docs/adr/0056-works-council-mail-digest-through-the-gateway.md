---
status: accepted
date: 2026-11-16
decision-makers: papaia Studio maintainers
consulted: release 0.2 contract §4 M8 and §5 S12; ADR-0040, ADR-0043, ADR-0049, ADR-0054
informed: operators, works councils, contributors running the mail tests
---

# Works-council mail digest delivered by the gateway, and a TLS mail sink for tests

## Context and problem statement

M8 asks for an optional mail digest to works-council members (contract: "through
`PAPAIA_STUDIO_CP_SMTP_URL`"). ADR-0049 deferred it because the control plane has no mail
transport. Two further facts shape the decision:

- The control plane sits on the internal networks `backend` and `killlist` only. It holds the
  trail mapping key, the data encryption key and the pseudonym key; it never needed a path to
  the outside, and the Helm network policies reflect that. The gateway already has an SMTP
  transport with STARTTLS or implicit TLS, a secret reference for the password, a fixed sender
  and the `egress` network (S12, ADR-0043).
- The control plane does not know anyone's mail address. The gateway keeps the IdP's verified
  `email` and `locale` in the session and, by design, sends the address nowhere.

S12's full-stack run was also missing: the gateway requires TLS to the relay, and the test relay
(Mailpit, profile `dev`) had none.

## Decision drivers

- No new network path for the most sensitive component; one SMTP configuration, not two.
- Exactly one mail per member and period even with several control-plane and gateway replicas.
- Only what the works council may see; no personal data about employees; nothing an app chose.
- Mail addresses only of works-council members, only from the IdP, only while needed.
- The test exercises the production TLS path, not a relaxed one (as ADR-0054 did for MS SQL).

## Considered options

1. SMTP transport in the control plane (`PAPAIA_STUDIO_CP_SMTP_URL`), with the control plane
   joining the `egress` network and a new egress rule in the Helm network policy.
2. The control plane composes the mails into an outbox; the gateway claims them over the existing
   internal API (gateway credential, same direction as every other internal call) and submits
   them with its SMTP transport.
3. The control plane pushes mails to a new gateway endpoint: a second credential and a new call
   direction between the two services.

## Decision outcome

Chosen option 2.

- **Outbox.** Migration `0013_wc_digest` adds `wc_digest_subscriptions` (one row per member: the
  sealed address, IdP locale, chosen language, on/off, cadence `weekly`/`daily`, "mail me at once
  about new items with a deadline", the publication time up to which items were announced) and
  `wc_digest_mails` (composed mails with the sealed recipient address, unique per member and
  period key). The job `works_council_digest` runs under the existing job-leader advisory lock
  (C1) and inserts with `ON CONFLICT DO NOTHING` on `(tenant, member, period key)`; a weekly
  overview has the key `weekly:<ISO week>`, a daily one `daily:<date>`, an announcement
  `new:<newest publication time>`. Replicas therefore never compose a mail twice.
- **Delivery.** `POST /internal/v1/notice-mail:claim` hands out up to 20 mails and leases them
  for five minutes (`FOR UPDATE SKIP LOCKED`, so gateway replicas never take the same mail);
  `POST /internal/v1/notice-mail/{id}:result` records the outcome. A delivered mail loses its
  address and text at once and writes the trail event `wc.digest_sent`; a mail that failed five
  times is given up the same way. The gateway polls once a minute when
  `PAPAIA_STUDIO_NOTICE_MAIL_ENABLED=true`; the control plane composes only with
  `PAPAIA_STUDIO_CP_WC_DIGEST_ENABLED=true`. Delivery is at least once: a gateway that crashes
  between the relay's acceptance and the result call sends that mail again after the lease.
- **Addresses.** The gateway adds `ty_email` (only when the IdP marks it verified) and `ty_locale`
  to the principal assertion of shell requests under `/api/v1/works-council/`, never elsewhere.
  The control plane stores the address, sealed with the data encryption key, only for holders of
  `works_council` or `works_council_reader`, and only when they open the feed or the digest
  settings. When the tenant lists `internal_mail_domains`, an address outside them is not used.
  The job deletes the subscription of anyone who lost the role or was deactivated. "My data"
  is unchanged in this release (the subscription is listed as deferred).
- **Content.** Per item: app name, purpose category in words, status, deadline and days left, and
  the number of users of the app only when it is at least the k minimum
  (`PAPAIA_STUDIO_CP_METRICS_K_MIN`, default 5), otherwise "fewer than k". No objection reasons,
  no names of members or authors, no sources or classes; the mail links to the console feed
  (`PAPAIA_STUDIO_CP_CONSOLE_URL`, else the principal issuer, which is the public origin). The
  language is the member's choice, else the IdP locale, else the tenant's default. Plain text,
  `Auto-Submitted: auto-generated`, `X-Papaia-Studio-Notice: works-council-digest`.
- **Cadence.** Weekly from `PAPAIA_STUDIO_CP_WC_DIGEST_WEEKDAY` (ISO, default Monday) and
  `PAPAIA_STUDIO_CP_WC_DIGEST_HOUR` (UTC, default 7), or daily from that hour; overviews with
  nothing pending and nothing decided are not sent. Announcements of new items with an objection
  deadline go out at the next job tick. Each member can switch the mails off, choose the cadence
  and the language in the feed ("Mail reminder"); changes write `wc.digest_settings_changed`.
- **Test relay with TLS.** `deploy/compose/mailpit/make-test-cert.sh` creates a throw-away CA and
  one certificate for `mailpit`, `workflow-sink` and `localhost` like the MS SQL script of
  ADR-0054. The overlay
  `docker-compose.mail-test.yml` (`make mail-test-up`) gives Mailpit STARTTLS with that
  certificate (required, no plain-text submission), points the gateway at it with
  `PAPAIA_STUDIO_SMTP_CA_FILE`, switches app mail, notice mail and the digest on, shortens the
  job interval, and adds a small webhook stub (`workflow-sink`, HTTPS with the same CA) as a
  workflow target. The stub verifies the gateway token like the n8n example workflow and lists
  accepted deliveries on a published port, so in this overlay only it joins `testhost` besides
  Mailpit; the gateway trusts the test CA for webhooks through `SSL_CERT_FILE`, set in the
  overlay only. The base file's Mailpit stays as it was for the `dev` profile.
- **SDK.** `egress.send` was implemented in the gateway (S12) but missing from the SDK's method
  list, so the bridge refused it. The SDK now offers `studio.egress.send(channel, target,
  payload)`; the bridge checks target names and the plain-text mail payload before the gateway.
- The contract's `PAPAIA_STUDIO_CP_SMTP_URL` is replaced by the variables above; contract §4 M8
  is read with this ADR.

### Consequences

- Good, because the control plane keeps no route to the outside and SMTP is configured once.
- Good, because the mail sink test now covers STARTTLS with certificate validation, the label
  checks of app mail, RT-02 and the digest in a real stack.
- Bad, because a member receives mails only after opening the feed once (the address comes with
  a request), and only when the IdP marks the address as verified. The settings panel says so.
- Bad, because two switches must agree; the console hides the digest panel while the control
  plane's switch is off, and mails composed without a delivering gateway expire after 30 days.
- Neutral, because the purpose-category labels exist twice (console and control plane mail
  texts); a test keeps the keys of the two lists equal.

### Confirmation

Control-plane tests (`test_works_council_digest.py`): composition per cadence and language, k
rule, no personal data, idempotency across two concurrent job runs, opt-out, role loss, external
domains, claim leases and results, trail events. Gateway tests: the assertion carries `ty_email`
only on works-council routes, the relay loop sends, reports and retries. Full-stack
`mail.spec.ts` against the overlay: app mail delivered over STARTTLS, refusals for a too-high
class and an external domain, an export of another app refused (RT-02), a webhook delivered to
the stub, and the digest arriving in Mailpit.

## More information

Contract §4 M8 and §5 S12; ADR-0040 (feed), ADR-0043 (mail sink), ADR-0049 (deferral),
ADR-0054 (test-only services and test CA).
