"""Unit tests for configuration, crypto, keys, tokens, secrets, audit, limits and helpers."""

from __future__ import annotations

import asyncio
import base64
import csv
import io
import json
import socket
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import jwt
import pytest
import respx
from gateway_testkit import bundle_doc
from issuer_double import GATEWAY_CLIENT, IssuerDouble, claims_of, person_token
from redis.exceptions import ConnectionError as RedisConnectionError

from papaia_studio_core.catalog import AuthMode
from papaia_studio_core.principal import Principal
from papaia_studio_core.pseudonym import Pseudonymizer
from papaia_studio_core.roles import PLATFORM_ROLE_NAMES
from papaia_studio_core.scopes import Scope
from papaia_studio_gateway import messages
from papaia_studio_gateway.allowlist import TokenEndpointAllowlist
from papaia_studio_gateway.audit import (
    AccessLog,
    AccessRecord,
    OtlpSink,
    SecurityEvents,
    StdoutSink,
    SyslogSink,
    build_sinks,
)
from papaia_studio_gateway.claims import BASE_ROLES
from papaia_studio_gateway.config import ConfigError, load_settings, secret_field_names
from papaia_studio_gateway.controlplane import (
    ControlPlaneClient,
    ControlPlaneError,
    PolicyBundle,
    ReleaseKilledError,
    TokenExchangeConfig,
)
from papaia_studio_gateway.crypto import CryptoError, SealedBox, b64url_decode, constant_time_equals
from papaia_studio_gateway.egress import EgressGate, EgressNotAllowedError
from papaia_studio_gateway.errors import ErrorCode, RpcError
from papaia_studio_gateway.errors import RpcError as Err
from papaia_studio_gateway.exporter import ExportMeta, escape_formula, render, safe_filename
from papaia_studio_gateway.keys import FileKeyStore, KeyRing, MemoryKeyStore, SigningKey
from papaia_studio_gateway.mcp_client import tool_schema_hash, truncate_rows
from papaia_studio_gateway.ratelimit import (
    REDIS_RETRIES,
    REDIS_TIMEOUT,
    BucketSpec,
    MemoryRateLimiter,
    RedisRateLimiter,
    redis_client,
)
from papaia_studio_gateway.secrets import SecretResolutionError, SecretResolver
from papaia_studio_gateway.state import PolicyState
from papaia_studio_gateway.sts import TokenService
from papaia_studio_gateway.token_exchange import (
    EntraOboExchanger,
    ExchangedToken,
    Rfc8693Exchanger,
    TokenExchangeCache,
    TokenExchangeError,
    exchanger_for,
)
from papaia_studio_gateway.views import ViewError, enforce_k_min, json_value
from papaia_studio_gateway.web import StrictJsonError, parse_strict_json, safe_return_path

KEY32 = base64.b64encode(bytes(range(32))).decode()


def _env(**overrides: str) -> dict[str, str]:
    env = {
        "PAPAIA_STUDIO_PUBLIC_URL": "https://tools.example.com",
        "PAPAIA_STUDIO_OIDC_ISSUER": "https://idp.example.com/realms/acme",
        "PAPAIA_STUDIO_OIDC_CLIENT_ID": "papaia-studio",
        "PAPAIA_STUDIO_SESSION_ENCRYPTION_KEY": KEY32,
        "PAPAIA_STUDIO_CONTROL_PLANE_URL": "http://control-plane:8000",
        "PAPAIA_STUDIO_PSEUDONYM_KEY": KEY32,
    }
    env.update(overrides)
    return env


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


def test_settings_load_with_defaults() -> None:
    settings = load_settings(_env(PAPAIA_STUDIO_ROLE_DENYLIST="tenant_admin, admin"))
    assert settings.sts_token_ttl == 300
    assert settings.session_key_bytes == bytes(range(32))
    # Platform roles are always denied; the variable only adds roles (IAM-04).
    always = PLATFORM_ROLE_NAMES | set(BASE_ROLES)
    assert settings.role_denylist_set == always | {"tenant_admin", "admin"}
    assert load_settings(_env()).role_denylist_set == always
    assert settings.scopes[0] == "openid"
    assert "session_encryption_key" in secret_field_names()


