# Prompt pack

Build rules for chat assistants (contract §5 S3, ADR-0038). Many people generate apps with
whatever chat assistant they already use. Giving the assistant the platform's rules **before** it
writes code saves a round of failed checks: no network, no HTML strings, SDK only, vetted
libraries, a correct manifest.

| File | Use |
|---|---|
| [rules.en.md](rules.en.md), [rules.de.md](rules.de.md) | The full rules (two pages). Attach to the conversation or paste them. |
| [system-prompt.en.md](system-prompt.en.md), [system-prompt.de.md](system-prompt.de.md) | Ten-line short form for the system prompt or the first message. |
| [examples/](examples/) | One dashboard, one form: complete apps that pass the checks. |

The console shows the same rules in the builder toolbar ("Build rules", with a "Copy for chat
assistant" button), the CLI and the builder MCP server serve them through
`GET /api/v1/builder/prompt-pack?locale=de|en` and the tool `get_build_rules(locale)`. The texts here
are the source; the core package serves them as package data, so a change here is copied there in
the same change.

## Keeping the pack honest

- The rules restate what the checks and the sandbox enforce (`docs/guides/developer.md`,
  `docs/security/data-exfiltration.md`); they never promise more.
- The vetted-library list must match `templates/vendor-libs/README.md` and the core list
  `papaia_studio_core/vetted/libraries.yaml`.
- Keep each rules file at two printed pages or less: assistants follow short rules better, and
  people read them.
- Both languages say the same thing. Change them together.
