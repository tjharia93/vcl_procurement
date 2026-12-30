/* Any-word item search on Desk.
 *
 * 1. Every Item field: "300 duplex 1000" finds DUPLEX-REEL-1000-300. The form's own filters still apply.
 *    Fields with their own search (selling forms, Reel Count) are left alone.
 * 2. The scan box on Stores Lookup and Stores Issue: suggestions while typing, and part labels such as 3195.
 *    A full label or a scan goes straight through. If several labels match, the user picks one.
 *
 * Server side: vcl_procurement/item_search.py (read only).
 */
(function () {
  if (window.vcl_item_search_on || !window.frappe || !frappe.call) return;
  // The same flag as the site's earlier Client Scripts, so the two never run on top of each other.
  window.vcl_item_search_on = true;

  var ITEM_QUERIES = ['erpnext.controllers.queries.item_query', 'erpnext.manufacturing.doctype.bom.bom.item_query'];
  var base = frappe.call;

  function full(code) { return /^(VCL-.+-\d{5}|TEST-.+-\d{3})$/i.test(code) || code.indexOf('/') >= 0; }
  function isItemSearch(o) {
    var a = o.args;
    return o.method === 'frappe.desk.search.search_link' && a && a.doctype === 'Item' &&
      /[^\s_-][\s_-]+[^\s_-]/.test(a.txt || '') && !Number(a.start || 0) &&
      (!a.query || ITEM_QUERIES.indexOf(a.query) >= 0);
  }
  function isScan(o) {
    var a = o.args, code = a && String(a.code || '').trim();
    return o.method === 'vcl_stores' && !!code && (a.action === 'lookup' || a.action === 'resolve') && !full(code);
  }
  function labels(txt, issue) {
    return base.call(frappe, { method: 'vcl_procurement.item_search.stores_labels', args: { txt: txt, for_issue: issue ? 1 : 0 } })
      .then(function (r) { return (r && r.message) || { rows: [] }; });
  }

  frappe.call = function (opts) {
    var self = this, rest = Array.prototype.slice.call(arguments, 1);
    function pass(o) { return base.apply(self, [o].concat(rest)); }
    if (!opts || typeof opts !== 'object') return pass(opts);
    if (isItemSearch(opts)) return pass(Object.assign({}, opts, { method: 'vcl_procurement.item_search.item_link' }));
    if (isScan(opts)) {
      var code = String(opts.args.code).trim();
      var go = function (c) { return pass(Object.assign({}, opts, { args: Object.assign({}, opts.args, { code: c }) })); };
      return labels(code, opts.args.action === 'resolve').then(function (m) {
        if (m.exact || !m.rows.length) return go(code);
        if (m.rows.length === 1) return go(m.rows[0].code);
        return pick(m, code).then(go);
      });
    }
    return pass(opts);
  };

  function esc(x) { return frappe.utils.escape_html(x === null || x === undefined ? '' : String(x)); }
  function row(r) {
    var unit = { Kg: 'kg', Tonne: 'tonnes' }[r.uom] || r.uom || '';
    var left = r.is_item ? 'Item' : r.qty > 0
      ? Number(r.qty).toLocaleString('en-GB', { maximumFractionDigits: 3 }) + ' ' + unit : r.note || 'None in stock';
    return '<div style="font-weight:600">' + esc(r.code) + '</div><div style="font-size:13px">' + esc(r.item_name) +
      '</div><div class="text-muted" style="font-size:12.5px">' +
      esc([left, (r.warehouse || '').replace(' - VCL', '')].filter(Boolean).join(' \u00b7 ')) + '</div>';
  }
  function pick(m, txt) {
    return new Promise(function (done) {
      var dlg = new frappe.ui.Dialog({ title: 'Which one?', fields: [{ fieldtype: 'HTML', fieldname: 'list' }] });
      dlg.fields_dict.list.$wrapper.html('<div class="text-muted" style="margin-bottom:8px">' + (m.more ? 'First ' : '') + m.rows.length +
        ' matches for "' + esc(txt) + '"' + (m.more ? '. Type more to narrow it.' : '') + '</div>' +
        m.rows.map(function (r, i) {
          return '<button type="button" class="btn btn-default btn-block" style="text-align:left;white-space:normal;min-height:48px;margin-bottom:6px" data-i="' + i + '">' + row(r) + '</button>';
        }).join(''));
      dlg.$wrapper.on('click', '[data-i]', function () {
        var c = m.rows[Number(this.getAttribute('data-i'))].code;
        dlg.hide();
        done(c);
      });
      dlg.show();
    });
  }

  function suggest(frm) {
    var inp = frm.fields_dict.scan && frm.fields_dict.scan.$input;
    if (!inp || inp.data('any')) return;
    inp.data('any', 1).attr('autocomplete', 'off');
    var holder = inp.parent().css('position', 'relative'), timer, turn = 0;
    var box = $('<div style="display:none;position:absolute;left:0;right:0;top:100%;z-index:50;max-height:340px;overflow:auto;' +
      'background:var(--fg-color,#fff);border:1px solid var(--border-color);border-radius:8px;box-shadow:var(--shadow-md)"></div>').appendTo(holder);
    function hide() { turn++; clearTimeout(timer); box.hide(); }
    // The scan field sends itself half a second after typing stops. Only a full label may do that;
    // part text waits for Enter or a pick.
    holder[0].addEventListener('input', function (e) {
      if (e.target !== inp[0]) return;
      hide();
      var txt = (inp.val() || '').trim(), me = turn;
      if (full(txt)) return;
      e.stopImmediatePropagation();
      if (txt.length < 2) return;
      timer = setTimeout(function () {
        labels(txt, frm.doctype === 'Stores Issue').then(function (m) {
          if (me !== turn || !m.rows.length) return;
          box.html(m.rows.map(function (r) {
            return '<div data-code="' + esc(r.code) + '" style="padding:8px 12px;cursor:pointer;border-bottom:1px solid var(--border-color)">' + row(r) + '</div>';
          }).join('') + (m.more ? '<div class="text-muted" style="padding:8px 12px">More match. Keep typing.</div>' : '')).show();
        });
      }, 250);
    }, true);
    inp.on('change blur', hide).on('keydown', function (e) { if (e.key === 'Escape') hide(); });
    // Keep the cursor in the box, so a tap on a suggestion does not first send the part-typed text.
    box.on('mousedown', function (e) { e.preventDefault(); }).on('click', '[data-code]', function () {
      var c = this.getAttribute('data-code');
      hide();
      inp.val(c).trigger('change');
    });
  }
  ['Stores Lookup', 'Stores Issue'].forEach(function (dt) { frappe.ui.form.on(dt, { refresh: suggest }); });
})();
