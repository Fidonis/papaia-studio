"""Seeds the rights-proof overlay with synthetic data and access lists (M2).

Run as the one-shot service ``rights-proof-seed`` (standard library only, so
the stock Python image suffices). Idempotent: every object is looked up first
and created only when missing.

* Paperless: users ``rp-alice`` and ``rp-bob`` with document view permission,
  and the documents ``RP-A`` (owner ``rp-alice``) and ``RP-B`` (owner
  ``rp-bob``) without any further grants. Paperless itself then refuses the
  other person's document; the gateway has no part in that decision.
* Qdrant: the collection ``rp-handbook`` with one synthetic point, and one
  grant in the server's access list (``_rbac_acl``): group ``rp-finance`` may
  read it, nobody else. The point id follows the server's own scheme
  (uuid5 of ``role|collection``), so the server's tools see the same grant.

Wiki pages and their prefix grants are created by the wiki services of the
overlay (``wiki-init.sh``, ``rp-wiki-acl``).
"""

from __future__ import annotations

import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any

PAPERLESS = os.environ.get("RP_PAPERLESS_URL", "http://rp-paperless:8000")
QDRANT = os.environ.get("RP_QDRANT_URL", "http://rp-qdrant:6333")
ADMIN = os.environ.get("RP_PAPERLESS_ADMIN", "rp-admin")
ADMIN_PASSWORD = os.environ.get("RP_PAPERLESS_ADMIN_PASSWORD", "")
QDRANT_KEY = os.environ.get("RP_QDRANT_KEY", "")

ACL_COLLECTION = "_rbac_acl"
ACL_NAMESPACE = uuid.UUID("8c9f3b0e-4a5d-4d0a-9f1e-7d6c5b2a1f00")
COLLECTION = "rp-handbook"
DOCUMENTS = {"RP-A": "rp-alice", "RP-B": "rp-bob"}
USERS = ("rp-alice", "rp-bob")
VIEW_PERMISSIONS = ("view_document", "view_tag", "view_correspondent", "view_documenttype")


def _request(
    method: str, url: str, headers: dict[str, str], body: bytes | None = None
) -> tuple[int, Any]:
    request = urllib.request.Request(url, data=body, method=method, headers=headers)  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - fixed hosts
            raw = response.read()
            status = response.status
    except urllib.error.HTTPError as error:
        raw, status = error.read(), error.code
    text = raw.decode("utf-8", "replace")
    try:
        return status, json.loads(text) if text else None
    except json.JSONDecodeError:
        return status, text


def _paperless(method: str, path: str, payload: Any = None) -> tuple[int, Any]:
    token = base64.b64encode(f"{ADMIN}:{ADMIN_PASSWORD}".encode()).decode()
    headers = {"Authorization": f"Basic {token}", "Accept": "application/json"}
    body = None
    if payload is not None:
        body = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    return _request(method, f"{PAPERLESS}{path}", headers, body)


def _wait(url: str, what: str, headers: dict[str, str] | None = None) -> None:
    for _ in range(90):
        status, _body = _request("GET", url, headers or {})
        if status < 500:  # noqa: PLR2004
            return
        time.sleep(2)
    raise SystemExit(f"seed: {what} did not become ready")


def _user_ids() -> dict[str, int]:
    _status, page = _paperless("GET", "/api/users/?page_size=100")
    return {u["username"]: u["id"] for u in page.get("results", [])}


def seed_paperless_users() -> dict[str, int]:
    """Plain users with view permission only; ownership decides per document."""
    ids = _user_ids()
    for username in USERS:
        if username in ids:
            continue
        status, created = _paperless(
            "POST",
            "/api/users/",
            {
                "username": username,
                "is_active": True,
                "is_staff": False,
                "is_superuser": False,
                "user_permissions": list(VIEW_PERMISSIONS),
            },
        )
        if status >= 300:  # noqa: PLR2004
            raise SystemExit(f"seed: Paperless user {username}: {status} {created}")
        ids[username] = created["id"]
        print(f"paperless: user {username} created")
    return ids


def _document_id(title: str) -> int | None:
    query = urllib.parse.urlencode({"title__iexact": title})
    _status, page = _paperless("GET", f"/api/documents/?{query}")
    results = page.get("results", []) if isinstance(page, dict) else []
    return results[0]["id"] if results else None


