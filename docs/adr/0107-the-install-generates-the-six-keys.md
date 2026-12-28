---
status: accepted
date: 2026-12-26
decision-makers: papaia Studio maintainers
consulted: papaia core 1.15.0 (`tools/lib/common.py`, `tools/lib/addons.py`, `docs/configuration.md`, "Secrets handling")
informed: operators through the add-on README, docs/operations/upgrades.md and the CHANGELOG
---

# The install generates the six keys of the add-on

## Context and problem statement

Six keys of the papaia add-on were `CHANGE_ME`. An install without questions left them so,
`papaia-studio-migrate` ended with 1 and Studio did not start (#19). The keys are pure secrets, each
of 32 random bytes in base64. papaia-ctl fills a `GENERATE_*` value with 24 random bytes in hex; only
a name that ends in `_COOKIE_SECRET` gets exactly 32 random bytes, in base64url. Where do the keys
come from without a change of the core?

## Decision drivers

- An install without questions starts.
- A key in use never changes: with another one encrypted data, pseudonyms and trail mappings are lost.
- 256 random bits per key, each key separate.
- No change of the core.

## Considered options

1. New names with the ending the core documents for 32 random bytes; the old names win when set.
2. `GENERATE_SECRET` in the old names, and Studio derives the key from the 48 hex characters.
3. One generated master secret and a derived key per purpose (HKDF).
4. Wait for a marker of the core for 32 random bytes in standard base64.

## Decision outcome

Chosen option 1. `.env.example` ships `PAPAIA_STUDIO_<name>_COOKIE_SECRET=GENERATE_SECRET` and an
empty `PAPAIA_STUDIO_<name>_KEY`; Compose passes
`${PAPAIA_STUDIO_<name>_KEY:-${PAPAIA_STUDIO_<name>_COOKIE_SECRET}}`. The gateway accepts base64url
besides standard base64, as the control plane did before.

### Consequences

- Good, because papaia-ctl never changes a key that is in the add-on's `.env`: existing installations
  keep `*_KEY`, and the generated values beside them are not used.
- Good, because an operator's own keys keep their place, their name and their check at install.
- Bad, because the names say "cookie" for keys that are none; `.env.example` explains it.
- Bad, because emptying a `*_KEY` in use selects the generated key. The control plane therefore tries its
  four keys on the newest stored data at every start and refuses with status 4, naming the variable
  (`key_check.py`; `PAPAIA_STUDIO_CP_ALLOW_CHANGED_KEYS` for a key that is lost). The data itself is the
  reference and not a stored fingerprint, which would be missing at the first start after the update.
- Neutral, because the two keys of the gateway are not checked: another session key only makes people
  sign in again, and an access-log pseudonym is one-way, so nothing stored tells whether its key changed.

### Confirmation

`deploy/tests/test_env_examples.py` (markers, prompts, both services read the generated form) and
`deploy/tests/test_addon_package.py` (Compose: a set key wins, an empty one selects the generated),
`services/control-plane/tests/test_key_check.py` (a key that does not fit).

## Pros and cons of the options

### Option 2

- Bad, because 48 hex characters are valid base64 of 36 bytes: an installation whose operator had
  entered such a value would silently get another key. It also carries only 192 random bits.

### Option 3

- Good, because one value has to be kept.
- Bad, because both services need new code for keys, and all keys fall with one.

### Option 4

- Good, because the names would stay.
- Bad, because core 1.15.0 has no such marker, and older cores never will.

## More information

#19, #12. Revisit when the core offers a marker for 32 random bytes that does not depend on the name.
