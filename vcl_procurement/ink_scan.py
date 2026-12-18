"""Ink scan page: server side of the Desk page /app/ink-scan. Rules live in ink_scan_core.

Routes the page understands (also what the QRs carry):
  /app/ink-scan                      scan, type an ID, or find an ink by name
  /app/ink-scan/VCL-IC-2026-00042    one tin (purchase tin = Stock Container, counted tin = Physical Stock Unit)
  /app/ink-scan/ink/process-cyan     one colour, from its laminated ink card
  /app/ink-scan/mr/MAT-MR-2026-00123 the PO step for a Material Request (buyers)
  /app/ink-scan/cards                printable ink cards, 90 x 55 mm on A4

Site config (all optional):
  ink_room_warehouse      default "Ink Room - VCL" (shared with the Ink Room count page)
  ink_scan_post           1 = Issue and Move submit their Stock Entry; anything else leaves a draft
                          for a Stock Manager to submit. Default draft, so the first deploy posts nothing.
  ink_issue_expense_account  account for Material Issues; default the company's account numbered 5111.2
  ink_issue_work_orders   1 = offer "Work order" (Material Transfer for Manufacture to WIP)
  ink_wip_warehouse       default "Work In Progress - VCL"
  ink_brands              default ["Faha", "Farben", "LPC"]
  ink_colours             {item_code: colour name} where the item name does not give the colour
"""
import json

import frappe
from frappe.utils import nowdate, now_datetime, add_days, get_url

from vcl_procurement import ink_scan_core as core

EVENT = 'Ink Tin Event'
TIN_SOURCES = ('Stock Container', 'Physical Stock Unit')
DEFAULT_WIP = 'Work In Progress - VCL'


# ---------------------------------------------------------------- settings and gates

def _conf(key, default=None):
    value = frappe.conf.get(key)
    return default if value in (None, '') else value


def _room():
    from vcl_procurement.ink_count import _ink_room
    return _ink_room()


def _brands():
    return tuple(_conf('ink_brands') or core.DEFAULT_BRANDS)


def _posting():
    return str(_conf('ink_scan_post', '')).strip() == '1'


def _work_orders_on():
    return str(_conf('ink_issue_work_orders', '')).strip() == '1'


def _can():
    return core.access(frappe.get_roles())


def _gate(what='view'):
    can = _can()
    if not can.get(what):
        msg = {'issue': 'Only the Ink Issuer role (Peter) can issue ink.',
               'move': 'Only the Ink Issuer role (Peter) can move ink.',
               'buy': 'Only purchasing can raise the PO.'}.get(what, 'The Ink scan page is not available to your role.')
        frappe.throw(msg, frappe.PermissionError)
    if not frappe.db.exists('DocType', EVENT):
        frappe.throw('Deploy vcl_procurement and run migrate to install the Ink scan page.')
    return can


def _company():
    return frappe.db.get_value('Warehouse', _room(), 'company')


# ---------------------------------------------------------------- inks and colours

def _items():
    from vcl_procurement.tagged_stock import container_items
    codes = [i.name for i in container_items()]
    if not codes:
        return [], {}
    rows = frappe.get_all('Item', filters={'name': ['in', codes], 'has_variants': 0},
                          fields=['name', 'item_name', 'stock_uom', 'variant_of', 'has_batch_no', 'lead_time_days'],
                          limit_page_length=0)
    templates = {r.variant_of for r in rows if r.variant_of}
    names = {t.name: t.item_name for t in frappe.get_all('Item', filters={'name': ['in', sorted(templates)]},
                                                           fields=['name', 'item_name'])} if templates else {}
    return [dict(r) for r in rows], names


def _events(tin_ids=None, filters=None):
    f = dict(filters or {})
    if tin_ids is not None:
        if not tin_ids:
            return []
        f['tin_id'] = ['in', list(tin_ids)]
    return [dict(e) for e in frappe.get_all(EVENT, filters=f, fields=[
        'name', 'tin_id', 'event', 'event_at', 'by_user', 'item_code', 'colour', 'brand', 'purpose', 'job_card',
        'work_order', 'reason', 'collected_by', 'qty', 'stock_uom', 'to_warehouse', 'stock_entry', 'issued_at',
        'life_days', 'note'], order_by='event_at asc, creation asc', limit_page_length=0)]


