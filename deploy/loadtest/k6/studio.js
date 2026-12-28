// Load test of a papaia Studio stack (C1, docs/operations/high-availability.md).
//
// One iteration is what a person does when using an app: open the catalog,
// launch an app, read synthetic data through the demo connector and write
// one row into the app's store. Every request goes through the public
// reverse proxy, exactly as a browser sends it (session cookie plus CSRF
// header). Only synthetic users and the demo connector's synthetic data are
// used; never run this against a production identity provider.
//
// Environment:
//   PUBLIC_URL        shell origin (default https://papaia-studio.localhost)
//   USER_PASSWORD     password of the development users (required)
//   USERS             comma-separated user names (default: the Q1-Q4 dev users)
//   INSECURE_TLS      "1" to accept the local proxy CA (development only)
//   PROFILE           smoke | load | hold | soak (default load), see `profiles` below
//   PEAK_VUS          peak of `load` and `hold` (default 30)
//
// Thresholds (the pass criteria of the sizing table): p95 of RPC and API
// calls below 500 ms, error rate below 0.5 %.
import http from 'k6/http';
import { check, fail, sleep } from 'k6';
import { Rate, Trend } from 'k6/metrics';
import encoding from 'k6/encoding';

const PUBLIC_URL = __ENV.PUBLIC_URL || 'https://papaia-studio.localhost';
const PASSWORD = __ENV.USER_PASSWORD || '';
const USERS = (__ENV.USERS || 'q1-builder,q2-builder,q3-builder,q4-reviewer,q4-reviewer-2,data-owner')
  .split(',')
  .map((u) => u.trim())
  .filter((u) => u.length > 0);

const errors = new Rate('studio_errors');
const rpcDuration = new Trend('studio_rpc_duration', true);
const apiDuration = new Trend('studio_api_duration', true);

// Peak of the load and hold profiles; the sizing method raises it in steps of 10.
const PEAK = Number(__ENV.PEAK_VUS || '30');

const profiles = {
  smoke: [{ duration: '30s', target: 2 }],
  // Rises to the peak over three minutes and leaves it at once: its p95 covers the
  // whole rise, not the peak alone.
  load: [
    { duration: '1m', target: Math.min(10, PEAK) },
    { duration: '3m', target: PEAK },
    { duration: '1m', target: 0 },
  ],
  // Stays at the peak for four of five minutes.
  hold: [
    { duration: '30s', target: PEAK },
    { duration: '4m', target: PEAK },
    { duration: '30s', target: 0 },
  ],
  soak: [
    { duration: '2m', target: 20 },
    { duration: '30m', target: 20 },
    { duration: '2m', target: 0 },
  ],
};

export const options = {
  scenarios: {
    use_app: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: profiles[__ENV.PROFILE || 'load'] || profiles.load,
      gracefulRampDown: '30s',
    },
  },
  thresholds: {
    studio_rpc_duration: ['p(95)<500'],
    studio_api_duration: ['p(95)<500'],
    studio_errors: ['rate<0.005'],
  },
  insecureSkipTLSVerify: __ENV.INSECURE_TLS === '1',
  // Sign-in redirects are followed by hand (the development IdP is plain http).
  maxRedirects: 0,
  summaryTrendStats: ['avg', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
};

function uuid() {
  const hex = '0123456789abcdef';
  let out = '';
  for (let i = 0; i < 32; i += 1) out += hex[Math.floor(Math.random() * 16)];
  return out;
}

function csrf(jar) {
  const cookies = jar.cookiesForURL(PUBLIC_URL);
  const values = cookies['__Host-ty_csrf'];
  return values && values.length > 0 ? values[0] : '';
}

function headers(jar, method) {
  const h = {
    Accept: 'application/json',
    'Content-Type': 'application/json',
    Origin: PUBLIC_URL,
    'X-Papaia-Studio-CSRF': csrf(jar),
  };
  if (method !== 'GET') h['Idempotency-Key'] = uuid();
  return h;
}

function api(jar, method, path, body) {
  const res = http.request(method, `${PUBLIC_URL}${path}`, body === undefined ? null : JSON.stringify(body), {
    headers: headers(jar, method),
    jar,
    tags: { kind: 'api', route: path.replace(/[0-9a-f-]{8,}/g, ':id') },
  });
  apiDuration.add(res.timings.duration);
  return res;
}

