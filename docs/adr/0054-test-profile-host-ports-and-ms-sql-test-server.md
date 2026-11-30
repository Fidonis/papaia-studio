---
status: accepted
date: 2026-11-16
decision-makers: papaia Studio maintainers
consulted: clean-room verification of release 0.2; ADR-0039, ADR-0050, ADR-0051
informed: operators, contributors running the MS SQL and mail tests
---

# Host ports of test-only services and a working MS SQL test server

## Context and problem statement

The clean-room verification of release 0.2 started the Compose profile `mssql-test` for the
first time on a fresh volume and found that it could not serve its purpose:

1. `sqlservr` carries the file capability `cap_net_bind_service=ep`. With `cap_drop: [ALL]` the
   capability is not in the bounding set, and the kernel refuses to execute such a file (`EPERM`):
   the container restarted forever.
2. With `user: "10001:0"` SQL Server resolved its system and log directories against `/` and
   failed on the read-only root filesystem.
3. `mssql` and `mailpit` publish host ports for tests, but sit only on the internal network
   `connectors`. Docker publishes no port of a container that is only on internal networks, so
   neither port was reachable from the host (the deploy test only checked that `ports` was set).
4. The gateway's MS SQL driver validates the server certificate and host name (ADR-0051). The
   test server used its own self-signed certificate, so the real-server test could not pass.
5. The driver passed the host as `server`, which python-tds deprecates with a
   `DeprecationWarning`; under the test suite's strict warning filter every connection failed.

## Decision drivers

- The hardening baseline (no added capabilities, read-only root, no egress for internal services)
  stays the rule for everything that can run in a deployment.
- The driver test must exercise the production TLS path, not a relaxed one.
- Test-only exceptions must be visible and pinned by tests.

## Considered options

- Add `NET_BIND_SERVICE` to `mssql` only, a non-internal network `testhost` for the two test-only
  services with host ports, and a throw-away test CA.
- Build a derived SQL Server image without the file capability: an image to maintain and rebuild
  for every cumulative update.
- Run the tests inside the Compose network instead of on the host: the gateway's test suite runs
  on the host in CI and locally; a containerised test runner is a larger change.
- Allow `trust_server_certificate=true` for tests: the driver refuses it on purpose; a test-only
  bypass would test a path production never takes.

## Decision outcome

Chosen option: the first one.

- `mssql` gets `cap_add: [NET_BIND_SERVICE]` and runs as `10001:10001`. It is the only added
  capability in the stack; `deploy/tests/test_compose_hardening.py` allows it for exactly this
  service and only while it is in the profile `mssql-test`.
- A network `testhost` (not internal) carries the published ports of `mailpit` (profile `dev`) and
  `mssql` (profile `mssql-test`). The deploy test pins its members to exactly these two. Both are
  synthetic test servers; a non-internal bridge also gives them outbound access, which is accepted
  for test profiles and never applies to a deployment service.
- `make mssql-test-up` runs `deploy/compose/mssql/make-test-cert.sh`, which creates a test CA and
  a certificate for `localhost`, `127.0.0.1` and `mssql` under `deploy/compose/mssql/tls/`
  (ignored by Git). `mssql.conf` loads it; tests name the CA in
  `PAPAIA_STUDIO_TEST_MSSQL_CA_FILE`.
- The driver passes the host as `dsn`. The real-server test ignores only the deprecation warnings
  that python-tds's TLS module raises through pyOpenSSL's X509 accessors.

### Consequences

- Good, because the MS SQL driver test now runs against a real server with certificate and host
  name validation, and the mail sink's web view works as documented.
- Good, because the exceptions are named in one place and pinned by tests.
- Bad, because python-tds still uses pyOpenSSL accessors that pyOpenSSL deprecates; a pyOpenSSL
  release that removes them breaks host-name validation in the driver. The dependency update
  review has to watch for it.
- Neutral: the SQL Server image is amd64 only; on arm64 hosts it runs under emulation and starts
  more slowly.