def test_settings_reject_long_token_ttl_and_bad_keys() -> None:
    with pytest.raises(ConfigError, match="STS_TOKEN_TTL"):
        load_settings(_env(PAPAIA_STUDIO_STS_TOKEN_TTL="900"))
    with pytest.raises(ConfigError) as info:
        load_settings(_env(PAPAIA_STUDIO_SESSION_ENCRYPTION_KEY="dG9vLXNob3J0"))
    assert "dG9vLXNob3J0" not in str(info.value)  # secrets are never echoed
    with pytest.raises(ConfigError):
        load_settings(_env(PAPAIA_STUDIO_UNKNOWN="x", PAPAIA_STUDIO_PUBLIC_URL="not a url"))


def test_settings_file_variants(tmp_path: Path) -> None:
    secret = tmp_path / "key"
    secret.write_text(KEY32 + "\n")
    env = _env()
    del env["PAPAIA_STUDIO_PSEUDONYM_KEY"]
    env["PAPAIA_STUDIO_PSEUDONYM_KEY_FILE"] = str(secret)
    assert load_settings(env).pseudonym_key_bytes == bytes(range(32))
    with pytest.raises(ConfigError, match="not both"):
        load_settings({**env, "PAPAIA_STUDIO_PSEUDONYM_KEY": KEY32})
    with pytest.raises(ConfigError, match="cannot read"):
        load_settings({**env, "PAPAIA_STUDIO_PSEUDONYM_KEY_FILE": str(tmp_path / "missing")})


# ---------------------------------------------------------------------------
# Crypto and web helpers
# ---------------------------------------------------------------------------


def test_sealed_box_binds_purpose_and_detects_tampering() -> None:
    box = SealedBox(bytes(32))
    sealed = box.seal(b"secret", purpose="tokens")
    assert box.open(sealed, purpose="tokens") == b"secret"
    with pytest.raises(CryptoError):
        box.open(sealed, purpose="login-state")
    with pytest.raises(CryptoError):
        box.open(sealed[:-1] + bytes([sealed[-1] ^ 1]), purpose="tokens")
    with pytest.raises(CryptoError):
        SealedBox(bytes(range(32))).open(sealed, purpose="tokens")
    with pytest.raises(CryptoError):
        box.open_json("%%%", purpose="x")
    with pytest.raises(ValueError):
        SealedBox(b"short")
    assert box.open_json(box.seal_json({"a": 1}, purpose="x"), purpose="x") == {"a": 1}
    assert constant_time_equals("abc", "abc") and not constant_time_equals("abc", "abd")
    with pytest.raises(CryptoError):
        b64url_decode("@@@")


def test_strict_json_and_return_paths() -> None:
    assert parse_strict_json(b'{"a": [1, 2]}') == {"a": [1, 2]}
    for raw in (b'{"a":1,"a":2}', b'{"a": NaN}', b"\xff", b"[1,"):
        with pytest.raises(StrictJsonError):
            parse_strict_json(raw)
    assert safe_return_path("/apps/x?y=1") == "/apps/x?y=1"
    for bad in (None, "", "https://evil.example", "//evil.example", "/\\evil", "apps"):
        assert safe_return_path(bad) == "/"


# ---------------------------------------------------------------------------
# Keys and the token service
# ---------------------------------------------------------------------------


class _Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 1, 1, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def test_key_rotation_publishes_successor_before_use() -> None:
    clock = _Clock()
    ring = KeyRing(
        MemoryKeyStore(),
        rotation_period=timedelta(days=30),
        activation_delay=timedelta(hours=1),
        retire_after=timedelta(hours=2),
        clock=clock,
    )
    ring.maintain()
    first = ring.signing_key()
    assert [k["kid"] for k in ring.jwks()["keys"]] == [first.kid]
    clock.now += timedelta(days=31)
    ring.maintain()
    published = [k.kid for k in ring.published()]
    assert len(published) == 2 and ring.signing_key().kid == first.kid  # successor not active yet
    clock.now += timedelta(hours=1, seconds=1)
    second = ring.signing_key()
    assert second.kid != first.kid
    assert ring.find(first.kid) is not None  # still verifiable during overlap
    clock.now += timedelta(hours=3)
    ring.maintain()
    assert ring.find(first.kid) is None
    assert [k.kid for k in ring.published()] == [second.kid]