function signIn(user) {
  // Authorization code flow through the development Keycloak login form.
  const jar = new http.CookieJar();
  const start = http.get(`${PUBLIC_URL}/gw/v1/auth/login?return_to=/catalog`, { jar, tags: { kind: 'signin' } });
  const login = start.headers.Location;
  if (!login) fail(`sign-in of ${user}: no redirect to the IdP (${start.status})`);
  const page = http.get(login, { tags: { kind: 'signin' } });
  const match = /<form[^>]*action="([^"]+)"/.exec(page.body || '');
  if (!match) fail(`sign-in of ${user}: no login form (${page.status})`);
  // The IdP marks its cookies Secure on plain http; forward them by hand.
  const idpCookies = Object.entries(page.cookies)
    .map(([name, values]) => `${name}=${values[0].value}`)
    .join('; ');
  const action = match[1].replace(/&amp;/g, '&');
  const posted = http.post(action, { username: user, password: PASSWORD }, {
    headers: { Cookie: idpCookies },
    tags: { kind: 'signin' },
  });
  const callback = posted.headers.Location;
  if (!callback) fail(`sign-in of ${user}: credentials refused (${posted.status})`);
  const landing = http.get(callback, { jar, tags: { kind: 'signin' } });
  if (landing.status !== 302) fail(`sign-in of ${user}: callback answered ${landing.status}`);
  return jar;
}

const MANIFEST = (slug) => `apiVersion: papaia-studio/v1
kind: App
metadata:
  slug: ${slug}
  name: Load test notes
  team: purchasing
  purpose: Load test of a papaia Studio stack with synthetic data
spec:
  runtime: static
  entry: index.html
  visibility: {reach: private}
  permissions:
    - {kind: store, tables: [notes]}
    - {kind: tool, connector: demo, tools: [search_customers], access: read}
  store:
    tables:
      - name: notes
        class: internal
        columns: [{name: text, type: text}]
`;

const INDEX = '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Load</title></head><body><main>load</main></body></html>';

// One private app per user, published once before the test.
export function setup() {
  if (!PASSWORD) fail('USER_PASSWORD is required');
  const apps = {};
  for (const user of USERS) {
    const jar = signIn(user);
    const slug = `load-${user.replace(/[^a-z0-9]/g, '')}-${uuid().slice(0, 8)}`;
    const created = api(jar, 'POST', '/api/v1/apps', {
      slug,
      name: 'Load test notes',
      team: 'purchasing',
      files: [
        { path: 'papaia-studio.yaml', content_base64: encoding.b64encode(MANIFEST(slug)) },
        { path: 'index.html', content_base64: encoding.b64encode(INDEX) },
      ],
    });
    if (created.status !== 201) fail(`setup: app for ${user} not created (${created.status})`);
    const appId = created.json('id');
    const release = api(jar, 'POST', `/api/v1/apps/${appId}/releases`, { draft: 'main' });
    if (release.status >= 300) fail(`setup: release for ${user} failed (${release.status})`);
    apps[user] = { appId, slug };
  }
  return { apps };
}

const sessions = {};

export default function (data) {
  const user = USERS[(__VU - 1) % USERS.length];
  if (!sessions[user]) sessions[user] = signIn(user);
  const jar = sessions[user];
  const { appId, slug } = data.apps[user];

  const catalog = api(jar, 'GET', '/api/v1/apps/catalog');
  const launch = api(jar, 'GET', `/api/v1/apps/${slug}/launch`);
  const releaseId = launch.status === 200 ? launch.json('release_id') : '';
  const frameRes = api(jar, 'POST', '/gw/v1/frames', { app_slug: slug, version: releaseId });
  const frame = frameRes.status === 201 ? frameRes.json('frame') : undefined;

  const call = (method, params) => {
    const res = http.post(`${PUBLIC_URL}/gw/v1/rpc`, JSON.stringify({
      v: 1,
      id: uuid().slice(0, 12),
      app_id: appId,
      app_slug: slug,
      version: releaseId,
      method,
      params,
      frame,
    }), { headers: headers(jar, 'POST'), jar, tags: { kind: 'rpc', method } });
    rpcDuration.add(res.timings.duration);
    try {
      return res.status === 200 && res.json('ok') === true;
    } catch {
      return false;
    }
  };

  const read = call('data.call', { connector: 'demo', tool: 'search_customers', args: { query: 'a' } });
  const write = call('store.insert', { table: 'notes', rows: [{ text: `load ${__VU}-${__ITER}` }] });

  const passed = check(null, {
    'catalog 200': () => catalog.status === 200,
    'launch 200': () => launch.status === 200,
    'frame 201': () => frameRes.status === 201,
    'demo connector read ok': () => read,
    'store insert ok': () => write,
  });
  errors.add(!passed);
  sleep(1);
}

export function handleSummary(summary) {
  return {
    stdout: JSON.stringify({
      rpc_p95_ms: summary.metrics.studio_rpc_duration && summary.metrics.studio_rpc_duration.values['p(95)'],
      api_p95_ms: summary.metrics.studio_api_duration && summary.metrics.studio_api_duration.values['p(95)'],
      error_rate: summary.metrics.studio_errors && summary.metrics.studio_errors.values.rate,
      iterations: summary.metrics.iterations && summary.metrics.iterations.values.count,
      max_vus: summary.metrics.vus_max && summary.metrics.vus_max.values.max,
    }, null, 2) + '\n',
    'summary.json': JSON.stringify(summary, null, 2),
  };
}