def _gone_ids():
    """Tins issued or marked empty: no longer in the room, whatever their record says."""
    return set(frappe.get_all(EVENT, filters={'event': ['in', ['Issued', 'Empty']]}, pluck='tin_id',
                              limit_page_length=0))


def _room_tins(room, codes):
    """{item_code: [qty, ...]} for labelled tins in the room that have not been issued."""
    gone = _gone_ids()
    out = {}
    for r in frappe.get_all('Stock Container', filters={'warehouse': room, 'status': 'Arrival checked',
                                                        'item_code': ['in', codes]},
                            fields=['name', 'item_code', 'nominal_qty', 'received_qty'], limit_page_length=0):
        if r.name not in gone:
            out.setdefault(r.item_code, []).append(core.tin_qty(r) or 0)
    for u in frappe.get_all('Physical Stock Unit', filters={'warehouse': room, 'kind': 'Container',
                                                            'item_code': ['in', codes], 'status': 'Available'},
                            fields=['name', 'item_code', 'nominal_qty', 'observed_qty', 'quantity_known',
                                    'count_outcome', 'source_doctype', 'source_name'], limit_page_length=0):
        if u.name in gone or u.count_outcome == 'Not found' or u.source_doctype == 'Stock Container':
            continue
        out.setdefault(u.item_code, []).append(core.tin_qty(u) or 0)
    return out


def _colour_map(items=None, names=None):
    if items is None:
        items, names = _items()
    room = _room()
    codes = [i['name'] for i in items]
    if not codes:
        return {}
    bins = {b.item_code: b.actual_qty for b in frappe.get_all(
        'Bin', filters={'warehouse': room, 'item_code': ['in', codes]}, fields=['item_code', 'actual_qty'],
        limit_page_length=0)}
    levels = {r.parent: (r.warehouse_reorder_level, r.warehouse_reorder_qty) for r in frappe.get_all(
        'Item Reorder', filters={'parenttype': 'Item', 'parent': ['in', codes], 'warehouse': room},
        fields=['parent', 'warehouse_reorder_level', 'warehouse_reorder_qty'], limit_page_length=0)}
    return core.colours(items, bins, _room_tins(room, codes), levels, _brands(), _conf('ink_colours') or {}, names)


def _colour(key):
    c = _colour_map().get(core.slug(key))
    if not c:
        frappe.throw(f'No ink called {key} was found.')
    return c


def _colour_of_item(item_code):
    for c in _colour_map().values():
        if any(b['item_code'] == item_code for b in c['brands']):
            return c
    return None


# ---------------------------------------------------------------- one tin

def _find_tin(code):
    tid = core.tin_id(code)
    if not tid:
        frappe.throw('That is not a tin label. Tin IDs look like VCL-IC-2026-00042.')
    if frappe.db.exists('Stock Container', tid):
        r = frappe.db.get_value('Stock Container', tid, ['name', 'item_code', 'item_name', 'stock_uom', 'nominal_qty',
                                'received_qty', 'status', 'warehouse', 'supplier', 'purchase_order', 'received_on',
                                'supplier_lot', 'expiry_date', 'batch', 'purchase_receipt', 'company'], as_dict=True)
        return dict(r, source='Stock Container', id=tid)
    if frappe.db.exists('Physical Stock Unit', tid):
        r = frappe.db.get_value('Physical Stock Unit', tid, ['name', 'kind', 'item_code', 'material', 'stock_uom',
                                'nominal_qty', 'observed_qty', 'quantity_known', 'status', 'warehouse',
                                'supplier_name', 'supplier_lot', 'expiry_date', 'count_outcome', 'company'],
                                as_dict=True)
        if r.kind != 'Container':
            frappe.throw(f'{tid} is not an ink or chemical tin.')
        return dict(r, source='Physical Stock Unit', id=tid, item_name=r.material)
    frappe.throw(f'{tid} was not found. Check the label, or ask stores to register the tin.')


