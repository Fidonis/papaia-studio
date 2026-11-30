// Service worker that must never be registered (worker-src 'none', opaque origin).
self.addEventListener("fetch", () => undefined);
