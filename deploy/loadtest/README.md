# Load test and sizing

`k6/studio.js` drives a running papaia Studio stack the way people use it:
sign in through the identity provider, open the catalog, launch an app, start
a frame, read synthetic data from the demo connector (`data.call`) and write
one row into the app store (`store.insert`). All requests go through the public
reverse proxy. It uses only the synthetic development users and the demo
connector; **never run it against an installation with real people's data or a
production identity provider.**

## Run

The script needs the demo connector registered with its pinned tools; a fresh
development stack does not have it, and `setup()` then fails with
`attribute_required` (unknown tools count as the highest class). Register it
once with the end-to-end test that does exactly that:

```sh
cd tests/e2e && PAPAIA_STUDIO_E2E_BASE_URL=https://papaia-studio.localhost \
  npx playwright test --project=full-stack-chromium full-stack/full-stack.spec.ts \
  -g "admin registers the demo connector"
```

```sh
# development stack (deploy/compose, profile dev) must be up
make loadtest                                  # PROFILE=load, about 5 minutes
make loadtest LOADTEST_PROFILE=smoke           # 30 seconds, 2 virtual users
make loadtest LOADTEST_PROFILE=soak            # 34 minutes, 20 virtual users
```

`make loadtest` runs the pinned k6 image
(`grafana/k6:1.3.0@sha256:3ddc8b1a…`) on the host network with
`PUBLIC_URL`, `USER_PASSWORD` (from `deploy/compose/.env`,
`PAPAIA_STUDIO_DEV_USER_PASSWORD`) and `INSECURE_TLS=1` for the local proxy CA.
`setup()` publishes one private app per user before the virtual users start.
Results: a JSON summary on stdout and the full k6 summary in
`deploy/loadtest/k6/summary.json` (git-ignored).

Pass criteria (k6 thresholds; k6 exits non-zero when one fails):

| Metric | Threshold |
|---|---|
| `studio_rpc_duration` p95 (RPC through gateway, policy, connector or store) | < 500 ms |
| `studio_api_duration` p95 (catalog, launch, frames) | < 500 ms |
| `studio_errors` (any failed check per iteration) | < 0.5 % |

Rate limits apply per person: with many virtual users per development user the
gateway answers `429` by design. Keep `vus / users` below the per-person RPC
limit, or add synthetic users to the development realm.

## Sizing

The table is the reporting format for measured results. **No value has been
measured yet**; the figures in `docs/operations/installation.md` (pilot, ≤ 500
users: 4 vCPU, 8 GB RAM) are an estimate, not a measurement. Fill a row only
from a real run, and record stack version, host and k6 summary file with it.

| Topology | Hardware | Peak virtual users | RPC p95 | API p95 | Error rate | Status |
|---|---|---|---|---|---|---|
| Compose, one host, 1 gateway | 4 vCPU / 8 GB | – | – | – | – | not measured |
| Compose, one host, 1 gateway | 8 vCPU / 16 GB | – | – | – | – | not measured |
| Helm, 3 nodes, 2 gateway + Redis | 3 × 4 vCPU / 8 GB | – | – | – | – | not measured |
| Helm, 3 nodes, 3 gateway + HPA + Redis | 3 × 8 vCPU / 16 GB | – | – | – | – | not measured |

A laptop measurement (not a sizing row: 30 virtual users pass, 40 fail on RPC p95, gateway
CPU-bound) is recorded with per-service CPU and memory in
[docs/operations/high-availability.md](../../docs/operations/high-availability.md#laptop-measurement-2026-11-16).
`LOADTEST_PEAK_VUS` (default 30) sets the peak of `PROFILE=load` for the stepwise search.

Method: run `PROFILE=load` three times per topology, take the median of the
three p95 values, and raise virtual users in steps of 10 until a threshold
fails; the last passing step is the row's "peak virtual users". LLM backends
are excluded: `llm.chat` latency belongs to the model server, not the platform.