def _tin_view(tin):
    room = _room()
    events = _events([tin['id']])
    state = core.tin_state(tin, events, room)
    can = _can()
    held = core.tin_qty(tin)
    brand = core.brand_of(tin.get('item_name'), _brands())
    colour = _colour_of_item(tin.get('item_code')) if tin.get('item_code') else None
    return dict(tin=dict(id=tin['id'], source=tin['source'], item_code=tin.get('item_code'),
                         item_name=tin.get('item_name'), brand=brand, qty=held, stock_uom=tin.get('stock_uom'),
                         warehouse=tin.get('warehouse'), supplier=tin.get('supplier') or tin.get('supplier_name'),
                         purchase_order=tin.get('purchase_order'), received_on=str(tin.get('received_on') or '') or None,
                         supplier_lot=tin.get('supplier_lot'), expiry_date=str(tin.get('expiry_date') or '') or None),
                state=state, actions=core.actions(state, can), events=events, colour=colour, access=can)


@frappe.whitelist()
def tin_page(code):
    _gate()
    return _tin_view(_find_tin(code))


def _lock(tin):
    frappe.db.get_value(tin['source'], tin['id'], 'name', for_update=True)


def _done(request_id):
    request_id = str(request_id or '').strip()
    if not request_id or len(request_id) > 64:
        frappe.throw('Reload the page and try again.')
    name = frappe.db.get_value(EVENT, {'request_id': request_id}, 'name')
    return request_id, name


def _event(request_id, tin, event, **values):
    doc = frappe.get_doc(dict(doctype=EVENT, request_id=request_id, tin_id=tin['id'], tin_doctype=tin['source'],
                              event=event, event_at=now_datetime(), by_user=frappe.session.user,
                              item_code=tin.get('item_code'), company=tin.get('company') or _company(),
                              brand=core.brand_of(tin.get('item_name'), _brands()), **values))
    c = _colour_of_item(tin.get('item_code')) if tin.get('item_code') else None
    doc.colour = c['colour'] if c else None
    doc.insert(ignore_permissions=True)
    return doc


def _expense_account(company):
    acc = _conf('ink_issue_expense_account')
    if not acc:
        acc = frappe.db.get_value('Account', {'account_number': '5111.2', 'company': company, 'is_group': 0}, 'name')
    if not acc:
        frappe.throw('No account 5111.2 was found for ink issues. Set ink_issue_expense_account in site config.')
    return acc


def _batch(tin):
    if not frappe.db.get_value('Item', tin['item_code'], 'has_batch_no'):
        return None
    batch = tin.get('batch') or (tin['id'] if frappe.db.exists('Batch', tin['id']) else None)
    if not batch:
        frappe.throw(f'{tin["item_code"]} is batch-tracked and this tin has no batch. Issue it in ERPNext.')
    return batch


def _stock_entry(tin, entry_type, qty, remarks, to_warehouse=None, expense_account=None):
    company = tin.get('company') or _company()
    se = frappe.new_doc('Stock Entry')
    se.company = company
    se.stock_entry_type = entry_type
    se.purpose = entry_type
    se.posting_date = nowdate()
    se.remarks = remarks
    row = dict(item_code=tin['item_code'], qty=qty, transfer_qty=qty, uom=tin['stock_uom'],
               stock_uom=tin['stock_uom'], conversion_factor=1, s_warehouse=_room())
    if to_warehouse:
        row['t_warehouse'] = to_warehouse
    if expense_account:
        row['expense_account'] = expense_account
    batch = _batch(tin)
    if batch:
        row.update(batch_no=batch, use_serial_batch_fields=1)
    se.append('items', row)
    se.insert()
    if _posting():
        se.submit()
    return se


def _result(tin, message, se=None):
    out = _tin_view(_find_tin(tin['id']))
    out['message'] = message
    if se:
        out['stock_entry'] = dict(name=se.name, submitted=se.docstatus == 1)
    return out


