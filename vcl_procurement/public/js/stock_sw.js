/* VCL Stock app service worker, served at /stock-sw.js (scope: the whole site).
 *
 * It caches nothing and touches no API call. It only answers page loads: straight from the
 * network, and with a short "no connection" page when the phone is offline, so the installed
 * app never shows Chrome's dinosaur. Everything else goes to the network untouched.
 */
var OFFLINE = '<!doctype html><html lang="en"><head><meta charset="utf-8">' +
  '<meta name="viewport" content="width=device-width, initial-scale=1">' +
  '<meta name="theme-color" content="#2B3990"><title>VCL Stock</title>' +
  '<style>body{margin:0;font:16px/1.4 -apple-system,"Segoe UI",Roboto,Arial,sans-serif;background:#F4F6FA;color:#1C1E2E}' +
  'header{background:#2B3990;color:#fff;padding:14px 16px;font-weight:700;font-size:18px}' +
  'main{max-width:560px;margin:0 auto;padding:24px 16px}h1{font-size:20px;margin:0 0 8px}' +
  'p{color:#5A5F7A}button{font:inherit;font-weight:600;width:100%;margin-top:16px;padding:14px;border:0;' +
  'border-radius:10px;background:#2B3990;color:#fff}</style></head><body><header>VCL Stock</header><main>' +
  '<h1>No connection</h1><p>This phone is not online, so ERPNext can\'t be reached. Nothing you scanned ' +
  'was lost: anything not yet saved was never sent. Check Wi-Fi or data, then try again.</p>' +
  '<button onclick="location.reload()">Try again</button></main></body></html>';

self.addEventListener('install', function () { self.skipWaiting(); });
self.addEventListener('activate', function (e) { e.waitUntil(self.clients.claim()); });

self.addEventListener('fetch', function (e) {
  if (e.request.mode !== 'navigate' || e.request.method !== 'GET') return;
  e.respondWith(fetch(e.request).catch(function () {
    return new Response(OFFLINE, { status: 503, headers: { 'Content-Type': 'text/html; charset=utf-8' } });
  }));
});