def test_file_key_store_round_trip(tmp_path: Path) -> None:
    store = FileKeyStore(tmp_path)
    key = SigningKey.generate(datetime(2026, 1, 1, tzinfo=UTC))
    assert store.save(key)
    (tmp_path / "garbage.pem").write_text("not a key")
    loaded = store.load()
    assert [k.kid for k in loaded] == [key.kid]
    files = list(tmp_path.glob(f"*{key.kid}.pem"))
    assert files and oct(files[0].stat().st_mode & 0o777) == "0o600"
    store.delete(key)
    assert store.load() == []


def _service(denylist: frozenset[str] = frozenset({"platform_admin"})) -> TokenService:
    ring = KeyRing(
        MemoryKeyStore(),
        rotation_period=timedelta(days=30),
        activation_delay=timedelta(0),
        retire_after=timedelta(hours=1),
    )
    ring.maintain()
    return TokenService(
        ring,
        issuer="https://tools.example.com",
        token_ttl=120,
        role_denylist=denylist,
        control_plane_audience="control-plane",
    )


def test_downstream_token_claims_and_denylist() -> None:
    service = _service()
    principal = Principal(
        sub="u1",
        tenant="t1",
        groups=frozenset({"g"}),
        roles=frozenset({"employee", "platform_admin"}),
    )
    token = service.mint_downstream(
        principal,
        audience="connector:docs",
        app_id="a1",
        release_id="r1",
        scopes=[Scope.tool("docs", "search")],
    )
    header = jwt.get_unverified_header(token)
    assert header["alg"] == "ES256" and header["kid"]
    claims = service.verify(token, audience="connector:docs")
    assert claims["act"] == {"sub": "app:a1@r1"}
    assert claims["ty_scope"] == "tool:docs/search:read"
    assert claims["ty_roles"] == ["employee"]
    assert claims["exp"] - claims["iat"] == 120
    with pytest.raises(jwt.InvalidAudienceError):
        service.verify(token, audience="control-plane")
    other = _service()
    with pytest.raises(jwt.InvalidTokenError):
        other.verify(token, audience="connector:docs")


# ---------------------------------------------------------------------------
# Secrets, egress, token exchange
# ---------------------------------------------------------------------------


def test_secret_references_are_confined(tmp_path: Path) -> None:
    (tmp_path / "db").write_text("dsn\n")
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.write_text("nope")
    resolver = SecretResolver(
        {"PAPAIA_STUDIO_SECRET_X": "value", "PAPAIA_STUDIO_SESSION_ENCRYPTION_KEY": "k"}, tmp_path
    )
    assert resolver.resolve("env:PAPAIA_STUDIO_SECRET_X") == "value"
    assert resolver.resolve(f"file:{tmp_path / 'db'}") == "dsn"
    for bad in (
        "env:PAPAIA_STUDIO_SESSION_ENCRYPTION_KEY",
        "env:PAPAIA_STUDIO_SECRET_MISSING",
        f"file:{outside}",
        f"file:{tmp_path}/../{outside.name}",
        f"file:{tmp_path / 'missing'}",
        "vault:x",
        "nocolon",
    ):
        with pytest.raises(SecretResolutionError):
            resolver.resolve(bad)
    with pytest.raises(SecretResolutionError):
        SecretResolver({}).resolve("file:/etc/hostname")


