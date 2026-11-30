# Local configuration (standalone Compose stack)

Config-as-code for `papaia-studio admin apply -f deploy/compose/config`. It is deliberately minimal:
the demo connector with synthetic data and the role mapping that matches the development
Keycloak realm. The control plane does not read these files itself, and the endpoints behind
`admin apply` are an open gap of release 0.1
([ADR-0018](../../../docs/adr/0018-integration-contract-alignment.md)).

Copy [`../../config-examples/`](../../config-examples/) for a production starting point
(Paperless/Qdrant/wiki connectors, data views, LLM catalog).