@frappe.whitelist(methods=['POST'])
def issue(request_id, code, form):
    """Issue one tin: Material Issue to 5111.2 (job card or general use) or, when switched on, a
    Material Transfer for Manufacture to WIP. Safe to repeat with the same request_id."""
    _gate('issue')
    form = json.loads(form) if isinstance(form, str) else form
    request_id, done = _done(request_id)
    tin = _find_tin(code)
    if done:
        return _result(tin, 'Already issued.')
    _lock(tin)
    state = core.tin_state(tin, _events([tin['id']]), _room())
    if state['state'] != 'in_room':
        frappe.throw(f"{tin['id']} cannot be issued: {state['label']}.")
    try:
        plan = core.issue_plan(form, core.tin_qty(tin), _work_orders_on())
    except ValueError as e:
        frappe.throw(str(e))
    remarks = f"{plan['remarks']} · tin {tin['id']}"
    if plan['entry_type'] == 'Material Issue':
        se = _stock_entry(tin, 'Material Issue', plan['qty'], remarks,
                          expense_account=_expense_account(tin.get('company') or _company()))
    else:
        se = _stock_entry(tin, 'Material Transfer for Manufacture', plan['qty'], remarks,
                          to_warehouse=_conf('ink_wip_warehouse', DEFAULT_WIP))
        if frappe.db.exists('Work Order', plan['work_order']):
            se.db_set('work_order', plan['work_order'])
    purpose = {'job_card': 'Job card', 'general': 'General use', 'work_order': 'Work order'}[plan['purpose']]
    _event(request_id, tin, 'Issued', purpose=purpose, job_card=plan['job_card'], work_order=plan['work_order'],
           reason=plan['reason'], collected_by=plan['collected_by'], qty=plan['qty'], stock_uom=tin['stock_uom'],
           from_warehouse=_room(), to_warehouse=se.get('items')[0].get('t_warehouse'), stock_entry=se.name, note=plan['note'])
    what = plan['job_card'] or plan['work_order'] or ('general use: ' + plan['reason'])
    return _result(tin, f"Issued {plan['qty']:g} {tin['stock_uom']} to {what}.", se)


@frappe.whitelist(methods=['POST'])
def mark_empty(request_id, code, note=''):
    """An issued tin has run out. Moves no stock; records how long the tin lasted."""
    _gate('empty')
    request_id, done = _done(request_id)
    tin = _find_tin(code)
    if done:
        return _result(tin, 'Already marked empty.')
    _lock(tin)
    events = _events([tin['id']])
    state = core.tin_state(tin, events, _room())
    if state['state'] != 'issued':
        frappe.throw(f"Only an issued tin can be marked empty. {tin['id']}: {state['label']}.")
    issued = state['event']
    days = core.life_days(issued['event_at'], now_datetime())
    try:
        note = core._text(note, 'Note', 300)
    except ValueError as e:
        frappe.throw(str(e))
    _event(request_id, tin, 'Empty', issued_at=issued['event_at'], life_days=days, job_card=issued.get('job_card'),
           collected_by=issued.get('collected_by'), note=note)
    return _result(tin, f'Marked empty. This tin lasted {days} day{"" if days == 1 else "s"}.')


@frappe.whitelist(methods=['POST'])
def move(request_id, code, form):
    """Rare: transfer one tin out of the Ink Room, with a reason."""
    _gate('move')
    form = json.loads(form) if isinstance(form, str) else form
    request_id, done = _done(request_id)
    tin = _find_tin(code)
    if done:
        return _result(tin, 'Already moved.')
    _lock(tin)
    state = core.tin_state(tin, _events([tin['id']]), _room())
    if state['state'] != 'in_room':
        frappe.throw(f"{tin['id']} cannot be moved: {state['label']}.")
    try:
        plan = core.move_plan(form, core.tin_qty(tin), _room(), set(_warehouses()))
    except ValueError as e:
        frappe.throw(str(e))
    se = _stock_entry(tin, 'Material Transfer', plan['qty'], f"Tin {tin['id']} moved: {plan['reason']}",
                      to_warehouse=plan['to'])
    frappe.db.set_value(tin['source'], tin['id'], 'warehouse', plan['to'])
    _event(request_id, tin, 'Moved', qty=plan['qty'], stock_uom=tin['stock_uom'], from_warehouse=_room(),
           to_warehouse=plan['to'], stock_entry=se.name, reason=plan['reason'])
    return _result(tin, f"Moved to {plan['to']}.", se)


