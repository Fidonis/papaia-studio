# Building apps from a chat client (LibreChat)

People who do not use a terminal can build apps by talking to a chat client that speaks the Model
Context Protocol (MCP). In a papaia stack that client is LibreChat; the platform's **builder MCP
server** gives it functions to create a draft, change files, run the checks and ask for publication
(contract §5 S8, [ADR-0021](../adr/0021-device-sign-in-channels-and-builder-chat.md),
[ADR-0008](../adr/0008-builder-clients-data-ceiling.md)).

What the chat client can and cannot do:

| Can | Cannot |
|---|---|
| Find similar existing apps (`find_apps`), your favourite and recently used apps (`list_my_apps`) and the number of your open tasks in Studio (`list_my_tasks`) | See real data above class `internal`; it works with templates, schemas, fixtures and demo data |
| Read the build rules (`get_build_rules`) and the manifest schema | Publish: `request_publish` returns a console link, and a person clicks there |
| Create a draft from a template, read and patch its files, run the checks | Act for anyone else: every call runs as the signed-in person with their qualification |
| Explain findings in plain language | Approve reviews, change policies, use emergency stops |

## 1. Set up (operator, once)

The papaia add-on already contains everything; check these points:

1. The builder MCP server runs (`papaia-studio-builder-mcp`) and the reverse proxy sends
   `/builder/mcp` on the shell origin to it.
2. LibreChat has the add-on's fragment `librechat.yaml` (in the add-on's `integration/` directory,
   see the add-on README, section "LibreChat") merged into its configuration, with the placeholder host replaced by the platform's public host in
   `url` and in `mcpSettings.allowedDomains`. The URL must be exactly
   `<PAPAIA_STUDIO_PUBLIC_URL>/builder/mcp`: the token audience is checked against it.
3. LibreChat is registered as a builder client with ceiling `internal`
   (`integration/papaia-studio/builder-clients.yaml`). The gateway does not read this
   registration yet: every chat client signs in through the built-in client with the ceiling
   `internal`, and disabling one registered client has no effect. To stop chat clients, use the
   switch in point 4, which covers all of them.
4. The size profile allows builder clients (`builder_clients_enabled`: on in `small`,
   `professional`, `midsize`; off in `large`, where the attack surface is weighed differently;
   see [size-profiles.md](../governance/size-profiles.md)). Switched off, no chat client can connect,
   and existing connections stop within seconds; [presets.md](../governance/presets.md) lists what the
   switch covers.

Check from a shell: an unauthenticated request to `https://<shell>/builder/mcp` answers `401` with
a `WWW-Authenticate: Bearer resource_metadata="…"` header, and the protected-resource metadata at
that URL names the gateway as authorisation server. The protocol conformance suite of
the builder MCP server (`packages/builder-mcp/tests/test_protocol_conformance.py`) checks the same
with the official MCP client.

## 2. First sign-in (each person, once)

1. In LibreChat, open the MCP server menu and choose **papaia Studio builder** → Connect.
2. LibreChat opens the platform sign-in (the same Keycloak sign-in as everywhere in the stack).
   Confirm the consent page: "LibreChat may build apps for you in papaia Studio, up to class
   internal".
3. Back in LibreChat the server shows as connected. Every function call now runs as you.

Signing out of the platform or being removed from the organisation revokes this connection
([deprovisioning.md](../operations/deprovisioning.md)).

## 3. Walk-through: a room-booking form

> Screenshots of each step are added from a fresh stack at integration time (contract §9.1);
> the text below is complete without them.

1. **Describe the need.** "I need a small form for meeting room requests: room, day, number of
   seats. Only our office team uses it."
2. **The assistant looks for existing apps** (`find_apps`). If a similar app exists, it shows the
   link: use or extend it instead of building a second one.
3. **It reads the build rules** (`get_build_rules`, in your language) and picks a template
   (`list_templates` → `form-approval` or `checklist`).
4. **It creates a draft** (`create_draft`), adapts the manifest and the files (`apply_patch`) and
   runs the checks (`run_check`). Findings come back in plain language; the assistant fixes them
   and checks again.
5. **It asks for publication** (`request_publish`) and gives you a console link. Open it, look at
   the preview with demo data, and click **Publish** (private) or **Request review** (team).
   The review level is computed by the platform, not by the assistant.

Good prompts name the data you need in words ("open orders of my region"); the assistant then asks
an administrator-facing question ("Is there a data view for open orders?") instead of inventing
names. The prompt pack ([templates/prompt-pack](../../templates/prompt-pack/)) has the same rules
for chat assistants outside the platform; the result can be uploaded in the console ("Start from
files").

## 4. Limits

- **Demo data only.** The builder channel never returns data above `internal`, and never real
  records from integrations: the chat client works with fixtures and schemas. You see real data only in
  the console preview and the published app.
- **No publishing by the chat client.** `request_publish` never publishes; a person always clicks.
- **Your qualification applies.** Without Q2 you can build private apps only; sharing needs Q2 or
  higher, critical data Q3.
- **Chat history.** What you type into the chat client is stored by the chat client (its own
  retention rules), not by the platform.

## 5. The workplace of the platform (papaia Work)

papaia Work uses the same server without a connection step: people are signed in to the platform
already, and Work calls the server with a short token for the person
([ADR-0094](../adr/0094-platform-person-token-for-the-builder-server.md)).

- **Where it shows.** Once an administrator of Work approved the server and its functions, the start
  page can show "My apps", "Recently used apps" and the number of open tasks in Studio. The same
  functions are available in Work's conversations.
- **What applies.** The same limits as for a chat client: drafts only, nothing above `internal`,
  no publishing. Work's token ends after five minutes at most and opens nothing else in Studio.
- **When builder clients are off.** The three functions `find_apps`, `list_my_apps` and
  `list_my_tasks` keep working, so the start page stays filled. Every building function is refused
  with the reason.
- **What you see in Studio.** These calls are no sign-in of a device; the list of connected
  devices stays as it is.
- **Tasks.** The number counts tasks in Studio only. Tasks in Flow and Data come from those
  modules.

Without Work nothing changes. If Work is installed and a tile stays empty, check that the server is
approved there and that Studio runs in the papaia stack (`PAPAIA_STUDIO_MODE=suite`).

## 6. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| "Connect" opens a page that says the audience is wrong | The LibreChat `url` is not exactly `<PAPAIA_STUDIO_PUBLIC_URL>/builder/mcp` |
| "Connect" opens the page "This program cannot be connected", or every function says that building from external programs is switched off | Builder clients are off in the active profile (`builder_clients_enabled`) |
| Functions say that papaia Studio cannot check whether building is allowed | The gateway cannot read the policy; try again, then check gateway and control plane |
| Connected, but building functions say "not allowed" | The person lacks Q1 |
| `create_draft` works, `request_publish` returns a console link that shows "qualification required" | Sharing needs a higher qualification; publish privately or complete the module |
| The chat client invents data views or integration names | Ask it to call `get_build_rules` again; the rules tell it to ask instead |
| The connection drops after some hours | The platform session ended (8 hours, or 1 hour idle); connect again |
