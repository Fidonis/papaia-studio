"""Signed-in smoke checks for a running development stack (called by smoke.sh).

Standard library only, so the smoke test runs on any host with Python 3.11+.
Every request goes through the public reverse proxy, as a browser or the CLI
would send it. Prints one ``ok``/``FAIL`` line per check and exits non-zero
when any check failed.

Covered here (the anonymous wiring is checked by smoke.sh itself):

* device sign-in (RFC 8628) end to end: discovery through the proxy, start,
  pending poll, confirmation in the browser session, token, a CLI-token API
  call, the channel refusing a publish step, revocation
* role-gated administration routes: open for a platform administrator,
  refused for an author
* the runner's launch descriptor (signed, sandbox without same-origin or
  popups) for a freshly published private app
* information-flow denials: a forged frame and a frame replayed from another
  session are refused with a reason code and a decision id, and the decision
  shows up in the administrator's decision log
"""

from __future__ import annotations

import base64
import email.message
import html
import http.client
import http.cookiejar
import json
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any

PUBLIC_URL, PASSWORD, CA_FILE = sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else ""  # noqa: PLR2004
CONTEXT = ssl.create_default_context(cafile=CA_FILE or None)

failures = 0


def check(description: str, condition: bool, detail: object = "") -> None:  # noqa: FBT001
    """Print one result line; remember failures."""
    global failures  # noqa: PLW0603 - a script-level counter
    if condition:
        print(f"  ok    {description}")
    else:
        failures += 1
        print(f"  FAIL  {description} {str(detail)[:300]}", file=sys.stderr)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class Response:
    """Status, headers and body of one answer (errors included)."""

    def __init__(self, status: int, headers: email.message.Message, body: bytes) -> None:
        self.status = status
        self.headers = headers
        self.body = body

    def json(self) -> Any:
        return json.loads(self.body or b"null")

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", "replace")


