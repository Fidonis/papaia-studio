# Repository guide

papaia Studio is the platform for governed internal apps of the papaia suite: console, gateway,
control plane, app host and builder MCP server, delivered stand-alone or as a papaia add-on.

Start with [CONTRIBUTING.md](CONTRIBUTING.md) (workflow, checks, conventions), the
[specification](docs/architecture/spec.md) and the decision records in [docs/adr/](docs/adr/).

## Commands (`make help` lists every target)

- `make bootstrap`: install the Python and Node dependencies.
- `make lint`: linters, type checks and the repository checks (word list, glossary, licences).
- `make test`: the tests of the Python members, console, SDK, deployment artefacts and templates.

## Layout

`apps/console/` the console; `services/` gateway, control plane, app host and demo connector;
`packages/` core, CLI, SDK, builder MCP server and blocks; `templates/` app starters; `deploy/`
Compose, Helm chart and papaia add-on; `docs/` documentation.

## Conventions

Conventional Commits in English, each commit signed off (DCO, `git commit -s`); dependencies only
under the licence policy (`make check-licenses`); user-facing texts in German and English after the
glossary (`make check-glossary`).