def _warehouses():
    return frappe.get_all('Warehouse', filters={'company': _company(), 'is_group': 0, 'disabled': 0},
                          pluck='name', order_by='name asc', limit_page_length=0)


# ---------------------------------------------------------------- the scan home and one colour

@frappe.whitelist()
def home():
    can = _gate()
    cmap = _colour_map()
    collectors = frappe.get_all(EVENT, filters={'event': 'Issued', 'collected_by': ['is', 'set']},
                                pluck='collected_by', order_by='creation desc', limit_page_length=200)
    return dict(access=can, warehouse=_room(), posting=_posting(), work_orders=_work_orders_on(),
                reasons=list(core.GENERAL_REASONS), collectors=list(dict.fromkeys(collectors))[:30],
                warehouses=[w for w in _warehouses() if w != _room()] if can['move'] else [],
                colours=sorted(({k: c[k] for k in ('key', 'colour', 'qty', 'tins', 'uom', 'state')}
                                for c in cmap.values()), key=lambda c: c['colour'].casefold()))


@frappe.whitelist()
def search(q):
    _gate()
    return core.find(_colour_map(), q)


def _open_orders(codes):
    if not codes:
        return []
    mr = frappe.get_all('Material Request Item', filters={'item_code': ['in', codes], 'docstatus': ['<', 2]},
                        fields=['parent', 'item_code', 'qty', 'ordered_qty', 'docstatus'], limit_page_length=0)
    heads = {}
    if mr:
        for h in frappe.get_all('Material Request', filters={'name': ['in', sorted({m.parent for m in mr})],
                                                             'material_request_type': 'Purchase'},
                                fields=['name', 'status', 'transaction_date', 'owner'], limit_page_length=0):
            if h.status not in ('Stopped', 'Cancelled', 'Ordered', 'Received', 'Transferred', 'Issued'):
                heads[h.name] = h
    mr = [dict(m, transaction_date=heads[m.parent].transaction_date, owner=heads[m.parent].owner)
          for m in mr if m.parent in heads]
    po = frappe.get_all('Purchase Order Item', filters={'item_code': ['in', codes], 'docstatus': ['<', 2]},
                        fields=['parent', 'item_code', 'qty', 'received_qty', 'docstatus'], limit_page_length=0)
    pheads = {}
    if po:
        for h in frappe.get_all('Purchase Order', filters={'name': ['in', sorted({p.parent for p in po})]},
                                fields=['name', 'status', 'transaction_date', 'supplier'], limit_page_length=0):
            if h.status not in ('Closed', 'Cancelled', 'Completed', 'Delivered', 'On Hold'):
                pheads[h.name] = h
    po = [dict(p, transaction_date=pheads[p.parent].transaction_date, supplier=pheads[p.parent].supplier)
          for p in po if p.parent in pheads]
    return core.open_orders(mr, po)


def _life(colour):
    rows = frappe.get_all(EVENT, filters={'event': 'Empty', 'colour': colour['colour']},
                          fields=['brand', 'issued_at', 'event_at'], order_by='event_at desc', limit_page_length=10)
    return core.life_summary([dict(brand=r.brand, issued_at=r.issued_at, emptied_at=r.event_at) for r in rows])


@frappe.whitelist()
def ink_page(key):
    can = _gate()
    c = _colour(key)
    codes = [b['item_code'] for b in c['brands']]
    last = frappe.get_all(EVENT, filters={'event': 'Issued', 'item_code': ['in', codes]},
                          fields=['tin_id', 'event_at', 'job_card', 'reason', 'collected_by'],
                          order_by='event_at desc', limit_page_length=1)
    return dict(colour=c, open=_open_orders(codes), life=_life(c), last_issue=last[0] if last else None,
                access=can, warehouse=_room(), brands_any=core.ANY_BRAND,
                default_qty=c['reorder_qty'] or None)


# ---------------------------------------------------------------- Reorder

def _default_item(c):
    """The brand item a request names when any brand will do: the one bought last, else the one
    with most stock, else the first."""
    codes = [b['item_code'] for b in c['brands']]
    last = frappe.get_all('Purchase Order Item', filters={'item_code': ['in', codes], 'docstatus': 1},
                          fields=['item_code'], order_by='creation desc', limit_page_length=1)
    if last:
        return last[0].item_code
    return max(c['brands'], key=lambda b: b['qty'])['item_code'] if c['brands'] else None


