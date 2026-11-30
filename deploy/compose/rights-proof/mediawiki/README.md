# Wiki test image of the rights proof

MediaWiki with Extension:OAuth for the wiki leg of the rights proof
(`rp-mediawiki`, see [`../README.md`](../README.md)). Test harness only; it is
never part of a release.

## Pins

| What | Pin |
|---|---|
| Base image | `docker.io/library/mediawiki:1.44.6@sha256:6f0d98ed0de83befd57eafae0fd34f87513d36bf4b05dd78b029b964fa1b2b22` (newest 1.44 patch release, checked 2026-11-25) |
| Debian packages | snapshot.debian.org timestamp `20261125T000000Z` (build argument `DEBIAN_SNAPSHOT`); it resolves to `debian/20261124T202946Z` and `debian-security/20261124T215723Z` |
| Extension:OAuth | commit `112500e63dfb212dd5441b5a1ca4de85dd7eb336` (REL1_44) |
| Composer (build stage only) | `docker.io/library/composer:2.8.12@sha256:5248900ab8b5f7f880c2d62180e40960cd87f60149ec9a1abfd62ac72a02577c` |

## Why every Debian package is upgraded

Decision of 2026-11-25: even the newest 1.44 digest (Debian 13.6) ships Debian
packages with HIGH and CRITICAL findings that Debian has fixed, among them
`libzstd1` 1.5.7+dfsg-1 (CVE-2026-124851) and `zlib1g`
1:1.3.dfsg+really1.3.1-1+b1 (CVE-2026-85091). Because this image only serves
the rights proof, it runs `apt-get upgrade` against the pinned snapshot instead
of upgrading single packages:

- reproducible: the same timestamp gives the same package versions;
- apt verifies the archive signatures with the Debian archive keyring;
  `Check-Valid-Until: no` only accepts the expired Release dates of a past
  snapshot;
- `apt-get upgrade` installs and removes no package; `git` and `unzip` are
  installed for the build and purged again;
- user (33), port 8080 and the volumes are unchanged.

`make rights-proof-image-scan` builds the image and scans its Debian packages
with the pinned scanner of `make image-scan`; any HIGH or CRITICAL finding with
a fix fails it. There is no scanner exception for this image.

To refresh: move the base digest to the newest 1.44 patch release, set
`DEBIAN_SNAPSHOT` to a current timestamp, update the table above and run
`make rights-proof-image-scan`.