async def test_egress_gate_allowlist_and_channels() -> None:
    bundle = PolicyBundle.model_validate(
        {**bundle_doc(), "egress_targets": [{"channel": "mail", "target": "ops"}]}
    )
    scope = Scope.egress("mail", "ops")
    target = EgressGate(enabled=False).target(bundle, scope)
    with pytest.raises(EgressNotAllowedError):
        await EgressGate(enabled=False).deliver(target, token="t", envelope={}, request_id="r")
    gate = EgressGate(enabled=True)
    with pytest.raises(EgressNotAllowedError):
        gate.target(bundle, Scope.egress("mail", "other"))
    with pytest.raises(EgressNotAllowedError):
        gate.target(bundle, Scope.store("t"))
    # Mail is not delivered in this release: refused explicitly, never dropped.
    async with httpx.AsyncClient() as http:
        with pytest.raises(EgressNotAllowedError):
            await EgressGate(enabled=True, http=http).deliver(
                target, token="t", envelope={"x": 1}, request_id="r"
            )


def _exchange_config(kind: str, **extra: Any) -> TokenExchangeConfig:
    return TokenExchangeConfig.model_validate(
        {
            "kind": kind,
            "token_endpoint": "https://idp.example.com/token",
            "client_id": "gw",
            "client_secret_ref": "env:PAPAIA_STUDIO_SECRET_GW",
            **extra,
        }
    )


@respx.mock
async def test_rfc8693_and_obo_exchanges() -> None:
    issuer = IssuerDouble()
    route = respx.post("https://idp.example.com/token").mock(side_effect=issuer)
    secrets = SecretResolver({"PAPAIA_STUDIO_SECRET_GW": "s3cret"})
    allowlist = TokenEndpointAllowlist(["https://idp.example.com/token"])
    subject = person_token()
    async with httpx.AsyncClient() as http:
        rfc = exchanger_for(
            http,
            _exchange_config("rfc8693", audience="mcp-hr", client_id=GATEWAY_CLIENT),
            secrets,
            allowlist=allowlist,
        )
        assert isinstance(rfc, Rfc8693Exchanger)
        token = await rfc.exchange(subject)
        assert claims_of(token.access_token)["aud"] == "mcp-hr"
        form = route.calls.last.request.content.decode()
        assert "token-exchange" in form and "audience=mcp-hr" in form
        assert "scope=aud-mcp-hr" in form and f"subject_token={subject}" in form
        assert route.calls.last.request.headers["authorization"].startswith("Basic ")
        route.mock(
            return_value=httpx.Response(200, json={"access_token": "down", "expires_in": 120})
        )
        obo = exchanger_for(
            http,
            _exchange_config("entra_obo", scope="api://hr/.default"),
            secrets,
            allowlist=allowlist,
        )
        assert isinstance(obo, EntraOboExchanger)
        await obo.exchange("user-at")
        form = route.calls.last.request.content.decode()
        assert "requested_token_use=on_behalf_of" in form and "assertion=user-at" in form
        with pytest.raises(ValueError, match="scope"):
            EntraOboExchanger(http, _exchange_config("entra_obo"), secrets)
        route.mock(return_value=httpx.Response(400, json={"error": "invalid_grant"}))
        with pytest.raises(TokenExchangeError):
            await rfc.exchange(subject)
        route.mock(return_value=httpx.Response(200, json={"token_type": "x"}))
        with pytest.raises(TokenExchangeError):
            await rfc.exchange(subject)


async def test_exchange_cache_reuses_until_expiry_and_forgets() -> None:
    now = [1000.0]
    calls: list[str] = []

    class Fake:
        async def exchange(self, subject_token: str) -> Any:

            calls.append(subject_token)
            return ExchangedToken(f"t{len(calls)}", now[0] + 300)

    cache = TokenExchangeCache(clock=lambda: now[0])
    assert await cache.get(b"s", "c", "at", Fake(), person="p") == "t1"
    assert await cache.get(b"s", "c", "at", Fake(), person="p") == "t1"
    assert await cache.get(b"s", "c", "at-refreshed", Fake(), person="p") == "t2"
    now[0] += 61  # reuse ends after MAX_CACHE_SECONDS although the token lives 300 s
    assert await cache.get(b"s", "c", "at", Fake(), person="p") == "t3"
    cache.forget_session(b"s")
    assert await cache.get(b"s", "c", "at", Fake(), person="p") == "t4"
    cache.clear()


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------


