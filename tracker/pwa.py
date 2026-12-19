"""Installable app bits: manifest, service worker (served from the site root so it
controls every page) and the offline page."""
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.templatetags.static import static

SW = """
const CACHE = 'shoebae-v0.1.0';
const SHELL = [%(shell)s];
self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET' || new URL(req.url).origin !== location.origin) return;
  const url = new URL(req.url);
  if (url.pathname.startsWith('/static/')) {
    e.respondWith(caches.match(req).then(hit => hit || fetch(req).then(res => {
      const copy = res.clone(); caches.open(CACHE).then(c => c.put(req, copy)); return res;
    })));
    return;
  }
  if (req.mode === 'navigate') {
    // Pages are private and always fresh: network only. Offline, show the quick-add page.
    e.respondWith(fetch(req).catch(() => caches.match('/offline/')));
  }
});
"""


def service_worker(request):
    shell = ["/offline/", static("tracker/app.css"), static("tracker/app.js"), static("tracker/htmx.min.js"),
             static("tracker/icons/icon.svg")]
    body = SW % {"shell": ", ".join(f"'{s}'" for s in shell)}
    resp = HttpResponse(body, content_type="application/javascript")
    resp["Service-Worker-Allowed"] = "/"
    resp["Cache-Control"] = "no-cache"
    return resp


def manifest(request):
    return JsonResponse({
        "name": "ShoeBae - reseller tracker",
        "short_name": "ShoeBae",
        "description": "Track pairs, listings, sales and real profit after fees.",
        "start_url": "/dashboard/",
        "scope": "/",
        "display": "standalone",
        "background_color": "#0f1115",
        "theme_color": "#0f1115",
        "icons": [
            {"src": static("tracker/icons/icon.svg"), "sizes": "any", "type": "image/svg+xml", "purpose": "any"},
            {"src": static("tracker/icons/icon-192.png"), "sizes": "192x192", "type": "image/png"},
            {"src": static("tracker/icons/icon-512.png"), "sizes": "512x512", "type": "image/png"},
        ],
        "shortcuts": [
            {"name": "Add a pair", "url": "/pairs/new/?quick=1"},
            {"name": "Scan a box", "url": "/scan/"},
        ],
    }, content_type="application/manifest+json")


def offline(request):
    return render(request, "tracker/offline.html")
