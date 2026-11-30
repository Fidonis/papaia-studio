# Rights-proof catalog seed

Mounted by `docker-compose.rights-proof.yml` as the control plane's catalog
seed (ADR-0035): the connectors `rp-paperless`, `rp-qdrant` and `rp-wiki`, all
`token_exchange` against the development Keycloak. The suite pins their read
tools through the API after sign-in; the seed carries connection fields only.