class Client:
    """A cookie-keeping client for the shell origin (no automatic redirects)."""

    def __init__(self) -> None:
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=CONTEXT),
            urllib.request.HTTPCookieProcessor(self.jar),
            _NoRedirect(),
        )

    def send(
        self,
        method: str,
        url: str,
        *,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> Response:
        request = urllib.request.Request(url, data=body, method=method, headers=headers or {})  # noqa: S310 - fixed scheme
        try:
            with self.opener.open(request, timeout=20) as answer:
                return Response(answer.status, answer.headers, answer.read())
        except urllib.error.HTTPError as error:
            return Response(error.code, error.headers, error.read())

    def cookie(self, name: str) -> str:
        return next((c.value or "" for c in self.jar if c.name == name), "")


def sign_in(user: str) -> Client:
    """Sign in through the development IdP; returns a client with a session."""
    client = Client()
    start = client.send("GET", f"{PUBLIC_URL}/gw/v1/auth/login?return_to=/catalog")
    login = start.headers["location"]
    # The development IdP runs on plain http but marks its cookies Secure;
    # browsers accept that for *.localhost, cookie jars do not. Its cookies
    # are forwarded by hand for the two IdP requests.
    idp = urllib.request.build_opener(_NoRedirect())
    with idp.open(login, timeout=20) as form_page:  # noqa: S310 - IdP URL from our own gateway
        form = form_page.read().decode()
        cookies = "; ".join(
            value.split(";", 1)[0] for value in form_page.headers.get_all("set-cookie") or []
        )
    match = re.search(r'<form[^>]*action="([^"]+)"', form)
    action = html.unescape(match.group(1)) if match else ""
    data = urllib.parse.urlencode({"username": user, "password": PASSWORD}).encode()
    request = urllib.request.Request(action, data=data, headers={"Cookie": cookies})  # noqa: S310
    try:
        idp.open(request, timeout=20)
        callback = ""
    except urllib.error.HTTPError as redirect:
        callback = redirect.headers.get("location", "")
    landing = client.send("GET", callback)
    if landing.status != 302:  # noqa: PLR2004
        raise SystemExit(f"smoke: sign-in of {user} failed ({landing.status})")
    return client


def api(
    client: Client, method: str, path: str, payload: Any = None, *, bearer: str | None = None
) -> Response:
    """A platform API call as the console (session + CSRF) or the CLI (bearer) sends it."""
    headers = {"Accept": "application/json", "Origin": PUBLIC_URL}
    if bearer is not None:
        headers = {"Accept": "application/json", "Authorization": f"Bearer {bearer}"}
    else:
        headers["X-Papaia-Studio-CSRF"] = client.cookie("__Host-ty_csrf")
    body = None
    if payload is not None:
        body = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    if method != "GET":
        headers["Idempotency-Key"] = uuid.uuid4().hex
    return client.send(method, f"{PUBLIC_URL}{path}", body=body, headers=headers)


def form(client: Client, path: str, fields: dict[str, str], **headers: str) -> Response:
    """A form post (OAuth endpoints and the device confirmation page)."""
    return client.send(
        "POST",
        f"{PUBLIC_URL}{path}",
        body=urllib.parse.urlencode(fields).encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded", **headers},
    )


# ---------------------------------------------------------------------------
print("\n== 9. device sign-in (CLI) through the proxy")
anonymous = Client()
metadata_answer = anonymous.send("GET", f"{PUBLIC_URL}/.well-known/oauth-authorization-server")
metadata = metadata_answer.json() if metadata_answer.status == 200 else {}  # noqa: PLR2004
check(
    "authorization-server metadata served by the gateway",
    metadata.get("issuer") == PUBLIC_URL,
    metadata_answer.status,
)
check(
    "metadata names the device grant",
    "urn:ietf:params:oauth:grant-type:device_code" in metadata.get("grant_types_supported", []),
)
started = form(
    anonymous, "/gw/v1/oauth/device_authorization", {"client_id": "papaia-studio-cli"}
).json()
check("device authorization started", bool(started.get("user_code")), started)
grant = {
    "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
    "device_code": started.get("device_code", ""),
    "client_id": "papaia-studio-cli",
}
pending = form(anonymous, "/gw/v1/oauth/token", grant).json()
check(
    "token endpoint: authorization_pending before confirmation",
    pending.get("error") == "authorization_pending",
    pending,
)

author = sign_in("q2-builder")
page = author.send(
    "GET",
    f"{PUBLIC_URL}/gw/v1/oauth/device?user_code={urllib.parse.quote(started.get('user_code', ''))}",
)
check("confirmation page shows the code", started.get("user_code", "?") in page.text, page.status)
check("confirmation page runs no script", "<script" not in page.text.lower())
forged = form(
    author,
    "/gw/v1/oauth/device",
    {"csrf": "forged", "user_code": started.get("user_code", ""), "decision": "approve"},
    Origin=PUBLIC_URL,
)
check("confirmation with a forged CSRF token refused (403)", forged.status == 403, forged.status)  # noqa: PLR2004
confirmed = form(
    author,
    "/gw/v1/oauth/device",
    {
        "csrf": author.cookie("__Host-ty_csrf"),
        "user_code": started.get("user_code", ""),
        "decision": "approve",
    },
    Origin=PUBLIC_URL,
)
check("confirmation in the browser session accepted", confirmed.status == 200, confirmed.text[:200])  # noqa: PLR2004
time.sleep(0.2)
token = form(anonymous, "/gw/v1/oauth/token", grant).json()
access = str(token.get("access_token", ""))
check(
    "CLI token issued for channel cli with ceiling internal",
    token.get("ty_channel") == "cli" and token.get("ty_class_ceiling") == "internal",
    token,
)
me = api(anonymous, "GET", "/api/v1/me", bearer=access)
check("CLI token reaches the control plane (/api/v1/me 200)", me.status == 200, me.text)  # noqa: PLR2004
promote = api(
    anonymous,
    "POST",
    f"/api/v1/apps/{uuid.uuid4()}/releases/{uuid.uuid4()}:promote",
    {},
    bearer=access,
)
check(
    "CLI token can never promote (403 before the control plane)",
    promote.status == 403,
    promote.status,
)  # noqa: PLR2004
revoked = form(
    anonymous, "/gw/v1/oauth/revoke", {"token": access, "client_id": "papaia-studio-cli"}
)
check("revocation accepted", revoked.status == 200, revoked.status)  # noqa: PLR2004
after = api(anonymous, "GET", "/api/v1/me", bearer=access)
check("revoked CLI token refused (401)", after.status == 401, after.status)  # noqa: PLR2004

# ---------------------------------------------------------------------------
print("\n== 10. administration routes are role-gated")
admin = sign_in("platform-admin-1")
for path in (
    "/api/v1/admin/dashboard",
    "/api/v1/admin/rbac",
    "/api/v1/admin/security-events",
    "/api/v1/admin/data-flows",
    "/gw/v1/admin/decisions",
    "/gw/v1/admin/freezes",
):
    as_admin = api(admin, "GET", path)
    as_author = api(author, "GET", path)
    check(
        f"{path}: administrator 200, author 403",
        as_admin.status == 200 and as_author.status == 403,  # noqa: PLR2004
        f"{as_admin.status}/{as_author.status}",
    )
facets = api(author, "GET", "/api/v1/apps/facets")
check("catalog facets for everyone (200)", facets.status == 200, facets.status)  # noqa: PLR2004

# ---------------------------------------------------------------------------
print("\n== 11. runner launch and information-flow denials")
slug = f"smoke-{uuid.uuid4().hex[:10]}"
manifest = f"""apiVersion: papaia-studio/v1
kind: App
metadata:
  slug: {slug}
  name: Smoke notes
  team: purchasing
  purpose: Smoke test of a running stack
spec:
  runtime: static
  entry: index.html
  visibility: {{reach: private}}
  permissions:
    - {{kind: store, tables: [notes]}}
  store:
    tables:
      - name: notes
        class: internal
        columns: [{{name: text, type: text}}]
"""
index = (
    b'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Smoke</title></head>'
    b"<body><main>smoke</main></body></html>"
)
created = api(
    author,
    "POST",
    "/api/v1/apps",
    {
        "slug": slug,
        "name": "Smoke notes",
        "team": "purchasing",
        "files": [
            {
                "path": "papaia-studio.yaml",
                "content_base64": base64.b64encode(manifest.encode()).decode(),
            },
            {"path": "index.html", "content_base64": base64.b64encode(index).decode()},
        ],
    },
)
check("author creates a private app with initial files", created.status == 201, created.text[:200])  # noqa: PLR2004
app_id = created.json().get("id", "") if created.status == 201 else ""  # noqa: PLR2004
release = api(author, "POST", f"/api/v1/apps/{app_id}/releases", {"draft": "main"}).json() or {}
check(
    "low-risk private release goes live without review",
    release.get("promoted_at") is not None,
    release,
)
launch_answer = api(author, "GET", f"/api/v1/apps/{slug}/launch")
launch = launch_answer.json() if launch_answer.status == 200 else {}  # noqa: PLR2004
sandbox = str(launch.get("frame_policy", {}).get("sandbox", ""))
check(
    "launch descriptor is signed",
    len(str(launch.get("signature", ""))) >= 32,
    launch_answer.text[:200],
)  # noqa: PLR2004
check(
    "app frame sandbox has neither same-origin nor popups",
    sandbox.startswith("allow-scripts")
    and "same-origin" not in sandbox
    and "popups" not in sandbox,
    sandbox,
)
release_id = str(launch.get("release_id", ""))


def rpc(
    client: Client, method: str, params: dict[str, Any], frame: str | None = None
) -> dict[str, Any]:
    envelope: dict[str, Any] = {
        "v": 1,
        "id": uuid.uuid4().hex[:12],
        "app_id": app_id,
        "app_slug": slug,
        "version": release_id,
        "method": method,
        "params": params,
    }
    if frame is not None:
        envelope["frame"] = frame
    answer: dict[str, Any] = api(client, "POST", "/gw/v1/rpc", envelope).json() or {}
    return answer


frame_answer = api(author, "POST", "/gw/v1/frames", {"app_slug": slug, "version": release_id})
frame = str(frame_answer.json().get("frame", "")) if frame_answer.status == 201 else ""  # noqa: PLR2004
check(
    "frame started at the lowest label",
    frame_answer.status == 201 and frame != "",
    frame_answer.text[:200],
)  # noqa: PLR2004
written = rpc(author, "store.insert", {"table": "notes", "rows": [{"text": "smoke"}]}, frame)
check("store write inside the frame", written.get("ok") is True, written)
forged_frame = rpc(author, "store.query", {"table": "notes"}, "x" * 43)
error = forged_frame.get("error", {})
check(
    "forged frame refused (ifc_frame_unknown, with decision id)",
    "ifc_frame_unknown" in error.get("reason_codes", []) and bool(error.get("decision_id")),
    forged_frame,
)
second_session = sign_in("q2-builder")
replayed = rpc(second_session, "store.query", {"table": "notes"}, frame)
replay_error = replayed.get("error", {})
check(
    "frame replayed from another session refused (ifc_frame_foreign_session)",
    "ifc_frame_foreign_session" in replay_error.get("reason_codes", []),
    replayed,
)
decision_id = str(error.get("decision_id", ""))
logged = api(admin, "GET", f"/gw/v1/admin/decisions?decision_id={decision_id}")
check(
    "denial recorded in the administrator's decision log",
    logged.status == 200 and decision_id in logged.text,  # noqa: PLR2004
    logged.text[:200],
)
check("decision log shows no clear-text user id", "q2-builder" not in logged.text)

sys.exit(1 if failures else 0)