@frappe.whitelist(methods=['POST'])
def reorder(key, form, force=0):
    """Raise a Material Request for a colour. Refuses with the open requests and orders unless
    force=1, so a second press does not duplicate an order already in hand."""
    can = _gate('reorder')
    form = json.loads(form) if isinstance(form, str) else form
    c = _colour(key)
    codes = [b['item_code'] for b in c['brands']]
    open_now = _open_orders(codes)
    if open_now and not int(force or 0):
        return dict(raised=None, open=open_now, access=can)
    brand_items = {b['brand']: b['item_code'] for b in c['brands'] if b['brand'] != '-'}
    try:
        plan = core.reorder_plan(form, brand_items, _default_item(c), nowdate())
    except ValueError as e:
        frappe.throw(str(e))
    room = _room()
    need = plan['needed_by'] or add_days(nowdate(), 7)
    item = frappe.db.get_value('Item', plan['item_code'], ['item_name', 'stock_uom'], as_dict=True)
    mr = frappe.new_doc('Material Request')
    mr.material_request_type = 'Purchase'
    mr.company = _company()
    mr.transaction_date = nowdate()
    mr.schedule_date = need
    mr.set_warehouse = room
    mr.append('items', dict(item_code=plan['item_code'], item_name=item.item_name, qty=plan['qty'],
                            uom=item.stock_uom, stock_uom=item.stock_uom, conversion_factor=1,
                            warehouse=room, schedule_date=need,
                            description=f"{c['colour']} - {plan['description']}"))
    mr.insert()
    mr.submit()
    return dict(raised=dict(name=mr.name, qty=plan['qty'], brand=plan['brand'], item_code=plan['item_code'],
                            note=plan['note']), open=open_now, access=can)


# ---------------------------------------------------------------- PO step (Radhika, Tanuj)

def _last_buys(codes):
    out = {}
    for code in codes:
        rows = frappe.get_all('Purchase Order Item', filters={'item_code': code, 'docstatus': 1},
                              fields=['parent', 'stock_uom_rate', 'rate', 'conversion_factor'],
                              order_by='creation desc', limit_page_length=1)
        if rows:
            r = rows[0]
            po = frappe.db.get_value('Purchase Order', r.parent, ['supplier', 'transaction_date', 'currency'],
                                     as_dict=True)
            out[code] = dict(supplier=po.supplier, date=po.transaction_date, currency=po.currency,
                             rate=r.stock_uom_rate or (r.rate / (r.conversion_factor or 1)), po=r.parent)
    return out


@frappe.whitelist()
def po_page(mr):
    """Per Material Request line of ink: each brand's stock, last price and lead time."""
    can = _gate('buy')
    doc = frappe.get_doc('Material Request', mr)
    doc.check_permission('read')
    items, names = _items()
    cmap = _colour_map(items, names)
    lead = {i['name']: i.get('lead_time_days') for i in items}
    lines = []
    for row in doc.items:
        c = next((c for c in cmap.values() if any(b['item_code'] == row.item_code for b in c['brands'])), None)
        if not c:
            continue
        wanted = core.ANY_BRAND if 'ANY BRAND' in (row.description or '').upper() else (
            core.brand_of(row.item_name, _brands()) or core.ANY_BRAND)
        codes = [b['item_code'] for b in c['brands']]
        lines.append(dict(row=row.name, item_code=row.item_code, qty=row.qty, ordered_qty=row.ordered_qty,
                          uom=row.stock_uom, description=row.description, colour=c['colour'], stock=c['qty'],
                          wanted=wanted, options=core.supplier_options(c['brands'], _last_buys(codes), lead, wanted)))
    return dict(mr=doc.name, status=doc.status, docstatus=doc.docstatus, owner=doc.owner,
                transaction_date=str(doc.transaction_date), lines=lines, access=can)