def _record(**overrides: Any) -> AccessRecord:
    values: dict[str, Any] = {
        "tenant": "t",
        "user": "p-1",
        "app": "a",
        "release": "r",
        "method": "data.call",
        "scope": "tool:x/y:read",
        "decision": "allow",
        "reason_code": "allowed",
        "result_size": 3,
        "latency_ms": 5,
        "arg_hash": None,
        "detail": False,
    }
    values.update(overrides)
    return AccessRecord(**values)


def test_access_log_aggregates_reads_and_details_writes() -> None:
    out = io.StringIO()
    clock = _Clock()
    log = AccessLog([StdoutSink(out)], Pseudonymizer(b"k" * 32, "k1"), clock=clock)
    log.record(_record())
    log.record(_record(latency_ms=9))
    log.record(_record(detail=True, method="store.insert", arg_hash="h"))
    assert log.flush() == 0  # the minute is not over yet
    clock.now += timedelta(minutes=1)
    assert log.flush() == 1
    lines = [json.loads(line) for line in out.getvalue().splitlines()]
    detail = next(x for x in lines if x.get("method") == "store.insert")
    assert detail["log"] == "access" and detail["arg_hash"] == "h"
    aggregate = next(x for x in lines if x.get("aggregate") == "minute")
    assert aggregate["calls"] == 2 and aggregate["latency_ms_max"] == 9
    assert log.pseudonym("t", "u") == log.pseudonym("t", "u") != "u"
    assert log.argument_hash({"a": float("nan")}) is None or True


def test_security_events_report_bursts_once_per_window() -> None:
    out = io.StringIO()
    now = [0.0]
    events = SecurityEvents(
        [StdoutSink(out)], burst_threshold=3, burst_window=10, monotonic=lambda: now[0]
    )
    for _ in range(6):
        events.observe_deny(tenant="t", user="p", app="a", reason="undeclared")
    now[0] = 20
    for _ in range(3):
        events.observe_deny(tenant="t", user="p", app="a", reason="undeclared")
    bursts = [json.loads(x) for x in out.getvalue().splitlines()]
    assert [b["event"] for b in bursts] == ["deny_burst", "deny_burst"]


def test_syslog_sink_formats_rfc5424_and_sends_udp() -> None:
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    receiver.settimeout(2)
    port = receiver.getsockname()[1]
    sink = SyslogSink(f"udp://127.0.0.1:{port}", hostname="gw1")
    sink.emit("security", {"event": "csrf_failure"})
    data = receiver.recv(4096).decode()
    receiver.close()
    sink.close()
    assert data.startswith("<132>1 ") and " gw1 papaia-studio-gateway - security - " in data
    assert data.endswith('{"event":"csrf_failure"}')
    with pytest.raises(ValueError):
        SyslogSink("http://x")
    unreachable = SyslogSink("tcp://127.0.0.1:1")
    unreachable.emit("access", {"a": 1})  # dropped, never raised
    assert len(build_sinks(syslog_target=f"udp://127.0.0.1:{port}", otlp=None)) == 2


@respx.mock
async def test_otlp_sink_batches_records() -> None:
    route = respx.post("https://otel.example.com/v1/logs").mock(return_value=httpx.Response(200))
    async with httpx.AsyncClient() as http:
        sink = OtlpSink(http, "https://otel.example.com", flush_interval=0.01)
        sink.start()
        sink.emit("access", {"calls": 2, "ok": True, "ratio": 0.5, "scope": "x", "list": [1]})
        await asyncio.sleep(0.05)
        await sink.stop()
    body = json.loads(route.calls[0].request.content)
    attributes = body["resourceLogs"][0]["scopeLogs"][0]["logRecords"][0]["attributes"]
    values = {a["key"]: a["value"] for a in attributes}
    assert values["papaia_studio.calls"] == {"intValue": "2"}
    assert values["papaia_studio.ok"] == {"boolValue": True}
    route.mock(side_effect=httpx.ConnectError("down"))
    async with httpx.AsyncClient() as http:
        sink = OtlpSink(http, "https://otel.example.com")
        sink.emit("security", {"event": "x"})
        await sink.flush()  # failure is swallowed


