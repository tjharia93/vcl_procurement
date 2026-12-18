/* VCL Stock app: a way back to the app's home screen when a page runs inside the installed app.
 *
 * Loaded on Desk (app_include_js) and on /scan and /receive. It does nothing in a normal browser
 * tab. In the installed app it points the www pages' header link at /stock-app, and on Desk adds a
 * small "Stock home" button, because Desk's own home is not the stock app's home.
 */
(function () {
  var standalone = (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) ||
    window.navigator.standalone === true;
  if (!standalone || location.pathname.replace(/\/$/, '') === '/stock-app') return;

  function run() {
    var link = document.querySelector('header a[href="/compass/"], header a[data-stock-home]');
    if (link) { link.href = '/stock-app'; link.textContent = 'Stock home'; return; }
    if (location.pathname.indexOf('/app') !== 0 || document.getElementById('vcl-stock-home')) return;
    var a = document.createElement('a');
    a.id = 'vcl-stock-home'; a.href = '/stock-app'; a.textContent = '\u2302 Stock home';
    a.setAttribute('style', 'position:fixed;left:12px;bottom:calc(12px + env(safe-area-inset-bottom));' +
      'z-index:1030;background:#2B3990;color:#fff;font:600 14px/1 -apple-system,"Segoe UI",Roboto,Arial,sans-serif;' +
      'padding:10px 14px;border-radius:999px;text-decoration:none;box-shadow:0 2px 8px rgba(0,0,0,.25)');
    document.body.appendChild(a);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', run); else run();
})();
