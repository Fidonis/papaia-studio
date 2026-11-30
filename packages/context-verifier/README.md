# papaia-studio-context-verifier

Verifies the app context assertion that the papaia Studio gateway adds to tool calls on
connectors with `auth_mode` `token_exchange` or `legacy_passthrough`:

```
X-Papaia-Studio-Context: <compact JWS, ES256, typ papaia-studio-context+jwt>
```

The bearer token still decides what the person may do. The assertion only says which app and
release asked, bound to that exact bearer token, that person and one tool, for at most 60 seconds.
See `docs/connectors/context-assertion.md` and ADR-0034 / ADR-0046.

```python
from papaia_studio_context_verifier import ContextError, ContextVerifier

verifier = ContextVerifier(issuer=ISSUER, audience="mcp-docs", jwks=jwks_document)
try:
    context = verifier.verify(
        request.headers.get("x-papaia-studio-context", ""),
        bearer_token=bearer,
        bearer_sub=claims["sub"],
        tool="search_documents",
    )
except ContextError as exc:
    log.info("app context refused: %s", exc.code)  # the code never contains token material
```

`vectors/v1.json` holds the shared test vectors (fixed P-256 test key, public half only). Every
implementation of the check must return the expected verdict for every case.
