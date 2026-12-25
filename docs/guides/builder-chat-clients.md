# Building apps from a chat client

People who do not use a terminal can build apps by talking to a chat client that speaks the Model
Context Protocol (MCP) and supports the device sign-in. The platform's **builder MCP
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

## 1. Which programs work

The gateway signs programs in with the **device sign-in** (RFC 8628): the program shows a code, the
person confirms it in the browser, and the program fetches its token. There is no other way in: the
gateway has no authorization endpoint, so a program that only offers "Connect" with a browser
redirect cannot sign people in.

| Program | Works |
|---|---|
| A chat client or another program that speaks MCP over HTTP and supports the device sign-in with a fixed client id | Yes, as `papaia-studio-builder` or under an id of its own |
| papaia Work | Yes, without a sign-in step (section 5) |
| LibreChat | **Not by itself**: its "Connect" needs a browser authorization. The entry in the add-on's `librechat.yaml` prepares address and allow list only |

## 2. Set up and sign in

### Operator, once

1. The builder MCP server runs (`papaia-studio-builder-mcp`) and the reverse proxy sends
   `/builder/mcp` on the shell origin to it. The program's address must be exactly
   `<PAPAIA_STUDIO_PUBLIC_URL>/builder/mcp`: the token audience is checked against it.
2. The size profile allows builder clients (`builder_clients_enabled`: on in `small`,
   `professional`, `midsize`; off in `large`, where the attack surface is weighed differently;
   see [size-profiles.md](../governance/size-profiles.md)). Switched off, no program can connect,
   and existing connections stop within seconds; [presets.md](../governance/presets.md) lists what
   the switch covers.
3. Decide under which id the program signs in:
   - `papaia-studio-builder` works without a registration, with the ceiling `internal`. All programs that
     use it share one switch.
   - An id of its own gives a program its own name on the confirmation page, its own switch and its
     own ceiling. Register it under **Administration → Settings → External programs** with id, name and highest
     data class; an administrator approves it, a second one while four eyes are on
     ([ADR-0099](../adr/0099-registered-chat-clients.md)).
4. Enter the id as the OAuth client id in the program. It has no secret.

Registrations can also be sent as documents (`PUT /api/v1/config/builder-clients/<id>`); the example
[builder-clients.yaml](../../deploy/papaia-addon/integration/papaia-studio/builder-clients.yaml) shows
the fields. The ids `papaia-studio-cli`, `papaia-studio-builder-mcp` and `papaia-work` belong to the
platform and cannot be registered.

Check from a shell: an unauthenticated request to `https://<shell>/builder/mcp` answers `401` with
a `WWW-Authenticate: Bearer resource_metadata="…"` header, and the protected-resource metadata at
that URL names the gateway as authorisation server.
`POST https://<shell>/gw/v1/oauth/device_authorization` with `client_id=<id>` answers with a code, or
with `invalid_client` when the id is not registered.

### Each person, once

1. Start the sign-in in the program. It shows a code and an address.
2. Open the address, sign in to the platform if asked, and compare the code. The page names the
   program and the highest data class it may read. Allow it only if you started the sign-in yourself.
3. The program is connected. Every function call now runs as you.

The connection ends after 12 hours at the latest. Signing out of the platform everywhere or being
removed from the organisation revokes it ([deprovisioning.md](../operations/deprovisioning.md)).

### Switch off or limit one program

**Administration → Settings → External programs** lists the built-in client and every registration.

- **Switch off:** running connections of this program stop within seconds, others go on working. The person
  reads that this program was switched off. Switched on again within the 12 hours, the connection continues.
- **Lower the data class to `public`:** applies at once, also to running connections.
- **Raise the data class:** a connection never gets more than the person confirmed at the sign-in. For
  more, sign in again.

An id is no secret: a program that is switched off could be set to `papaia-studio-builder`. If that must not
happen, switch off the built-in client too.

Switching off, lowering and renaming apply at once; adding, switching on and raising wait for a second
administrator.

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
| "Connect" in LibreChat fails | It needs a browser authorization, which the gateway does not offer (section 1) |
| The program gets `invalid_client` | Its id is not registered, or the registration still waits for approval |
| The program gets `invalid_target` | It asks for a resource other than `<PAPAIA_STUDIO_PUBLIC_URL>/builder/mcp` |
| The page "This program cannot be connected", or every function, says that building from external programs is switched off | Builder clients are off in the active profile (`builder_clients_enabled`) |
| The same, but it says that the administrators switched off **this program** | Its registration is switched off (Administration → Settings → External programs) |
| Functions say that papaia Studio cannot check whether building is allowed | The gateway cannot read the policy or the registrations; try again, then check gateway and control plane |
| Connected, but building functions say "not allowed" | The person lacks Q1 |
| `create_draft` works, `request_publish` returns a console link that shows "qualification required" | Sharing needs a higher qualification; publish privately or complete the module |
| The chat client invents data views or integration names | Ask it to call `get_build_rules` again; the rules tell it to ask instead |
| The connection drops after some hours | A sign-in lasts 12 hours at most; sign in again |