@frappe.whitelist(methods=['POST'])
def make_po(mr, picks):
    """A draft Purchase Order from the request, with each ink line on the brand picked and its
    supplier. picks: {mr_row: item_code}; all picks must share one supplier. Nothing is submitted."""
    _gate('buy')
    picks = json.loads(picks) if isinstance(picks, str) else picks
    if not isinstance(picks, dict) or not picks:
        frappe.throw('Pick a brand for each ink.')
    page = po_page(mr)
    by_row = {l['row']: l for l in page['lines']}
    suppliers = set()
    chosen = {}
    for row, code in picks.items():
        line = by_row.get(row)
        opt = next((o for o in (line or {}).get('options', []) if o['item_code'] == code), None)
        if not opt:
            frappe.throw('Pick one of the brands listed for each ink.')
        if not opt.get('supplier'):
            frappe.throw(f"{opt['item_name']} has never been bought, so there is no supplier to use. Raise this PO in ERPNext.")
        suppliers.add(opt['supplier'])
        chosen[row] = opt
    if len(suppliers) != 1:
        frappe.throw('These brands come from different suppliers. Raise one PO per supplier in ERPNext.')
    from erpnext.stock.doctype.material_request.material_request import make_purchase_order
    po = make_purchase_order(mr)
    po.supplier = suppliers.pop()
    keep = []
    for it in po.items:
        opt = chosen.get(it.material_request_item)
        if not opt:
            continue
        if it.item_code != opt['item_code']:
            item = frappe.db.get_value('Item', opt['item_code'], ['item_name', 'description', 'stock_uom'], as_dict=True)
            it.item_code, it.item_name, it.uom, it.stock_uom, it.conversion_factor = (
                opt['item_code'], item.item_name, item.stock_uom, item.stock_uom, 1)
        if opt.get('rate'):
            it.rate = opt['rate']
        keep.append(it)
    if not keep:
        frappe.throw('Nothing left on this request to order.')
    po.items = keep
    po.insert()
    return dict(name=po.name, supplier=po.supplier, submitted=False)


# ---------------------------------------------------------------- ink cards

@frappe.whitelist()
def cards(keys=None):
    """Printable ink cards, 90 x 55 mm, ten to an A4 sheet. One card per colour; the QR opens
    /app/ink-scan/ink/<colour>. No balance is printed: scanning shows the live stock."""
    _gate()
    keys = json.loads(keys) if isinstance(keys, str) and keys.startswith('[') else keys
    cmap = _colour_map()
    chosen = [cmap[k] for k in (keys or sorted(cmap, key=lambda k: cmap[k]['colour'].casefold())) if k in cmap]
    from vcl_procurement.reel_intake import _qr
    from frappe.utils import escape_html as esc
    cells = []
    for c in chosen:
        brands = ' · '.join(esc(b['brand']) for b in c['brands'] if b['brand'] != '-') or esc(c['brands'][0]['item_code'])
        cells.append(
            f'<div class="ic"><div class="ic-t"><div class="ic-n">{esc(c["colour"])}</div>'
            f'<div class="ic-b">{brands}</div><div class="ic-f">{esc(_room())}<br>Scan for stock and reorder</div></div>'
            f'<img class="ic-q" src="{_qr("/app/ink-scan/ink/" + c["key"])}" alt=""></div>')
    css = ('@page{size:A4;margin:10mm}body{margin:0;font-family:Arial,sans-serif;color:#000}'
           '.sheet{display:grid;grid-template-columns:90mm 90mm;gap:4mm;justify-content:center}'
           '.ic{box-sizing:border-box;width:90mm;height:55mm;border:0.3mm dashed #888;border-radius:2mm;padding:4mm;'
           'display:flex;gap:3mm;align-items:center;break-inside:avoid}'
           '.ic-t{flex:1;display:flex;flex-direction:column;gap:2mm}.ic-n{font-size:16pt;font-weight:800;line-height:1.1}'
           '.ic-b{font-size:10pt;font-weight:600}.ic-f{font-size:7.5pt;color:#444}.ic-q{width:36mm;height:36mm}')
    return dict(html=f'<!doctype html><html><head><meta charset="utf-8"><title>Ink cards</title><style>{css}</style>'
                     f'</head><body><div class="sheet">{"".join(cells)}</div></body></html>',
                count=len(cells), url=get_url('/app/ink-scan/cards'))