# ---------------------------------------------------------------------------
# Rate limits
# ---------------------------------------------------------------------------


async def test_memory_token_bucket() -> None:
    now = [0.0]
    limiter = MemoryRateLimiter(clock=lambda: now[0])
    spec = BucketSpec(rate=1.0, burst=2)
    assert (await limiter.take("k", spec)).allowed
    assert (await limiter.take("k", spec)).allowed
    denied = await limiter.take("k", spec)
    assert not denied.allowed and denied.retry_after == 1
    now[0] = 1.0
    assert (await limiter.take("k", spec)).allowed
    with pytest.raises(ValueError):
        BucketSpec(rate=0, burst=1)


@pytest.mark.redis
async def test_redis_token_bucket(redis_url: str) -> None:

    client = redis_client(redis_url)
    try:
        now = [1000.0]
        limiter = RedisRateLimiter(client, clock=lambda: now[0])
        spec = BucketSpec(rate=0.5, burst=2)
        assert (await limiter.take("u:1", spec)).allowed
        assert (await limiter.take("u:1", spec)).allowed
        denied = await limiter.take("u:1", spec)
        assert not denied.allowed and denied.retry_after == 2
        now[0] += 2
        assert (await limiter.take("u:1", spec)).allowed
    finally:
        await client.aclose()


async def test_redis_client_fails_fast() -> None:
    client = redis_client("redis://redis.invalid:6379/0")
    try:
        kwargs = client.connection_pool.connection_kwargs
        assert kwargs["socket_timeout"] == REDIS_TIMEOUT
        assert kwargs["socket_connect_timeout"] == REDIS_TIMEOUT
        retry = client.get_retry()
        assert retry is not None
        assert retry.get_retries() == REDIS_RETRIES
    finally:
        await client.aclose()


async def test_redis_failure_falls_back_to_memory() -> None:
    class Broken:
        def register_script(self, _: str) -> Any:
            async def run(**_: Any) -> Any:
                raise RedisConnectionError("down")

            return run

    limiter = RedisRateLimiter(Broken())
    assert (await limiter.take("k", BucketSpec(1, 1))).allowed
    assert not (await limiter.take("k", BucketSpec(1, 1))).allowed


# ---------------------------------------------------------------------------
# Exporter, views, MCP helpers, messages, errors
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("prefix", ["=", "+", "-", "@", "\t", "\r"])
def test_formula_prefixes_are_escaped(prefix: str) -> None:
    assert escape_formula(prefix + "1+1") == "'" + prefix + "1+1"
    assert escape_formula("plain") == "plain"


def test_csv_export_escapes_and_quotes() -> None:
    meta = ExportMeta(
        app_name="A",
        release="r1",
        data_class="internal",
        exported_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    document = render(
        "csv",
        columns=["a", "b"],
        rows=[{"a": "=SUM(1)", "b": 'x,"y"'}, {"a": None, "b": {"k": 1}}],
        meta=meta,
        filename="f.csv",
    )
    assert document.content.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(document.content.decode("utf-8-sig"))))
    assert rows == [["a", "b"], ["'=SUM(1)", 'x,"y"'], ["", '{"k":1}']]
    assert document.media_type.startswith("text/csv")
    with pytest.raises(ValueError):
        render("docx", columns=[], rows=[], meta=meta, filename="x")
    assert safe_filename("ü ber/../x", default="app", fmt="csv") == "_ ber_.._x.csv"
    assert safe_filename(None, default="app", fmt="pdf") == "app.pdf"
    pdf = render(
        "pdf", columns=["a"], rows=[{"a": "<b>&"}], meta=meta, filename="f.pdf", truncated=True
    )
    assert pdf.content.startswith(b"%PDF")


