// Service worker of the shell origin (contract C2, ADR-0042).
//
// Purpose: a page opened without a connection shows /offline.html in plain
// words instead of the browser's error page (ADR-0063). It caches static
// files only: the content-hashed /assets/ files, the icons, the web app
// manifest, the runtime config and the kit stylesheet the offline page is
// drawn with (KIT_CSS, versioned and immutable). Documents are never cached: the gateway
// renders each one in the kit frame for the signed-in person (ADR-0084), so a
// cached document would show a frame of another moment or person. App bundles
// are never cached, so apps cannot start offline.
//
// It never touches /gw/ or /api/ (sessions, app data, attachments), never
// non-GET requests and never another origin, so no app data and no answer
// of the gateway ever lands in its cache. App bundles live on the
// user-content origin, which this worker cannot see; the sandboxed app frame
// has an opaque origin and cannot register a worker of its own.
"use strict";

const CACHE = "papaia-studio-shell-v4";
const OFFLINE = "/offline.html";
const KIT_CSS = "/_kit/0.6.0/css/papaia-kit.css";
const STATIC = new Set([
  KIT_CSS,
  "/favicon.svg",
  "/manifest.webmanifest",
  "/config.json",
  "/offline.css",
  "/icon-192.png",
  "/icon-512.png",
  "/icon-maskable-512.png",
  "/apple-touch-icon.png",
]);
const MAX_ASSETS = 300;

function precache() {
  return caches
    .open(CACHE)
    .then((cache) => cache.addAll([OFFLINE, "/offline.css", KIT_CSS, "/favicon.svg"]))
    .catch(() => undefined);
}

self.addEventListener("install", (event) => {
  event.waitUntil(precache().then(() => self.skipWaiting()));
});

// Signing out empties every cache of the origin (src/lib/deviceData.ts); the
// page then asks to keep the offline page again. Only pages of this origin
// can post here, and the message carries nothing but its type.
self.addEventListener("message", (event) => {
  const data = event.data;
  if (data === null || typeof data !== "object" || data.type !== "papaia-studio:precache") return;
  event.waitUntil(precache());
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))))
      .then(() => self.clients.claim()),
  );
});

function cacheable(url) {
  if (url.origin !== self.location.origin) return false;
  if (url.pathname.startsWith("/gw/") || url.pathname.startsWith("/api/")) return false;
  return url.pathname.startsWith("/assets/") || STATIC.has(url.pathname);
}

async function trim(cache) {
  const keys = await cache.keys();
  const assets = keys.filter((request) => new URL(request.url).pathname.startsWith("/assets/"));
  for (const request of assets.slice(0, Math.max(0, assets.length - MAX_ASSETS))) await cache.delete(request);
}

async function networkFirst(request, key) {
  const cache = await caches.open(CACHE);
  try {
    const response = await fetch(request);
    if (response.ok && response.type === "basic") await cache.put(key, response.clone());
    return response;
  } catch (error) {
    const cached = await cache.match(key);
    if (cached !== undefined) return cached;
    throw error;
  }
}

async function navigate(request) {
  try {
    // Straight to the network: a document is never put into the cache.
    return await fetch(request);
  } catch {
    const cache = await caches.open(CACHE);
    const page = await cache.match(OFFLINE);
    if (page !== undefined) return page;
    return new Response("<!doctype html><title>Offline</title><p>Keine Verbindung. / No connection.</p>", {
      status: 503,
      headers: { "Content-Type": "text/html; charset=utf-8" },
    });
  }
}

async function cacheFirst(request) {
  const cache = await caches.open(CACHE);
  const cached = await cache.match(request);
  if (cached !== undefined) return cached;
  const response = await fetch(request);
  if (response.ok && response.type === "basic") {
    await cache.put(request, response.clone());
    await trim(cache);
  }
  return response;
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/gw/") || url.pathname.startsWith("/api/")) return;
  if (request.mode === "navigate") {
    // Documents come from the gateway; without a connection, the offline page.
    event.respondWith(navigate(request));
    return;
  }
  if (!cacheable(url)) return;
  event.respondWith(url.pathname.startsWith("/assets/") ? cacheFirst(request) : networkFirst(request, url.pathname));
});
