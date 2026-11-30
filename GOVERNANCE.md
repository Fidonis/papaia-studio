# Governance

papaia Studio is an open-source project licensed under the MIT License. It is stewarded by
Fidonis GmbH and developed in the open together with its contributors. There is no paid edition:
everything that is built is published here.

## Roles

**Users** run papaia Studio and give feedback through Discussions and issues.

**Contributors** propose changes through pull requests, issues, reviews and documentation. Anyone
can become a contributor.

**Maintainers** review and merge pull requests, triage issues, cut releases, handle security reports
and own the roadmap. They are listed below and in `.github/CODEOWNERS`.

| Maintainer (GitHub) | Affiliation |
|---|---|
| [@marko-boehm](https://github.com/marko-boehm) | Fidonis GmbH |
| [@WilhelmSebastian](https://github.com/WilhelmSebastian) | Fidonis GmbH |

### Becoming a maintainer

Contributors with a sustained record of high-quality contributions and reviews can be nominated by
any maintainer. Nominations are decided by lazy consensus of the existing maintainers (see below).
Maintainers who are inactive for twelve months move to emeritus status and can return on request.

## Decision process

1. **Day-to-day changes** are decided in pull requests: one approving maintainer review and a green
   CI are sufficient.
2. **Architectural decisions** are recorded as [architecture decision records](docs/adr/) (MADR
   format). An ADR is proposed in a pull request, discussed there, and accepted when at least two
   maintainers approve and no maintainer objects within five working days (lazy consensus). The
   [specification](docs/architecture/spec.md) changes only through an accepted ADR.
3. **Disagreements** that cannot be resolved in the pull request are escalated to a maintainer vote.
   A simple majority of maintainers decides; with an even split the status quo remains.
4. **Security decisions** (embargoes, advisories, emergency releases) are made by the maintainers
   handling the report, following [SECURITY.md](SECURITY.md), and documented afterwards.

## Releases

papaia Studio follows Semantic Versioning with tags `vX.Y.Z`. Release notes are drafted automatically
from pull request titles; a maintainer reviews and publishes them. Work for a release can be
collected on a milestone branch `releases/<x.y.z>` that is merged into `main` when the release is cut.

## Changes to this document

Changes to this governance document follow the ADR acceptance rule above (two maintainer approvals,
no objection within five working days).
