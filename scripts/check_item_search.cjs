// Checks public/js/item_search.js without a browser: node scripts/check_item_search.cjs
const fs = require('fs'), path = require('path'), vm = require('vm'), assert = require('assert');
const src = fs.readFileSync(path.join(__dirname, '../vcl_procurement/public/js/item_search.js'), 'utf8');
const STD = 'erpnext.controllers.queries.item_query';

function load(found) {
  const calls = [], forms = [];
  const frappe = {
    call(o, ...rest) { calls.push([o, ...rest]); return Promise.resolve({ message: /stores_labels/.test(o.method) ? found : 'done' }); },
    ui: { form: { on: (dt) => forms.push(dt) } }, utils: { escape_html: (x) => x },
  };
  const window = { frappe };
  const ctx = vm.createContext({ window, frappe });
  vm.runInContext(src, ctx);
  const once = frappe.call;
  vm.runInContext(src, ctx);
  assert.strictEqual(frappe.call, once, 'must not wrap twice');
  return { frappe, calls, forms };
}
const link = (args) => ({ method: 'frappe.desk.search.search_link', args: Object.assign({ doctype: 'Item' }, args), callback: 1 });
const scan = (code, action) => ({ method: 'vcl_stores', freeze: true, args: { action: action || 'lookup', code, skip: 'S' } });

(async () => {
  let t = load({ rows: [] });
  const sent = (o) => { t.calls.length = 0; t.frappe.call(o); return t.calls[0][0]; };
  const ours = 'vcl_procurement.item_search.item_link', theirs = 'frappe.desk.search.search_link';
  assert.strictEqual(sent(link({ txt: '300 duplex', query: STD })).method, ours);
  assert.strictEqual(sent(link({ txt: '300 duplex', query: STD })).callback, 1);
  assert.strictEqual(sent(link({ txt: 'duplex' })).method, theirs);
  assert.strictEqual(sent(link({ txt: '300 duplex', query: 'vcl_compass.api.item_search.desk_item_query' })).method, theirs);
  assert.strictEqual(sent(link({ txt: '300 duplex', start: 10 })).method, theirs);
  assert.strictEqual(sent(link({ txt: 'a b', doctype: 'Customer' })).method, theirs);
  t.calls.length = 0; t.frappe.call('ping', { a: 1 }); assert.deepStrictEqual(t.calls[0], ['ping', { a: 1 }]);
  assert.deepStrictEqual(t.forms, ['Stores Lookup', 'Stores Issue']);

  const r1 = { rows: [{ code: 'VCL-RL-2026-03195' }] };
  t = load(r1); await t.frappe.call(scan('3195', 'resolve'));
  assert.strictEqual(t.calls[0][0].args.for_issue, 1);
  assert.deepStrictEqual(Object.assign({}, t.calls[1][0].args), { action: 'resolve', code: 'VCL-RL-2026-03195', skip: 'S' });
  t = load(r1); await t.frappe.call(scan('VCL-RL-2026-03195')); assert.strictEqual(t.calls.length, 1);
  t = load({ exact: 1, rows: r1.rows }); await t.frappe.call(scan('NP-305-45')); assert.strictEqual(t.calls[1][0].args.code, 'NP-305-45');
  t = load({ rows: [] }); await t.frappe.call(scan('zzz')); assert.strictEqual(t.calls[1][0].args.code, 'zzz');
  t = load(r1); await t.frappe.call({ method: 'vcl_stores', args: { action: 'draft_issue', name: 'x' } }); assert.strictEqual(t.calls.length, 1);
  console.log('item_search.js: all checks pass');
})().catch((e) => { console.error(e); process.exit(1); });
