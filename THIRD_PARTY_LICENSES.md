# Third-party licenses

papaia Studio is licensed under the [MIT License](LICENSE). It ships third-party material that keeps
its own license. This file lists everything that is vendored into this repository as files, the
notices those licenses require, and where the license of every other dependency is recorded. Every
container image carries this file next to `LICENSE` in `/usr/share/doc/papaia-studio/`.

`scripts/ci/license_check.py` fails when a vendored license file in the repository is not named
here.

## Symbols of the console

Vendored as files under `apps/console/src/components/icons/` and served by the console image. The
console ships no font of its own: its fonts are the kit's (see "Contract package" below).

| Component | Copyright | License | License file |
|---|---|---|---|
| Lucide icons | Copyright Lucide Contributors and Cole Bemis | ISC License | `apps/console/src/components/icons/LICENSE.lucide` |

## Vetted libraries for apps

Unmodified upstream files under `templates/vendor-libs/`, shipped in the control-plane image
(`/usr/share/papaia-studio/vendor-libs`) and copied into app bundles that use them. Hashes and
versions: `templates/vendor-libs/README.md`.

| Component | Version | Copyright | License | License file |
|---|---|---|---|---|
| Chart.js | 4.4.4 | Copyright (c) 2014-2024 Chart.js Contributors | MIT | `templates/vendor-libs/chart.js@4.4.4/LICENSE.md` |
| uPlot | 1.6.31 | Copyright (c) 2022 Leon Sorokin | MIT | `templates/vendor-libs/uplot@1.6.31/LICENSE` |
| Preact | 10.24.3 | Copyright (c) 2015-present Jason Miller | MIT | `templates/vendor-libs/preact@10.24.3/LICENSE` |
| htm | 3.1.1 | Copyright 2018 Google Inc. | Apache-2.0 | `templates/vendor-libs/htm@3.1.1/LICENSE` |
| Pico CSS | 2.0.6 | Copyright (c) 2019-2024 Pico | MIT | `templates/vendor-libs/@picocss/pico@2.0.6/LICENSE.md` |

htm is distributed under the Apache License, Version 2.0, whose full text is the license file named
above; the upstream release ships no NOTICE file. The vendored file is unmodified.

## PDF reader of the console

The console loads pdf.js when somebody chooses a PDF as a document (ADR-0103). The build bundles the
library and copies its fonts and decoders to `/assets/pdf-<version>/`, unmodified and with their license
files.

| Component | Version | Copyright | License | License file |
|---|---|---|---|---|
| pdf.js (`pdfjs-dist`) | 6.5.438 | Copyright Mozilla Foundation | Apache-2.0 | `/assets/pdf-6.5.438/LICENSE` |
| Foxit fonts | as above | Copyright 2014 PDFium Authors | BSD-3-Clause | `/assets/pdf-6.5.438/fonts/LICENSE_FOXIT` |
| Liberation Sans | as above | see the license file | OFL-1.1 | `/assets/pdf-6.5.438/fonts/LICENSE_LIBERATION` |
| OpenJPEG and JBIG2 decoders | as above | see the license files | BSD-2-Clause, BSD-3-Clause, Apache-2.0 | `/assets/pdf-6.5.438/decoders/LICENSE_*` |

## Contract package (papaia kit)

`vendor/papaia-kit/` holds the published packages of the shared contract package in the version
pinned in `kit.lock` (Python wheel and npm tarball). The console serves its stylesheet, fonts and
symbols under `/_kit/<version>/`; each font and symbol set carries its own license file there.

| Component | Version | Copyright | License | License file |
|---|---|---|---|---|
| papaia-kit (wheel and `@papaia/kit`) | 0.4.1 | Copyright (c) 2026 Fidonis GmbH and contributors | MIT | `papaia_kit-<version>.dist-info/licenses/LICENSE` in the wheel, `LICENSE` in the npm package |

The kit ships no NOTICE file, so there is no notice to reproduce. Its own third-party listing
(`THIRD_PARTY_LICENSES.md`) is part of the wheel (`papaia_kit-<version>.dist-info/licenses/`)
and of the npm package.

## PostgreSQL image

`papaia-studio-postgres` is the official PostgreSQL image on Alpine Linux without its helper `gosu`.
PostgreSQL is unmodified and under the PostgreSQL License:

> PostgreSQL Database Management System
> (also known as Postgres, formerly known as Postgres95)
>
> Portions Copyright (c) 1996-2026, PostgreSQL Global Development Group
>
> Portions Copyright (c) 1994, The Regents of the University of California
>
> Permission to use, copy, modify, and distribute this software and its documentation for any
> purpose, without fee, and without a written agreement is hereby granted, provided that the above
> copyright notice and this paragraph and the following two paragraphs appear in all copies.
>
> IN NO EVENT SHALL THE UNIVERSITY OF CALIFORNIA BE LIABLE TO ANY PARTY FOR DIRECT, INDIRECT,
> SPECIAL, INCIDENTAL, OR CONSEQUENTIAL DAMAGES, INCLUDING LOST PROFITS, ARISING OUT OF THE USE OF
> THIS SOFTWARE AND ITS DOCUMENTATION, EVEN IF THE UNIVERSITY OF CALIFORNIA HAS BEEN ADVISED OF THE
> POSSIBILITY OF SUCH DAMAGE.
>
> THE UNIVERSITY OF CALIFORNIA SPECIFICALLY DISCLAIMS ANY WARRANTIES, INCLUDING, BUT NOT LIMITED TO,
> THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE. THE SOFTWARE
> PROVIDED HEREUNDER IS ON AN "AS IS" BASIS, AND THE UNIVERSITY OF CALIFORNIA HAS NO OBLIGATIONS TO
> PROVIDE MAINTENANCE, SUPPORT, UPDATES, ENHANCEMENTS, OR MODIFICATIONS.

The entrypoint comes from the official image (`docker-library/postgres`, MIT License). The packages
of Alpine Linux in the image keep their own licenses; the CycloneDX SBOM of the image lists them.

## Dependencies from the lock files

Python dependencies (`uv.lock`) and npm dependencies (`package-lock.json`) are pinned with version
and checksum. Their licenses are checked on every pull request (`make check-licenses`, exceptions
with reasons in `license-exceptions.toml`) and listed per component in the CycloneDX SBOMs published
with every release (`make sbom`).

## Models

papaia Studio presets no language model. It addresses models only by the aliases of the platform
(`papaia-chat`, `papaia-structured`, `builder`); which model answers behind an alias, and under
which license, is decided and documented by the operator of the platform.