def _upload(title: str) -> None:
    boundary = uuid.uuid4().hex
    content = f"{title}: synthetic document of the papaia Studio rights proof.\n".encode()
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="title"\r\n\r\n{title}\r\n',
        f"--{boundary}\r\nContent-Disposition: form-data; "
        f'name="document"; filename="{title}.txt"\r\nContent-Type: text/plain\r\n\r\n',
    ]
    body = parts[0].encode() + parts[1].encode() + content + f"\r\n--{boundary}--\r\n".encode()
    token = base64.b64encode(f"{ADMIN}:{ADMIN_PASSWORD}".encode()).decode()
    status, answer = _request(
        "POST",
        f"{PAPERLESS}/api/documents/post_document/",
        {
            "Authorization": f"Basic {token}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
        body,
    )
    if status >= 300:  # noqa: PLR2004
        raise SystemExit(f"seed: upload of {title}: {status} {answer}")


def seed_paperless_documents(user_ids: dict[str, int]) -> None:
    """Each document owned by one person, with no other grants."""
    for title, owner in DOCUMENTS.items():
        doc_id = _document_id(title)
        if doc_id is None:
            _upload(title)
            for _ in range(90):
                time.sleep(2)
                doc_id = _document_id(title)
                if doc_id is not None:
                    break
            else:
                raise SystemExit(f"seed: Paperless did not consume {title}")
            print(f"paperless: document {title} consumed")
        empty: dict[str, list[int]] = {"users": [], "groups": []}
        status, answer = _paperless(
            "PATCH",
            f"/api/documents/{doc_id}/",
            {"owner": user_ids[owner], "set_permissions": {"view": empty, "change": empty}},
        )
        if status >= 300:  # noqa: PLR2004
            raise SystemExit(f"seed: owner of {title}: {status} {answer}")
        print(f"paperless: {title} owned by {owner} only")


def _qdrant(method: str, path: str, payload: Any = None) -> tuple[int, Any]:
    headers = {"api-key": QDRANT_KEY, "Content-Type": "application/json"}
    body = json.dumps(payload).encode() if payload is not None else None
    return _request(method, f"{QDRANT}{path}", headers, body)


def _ensure_collection(name: str, size: int) -> None:
    status, _ = _qdrant("GET", f"/collections/{name}")
    if status == 200:  # noqa: PLR2004
        return
    status, answer = _qdrant(
        "PUT", f"/collections/{name}", {"vectors": {"size": size, "distance": "Cosine"}}
    )
    if status >= 300:  # noqa: PLR2004
        raise SystemExit(f"seed: collection {name}: {status} {answer}")
    print(f"qdrant: collection {name} created")


def seed_qdrant() -> None:
    """The collection plus one read grant for rp-finance, nothing for rp-sales."""
    _ensure_collection(COLLECTION, 4)
    _qdrant(
        "PUT",
        f"/collections/{COLLECTION}/points?wait=true",
        {
            "points": [
                {
                    "id": str(uuid.uuid5(uuid.NAMESPACE_URL, "papaia-studio-rights-proof/point")),
                    "vector": [0.1, 0.2, 0.3, 0.4],
                    "payload": {"text": "Synthetic handbook entry (rights proof)."},
                }
            ]
        },
    )
    _ensure_collection(ACL_COLLECTION, 1)
    grant = {"role": "rp-finance", "collection": COLLECTION, "access": "r"}
    status, answer = _qdrant(
        "PUT",
        f"/collections/{ACL_COLLECTION}/points?wait=true",
        {
            "points": [
                {
                    "id": str(uuid.uuid5(ACL_NAMESPACE, f"rp-finance|{COLLECTION}")),
                    "vector": [0.0],
                    "payload": grant,
                }
            ]
        },
    )
    if status >= 300:  # noqa: PLR2004
        raise SystemExit(f"seed: ACL grant: {status} {answer}")
    print(f"qdrant: rp-finance may read {COLLECTION}")


def main() -> int:
    """Seed both systems; exit non-zero on any failure."""
    if not ADMIN_PASSWORD or not QDRANT_KEY:
        print("seed: RP_PAPERLESS_ADMIN_PASSWORD and RP_QDRANT_KEY are required", file=sys.stderr)
        return 2
    _wait(f"{PAPERLESS}/api/", "Paperless")
    _wait(f"{QDRANT}/readyz", "Qdrant")
    seed_paperless_documents(seed_paperless_users())
    seed_qdrant()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