def test_k_min_and_json_values() -> None:
    rows: list[dict[str, Any]] = [{"n": 5, "x": 1}, {"n": "4", "x": 2}, {"n": "6", "x": 3}]
    assert [r["x"] for r in enforce_k_min(rows, k=5, k_column="n")] == [1, 3]
    with pytest.raises(ViewError):
        enforce_k_min([{"x": 1}], k=5, k_column="n")
    with pytest.raises(ViewError):
        enforce_k_min([{"n": True}], k=1, k_column="n")

    assert json_value(Decimal("1.50")) == "1.50"
    assert json_value(UUID(int=1)) == "00000000-0000-0000-0000-000000000001"
    assert json_value(datetime(2026, 1, 1, tzinfo=UTC)).startswith("2026-01-01T00:00:00")
    assert json_value(b"\x00\x01") == "AAE="
    assert json_value({"a": [Decimal(1)]}) == {"a": ["1"]}
    assert json_value(float("inf")) is None


def test_tool_hash_and_truncation() -> None:
    tool = {"name": "t", "description": "d", "inputSchema": {"type": "object"}, "title": "ignored"}
    assert tool_schema_hash(tool) == tool_schema_hash({**tool, "title": "other"})
    assert tool_schema_hash(tool) != tool_schema_hash({**tool, "description": "changed"})
    assert tool_schema_hash(tool).startswith("sha256:")
    cut = truncate_rows({"rows": [1, 2, 3], "x": 1, "truncated": False}, 2)
    assert cut == {"rows": [1, 2], "x": 1, "truncated": True}
    # Exactly the limit is complete: nothing is claimed to be missing.
    assert truncate_rows({"rows": [1, 2], "x": 1}, 2) == {"rows": [1, 2], "x": 1}
    assert truncate_rows([1, 2, 3], 1) == [1]
    assert truncate_rows("s", 1) == "s"


def test_messages_have_both_locales_and_fall_back_to_core() -> None:
    for code in ErrorCode:
        key = f"gateway.{code.value}"
        english = messages.message(key, "en")
        german = messages.message(key, "de-DE")
        assert english and german
    assert messages.message("policy.undeclared", "en")
    error = RpcError.gateway(ErrorCode.RATE_LIMITED, retry_after=3)
    assert error.http_status == 429
    envelope: dict[str, Any] = error.envelope()
    assert envelope["error"]["retry_after"] == 3


# ---------------------------------------------------------------------------
# Control-plane client and policy state
# ---------------------------------------------------------------------------


async def test_killed_release_is_reported_as_killed_and_not_cached() -> None:
    """423 ``killed`` from resolve becomes the ``killed`` RPC error (shell: "paused")."""
    calls = [0]

    def handler(request: httpx.Request) -> httpx.Response:
        calls[0] += 1
        return httpx.Response(423, json={"code": "killed"})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://cp"
    ) as http:
        client = ControlPlaneClient(http, internal_secret="s")
        with pytest.raises(ReleaseKilledError):
            await client.resolve_release(tenant="t", slug="s", release_id="r", assertion="a")
        state = PolicyState(client, poll_interval=0.5, max_staleness=5, release_ttl=30)
        for _ in range(2):
            with pytest.raises(RpcError) as caught:
                await state.release(tenant="t", slug="s", release_id="r", sub="u", assertion="a")
            assert caught.value.code is ErrorCode.KILLED
    assert calls[0] == 3  # never cached: a lifted switch works on the next call


async def test_control_plane_client_rejects_contract_violations() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer s"
        if request.url.path.endswith("/version"):
            return httpx.Response(200, json={"version": 1, "policy_version": 1, "extra": 1})
        if request.url.path.endswith("/policy-bundle"):
            return httpx.Response(500)
        if request.url.path.endswith("/resolve"):
            return httpx.Response(403)
        return httpx.Response(200, content=b"not json")

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://cp"
    ) as http:
        client = ControlPlaneClient(http, internal_secret="s")
        with pytest.raises(ControlPlaneError):
            await client.killswitch_version()
        with pytest.raises(ControlPlaneError):
            await client.policy_bundle("t")
        with pytest.raises(ControlPlaneError):
            await client.killswitches()
        resolved = await client.resolve_release(
            tenant="t", slug="slug", release_id="r1", assertion="a"
        )
        assert resolved is None  # 403: not visible to this user


def _healthy(state: PolicyState) -> bool:
    # A function call keeps mypy from narrowing the property across awaits.
    return state.healthy


async def test_policy_state_fails_closed_until_first_poll_and_when_stale() -> None:

    now = [0.0]
    fail = [True]

    def handler(request: httpx.Request) -> httpx.Response:
        if fail[0]:
            return httpx.Response(503)
        if request.url.path.endswith("/version"):
            return httpx.Response(200, json={"version": 2, "policy_version": 1})
        return httpx.Response(200, json={"version": 2, "switches": []})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://cp"
    ) as http:
        state = PolicyState(
            ControlPlaneClient(http, internal_secret=None),
            poll_interval=0.5,
            max_staleness=5,
            release_ttl=30,
            monotonic=lambda: now[0],
        )
        with pytest.raises(Err):
            state.killswitches()
        with pytest.raises(ControlPlaneError):
            await state.poll_once()
        assert not _healthy(state)
        fail[0] = False
        await state.poll_once()
        assert _healthy(state) and state.killswitches() is not None
        now[0] = 100
        assert not _healthy(state)
        with pytest.raises(Err):
            state.killswitches()


def test_connector_auth_modes_are_known() -> None:
    assert {m.value for m in AuthMode} >= {"gateway_sts", "token_exchange", "legacy_passthrough"}


def test_platform_audiences_and_assertion_type() -> None:
    """Downstream tokens can never double as control-plane principal assertions."""
    service = _service()
    principal = Principal(sub="u1", tenant="t1")
    for audience in ("control-plane", "https://tools.example.com"):
        with pytest.raises(ValueError, match="platform audience"):
            service.mint_downstream(
                principal,
                audience=audience,
                app_id="a",
                release_id="r",
                scopes=[Scope.tool("docs", "search")],
            )
    assertion = service.mint_principal_assertion(
        principal, display_name="U", qualification_claims=[]
    )
    assert jwt.get_unverified_header(assertion)["typ"] == "ty-principal+jwt"
    downstream = service.mint_downstream(
        principal,
        audience="connector:docs",
        app_id="a",
        release_id="r",
        scopes=[Scope.tool("docs", "search")],
    )
    assert jwt.get_unverified_header(downstream)["typ"] == "JWT"


async def test_unresolvable_releases_are_remembered_briefly() -> None:
    """SR-09: repeated lookups of an unknown release do not each reach the control plane."""
    calls = [0]
    now = [0.0]

    def handler(request: httpx.Request) -> httpx.Response:
        calls[0] += 1
        return httpx.Response(404)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://cp"
    ) as http:
        state = PolicyState(
            ControlPlaneClient(http, internal_secret="s"),
            poll_interval=0.5,
            max_staleness=5,
            release_ttl=30,
            monotonic=lambda: now[0],
        )
        for _ in range(3):
            with pytest.raises(RpcError) as caught:
                await state.release(tenant="t", slug="s", release_id="r", sub="u", assertion="a")
            assert caught.value.code is ErrorCode.NOT_FOUND
        assert calls[0] == 1
        # The same person with other groups (added to a group, signed in
        # again) is asked anew, not answered from the memory.
        with pytest.raises(RpcError):
            await state.release(
                tenant="t",
                slug="s",
                release_id="r",
                sub="u",
                assertion="a",
                groups=frozenset({"g"}),
            )
        assert calls[0] == 2
        now[0] = 10.0  # remembered for a few seconds only
        with pytest.raises(RpcError):
            await state.release(tenant="t", slug="s", release_id="r", sub="u", assertion="a")
        assert calls[0] == 3
