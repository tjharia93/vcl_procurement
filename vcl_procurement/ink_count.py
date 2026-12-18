"""Ink Room count: server side of the Desk page /app/ink-room-count. Posts no stock.

Three tabs, all on the functions the Compass and existing-stock pages already use, so the IDs
(VCL-IC series), Physical Stock Unit records, registrations and labels are the same:
1. Register: tagged_stock register, one tagging sheet per Register press.
2. Tick: existing_stock record_sheet (present / not found / held, with a sign-off name).
3. Book: existing_stock set_item and prepare_draft (opening), or the lines for a new Stock
   Reconciliation when the books already hold the ink in the Ink Room.

Access (Tanuj, 15/12/2026): Peter and Gloria count, Book is Tanuj only.
- Register and Tick: Stock Manager, System Manager, Stock User (Tanuj, 16/12/2026) or the Ink Room
  Counter role. This page only
  reaches ink and chemical containers in the Ink Room (site config `ink_room_warehouse`,
  default "Ink Room - VCL"), whoever uses it.
- Book: unchanged. Stock Manager plus the approver list (`tagged_stock_item_approvers`).
Every other check (company and warehouse read, item group, expiry, stale versions, row locks,
caller-made IDs) is the existing functions' own.
"""
import json

import frappe
from frappe.utils import nowdate

from vcl_procurement import ink_count_core as core
from vcl_procurement import existing_stock_core as sheet_rules
from vcl_procurement import tagged_stock, existing_stock
from vcl_procurement.tagged_stock import UNIT, REG, FIELDS, _validate, _warehouse, _company
from vcl_procurement.existing_stock import SHEET, DRAFT, _sheet_regs, _approvers, _spec

NOTICE = 'Counting posts no stock. Stock moves only when Tanuj submits a draft in ERPNext.'
UNIT_FIELDS = FIELDS + ['count_outcome', 'counted_on', 'count_signed_by', 'count_sheet',
                        'stock_draft', 'stock_draft_status', 'active_movement']


def _ink_room():
    return frappe.conf.get('ink_room_warehouse') or core.DEFAULT_INK_ROOM


def _count_gate():
    if not core.access(frappe.get_roles(), frappe.session.user, _approvers())['count']:
        frappe.throw('The Ink Room count needs the Stock User, Ink Room Counter or Stock Manager role.', frappe.PermissionError)
    for dt in (UNIT, REG, SHEET):
        if not frappe.db.exists('DocType', dt):
            frappe.throw('Deploy vcl_procurement and run migrate to install the Ink Room count.')


def _book_gate():
    tagged_stock._gate()
    existing_stock._approver()


def _place():
    """(company, warehouse) of the Ink Room, with the caller's read permission checked."""
    name = _ink_room()
    if not frappe.db.exists('Warehouse', name):
        frappe.throw(f'Warehouse {name} was not found. Set ink_room_warehouse in site config.')
    company = frappe.get_doc('Warehouse', name).company
    _company(company)
    _warehouse(name, company)
    return company, name


def _ink_sheet(sheet):
    """The sheet's registrations, refused unless every one is an Ink Room container registration."""
    regs = _sheet_regs(sheet)
    room = _ink_room()
    if any(not core.in_scope(r.kind, r.warehouse, room) for r in regs):
        frappe.throw(f'This page only handles ink and chemical tins registered in {room}.', frappe.PermissionError)
    return regs


def _units(filters):
    return [dict(u) for u in frappe.get_list(UNIT, filters=filters, fields=UNIT_FIELDS, order_by='name asc',
                                               limit_page_length=0)]


def _public(u):
    """A unit as the page shows it. An unknown quantity stays unknown."""
    out = {k: u.get(k) for k in ('name', 'registration', 'material', 'item_code', 'stock_uom', 'nominal_qty',
                                 'fill_state', 'status', 'warehouse', 'count_outcome', 'counted_on',
                                 'count_signed_by', 'stock_draft', 'stock_draft_status', 'supplier_name',
                                 'supplier_lot', 'expiry_date')}
    out['observed_qty'] = u.get('observed_qty') if u.get('quantity_known') else None
    out['modified'] = str(u.get('modified'))
    out['spec'] = _spec(dict(u, kind='Container', observed_qty=out['observed_qty']))
    return out


# ---------------------------------------------------------------- page data (read only)

@frappe.whitelist()
def count_page():
    """Everything Register and Tick need: inks, the Ink Room sheets and their tins. Read only."""
    _count_gate()
    company, room = _place()
    regs = frappe.get_list(REG, filters={'warehouse': room, 'kind': 'Container'},
                           fields=['name', 'observed_on', 'creation'], order_by='creation desc', limit_page_length=500)
    units = _units({'registration': ['in', [r.name for r in regs]]}) if regs else []
    sheets = {}
    for r in regs:
        key = sheet_rules.sheet_key(r.name)
        s = sheets.setdefault(key, dict(reference=key, observed_on=str(r.observed_on), units=[]))
        s['observed_on'] = min(s['observed_on'], str(r.observed_on))
    for u in units:
        sheets[sheet_rules.sheet_key(u['registration'])]['units'].append(_public(u))
    out = []
    for s in sheets.values():
        s['summary'] = sheet_rules.sheet_summary(s['units'])
        out.append(s)
    out.sort(key=lambda s: (s['observed_on'], s['reference']), reverse=True)
    # Per ink: book stock in the Ink Room, what labelled tins hold, and what no tin holds yet.
    # Counters see this; they never have to say whether stock is in the books.
    gone = _gone()
    room_units = [u for u in _units({'warehouse': room, 'kind': 'Container'}) if u['name'] not in gone]
    tins = core.tin_totals(room_units, _po_tins(room, room_units))
    found = tagged_stock.container_items()
    balances = _balances(room, {i.name for i in found})
    items = []
    for i in found:
        t = tins.get(i.name) or dict(tins=0, qty=0, unknown=0)
        items.append(dict(name=i.name, item_name=i.item_name, stock_uom=i.stock_uom, tins=t['tins'],
                          unknown_tins=t['unknown'], **core.split((balances.get(i.name) or {}).get('qty'), t['qty'])))
    return dict(company=company, warehouse=room, today=nowdate(), user=frappe.session.user,
                access=core.access(frappe.get_roles(), frappe.session.user, _approvers()),
                items=sorted(items, key=lambda i: (i['item_name'] or i['name']).casefold()),
                sheets=out, notice=NOTICE)


# ---------------------------------------------------------------- 1. Register

@frappe.whitelist(methods=['POST'])
def register_group(form, physically_verified=0):
    """Register one group of tins of one ink and give it one tagging sheet.

    Safe to repeat: the same form and batch rebuild the same references, and the existing
    register() returns the saved tins for a reference it already holds. One request, one
    transaction: if any tin is refused, none is registered.
    """
    _count_gate()
    form = json.loads(form) if isinstance(form, str) else form
    if not isinstance(form, dict):
        frappe.throw('Enter the tins to register.')
    company, room = _place()
    from vcl_procurement.container_tracking import _item
    item = _item(form.get('item_code'))
    form = dict(form, item_name=item.item_name, stock_uom=item.stock_uom)
    plans = _validate(core.group_plans, form, company, room, nowdate())
    done = [tagged_stock._register(ref, p, physically_verified) for ref, p in plans]
    sheet = sheet_rules.sheet_key(plans[0][0])
    return dict(sheet=sheet, reused=all(d['reused'] for d in done),
                units=[_public(u) for d in done for u in d['units']], stock_posted=False)


@frappe.whitelist()
def labels(sheet, format='label', name=None):
    """Container labels for one sheet (or one tin of it): 100 x 30 mm labels, or A4."""
    _count_gate()
    regs = _ink_sheet(sheet)
    rows = []
    for r in regs:
        rows += tagged_stock._registration_units(r.name)
    if name:
        rows = [r for r in rows if r['name'] == name]
    if not rows:
        frappe.throw('No tins on this sheet to print.')
    from vcl_procurement.reel_intake import _qr
    from vcl_procurement.inventory_labels import container_labels_html
    from urllib.parse import quote
    for r in rows:
        # The tin label opens the Ink scan page for that tin (18/12/2026).
        r['qr_uri'] = _qr('/app/ink-scan/' + quote(r['name'], safe=''))
    return dict(html=_validate(container_labels_html, [dict(r, item_name=r['material']) for r in rows], format))


# ---------------------------------------------------------------- 2. Tick

@frappe.whitelist(methods=['POST'])
def tick(sheet_id, sheet, signed_by, signed_on, rows):
    """Record each tin as present, not found or held, with the name of who checked."""
    _count_gate()
    _ink_sheet(sheet)
    out = existing_stock._record_sheet(sheet_id, sheet, signed_by, signed_on, rows)
    return dict(out, units=[_public(u) for u in out['units']])


# ---------------------------------------------------------------- 3. Book (Tanuj)

def _balances(room, codes):
    """{item_code: {qty, valuation_rate}} in the Ink Room, from the Bins."""
    if not codes:
        return {}
    return {b.item_code: dict(qty=b.actual_qty, valuation_rate=b.valuation_rate)
            for b in frappe.get_list('Bin', filters={'item_code': ['in', sorted(codes)], 'warehouse': room},
                                     fields=['item_code', 'actual_qty', 'valuation_rate'], limit_page_length=0)}


def _gone():
    """Tins issued or marked empty on the Ink scan page: they have left the room."""
    if not frappe.db.exists('DocType', 'Ink Tin Event'):
        return set()
    return set(frappe.get_all('Ink Tin Event', filters={'event': ['in', ['Issued', 'Empty']]}, pluck='tin_id',
                              limit_page_length=0))


def _po_tins(room, units):
    """Labelled purchase tins (Stock Container) in the Ink Room whose Purchase Receipt is submitted,
    so their contents are in the books: {item_code: {tins, qty}}. A purchase tin registered again
    in the count is left out here; the count already holds it."""
    rows = frappe.get_list('Stock Container', filters={'warehouse': room, 'status': 'Arrival checked'},
                           fields=['name', 'item_code', 'nominal_qty', 'received_qty', 'purchase_receipt'],
                           limit_page_length=0)
    receipts = sorted({r.purchase_receipt for r in rows if r.purchase_receipt})
    booked = set(frappe.get_list('Purchase Receipt', filters={'name': ['in', receipts], 'docstatus': 1},
                                 pluck='name', limit_page_length=0)) if receipts else set()
    counted = {u.get('source_name') for u in units if u.get('source_doctype') == 'Stock Container'}
    gone = _gone()
    out = {}
    for r in rows:
        if r.purchase_receipt not in booked or r.name in counted or r.name in gone:
            continue
        t = out.setdefault(r.item_code, dict(tins=0, qty=0.0))
        t['tins'] += 1
        t['qty'] += float(r.received_qty or r.nominal_qty or 0)
    return out


def _ink_codes():
    return {i.name for i in tagged_stock.container_items()}


def _book_rows():
    company, room = _place()
    units = _units({'warehouse': room, 'kind': 'Container'})
    po = _po_tins(room, units)
    balances = {k: v for k, v in _balances(room, _ink_codes() | {u['item_code'] for u in units if u.get('item_code')}).items()
                if v.get('qty')}
    codes = sorted({u['item_code'] for u in units if u.get('item_code')} | set(balances) | set(po))
    items = {}
    if codes:
        for i in frappe.get_list('Item', filters={'name': ['in', codes]},
                                 fields=['name', 'item_name', 'stock_uom', 'has_batch_no'], limit_page_length=0):
            items[i.name] = dict(i)
    return company, room, core.book_rows(units, items, balances, po)


@frappe.whitelist()
def book_page():
    """Per ink: tins counted, kg counted, kg in the books, and the way into the books. Read only."""
    _book_gate()
    company, room, rows = _book_rows()
    return dict(company=company, warehouse=room, today=nowdate(), rows=rows,
                notice=existing_stock.NOTICE)


def _row(rows, item_code, route):
    row = next((r for r in rows if r['item_code'] == item_code), None)
    if not row:
        frappe.throw(f'{item_code} has no counted tins in the Ink Room.')
    if row['route'] != route or row['blockers']:
        frappe.throw('<br>'.join([f'{item_code}: {row["route"]}.'] + row['blockers']))
    return row


@frappe.whitelist(methods=['POST'])
def book_opening(request_id, item_code, rate, posting_date):
    """An ink the books do not hold in the Ink Room: mark its tins missing from the books, then
    prepare the existing draft Opening Stock reconciliation. Never submits."""
    _book_gate()
    if frappe.db.exists(DRAFT, request_id):
        saved = frappe.get_doc(DRAFT, request_id)
        saved.check_permission('read')
        return dict(name=request_id, voucher_doctype=saved.voucher_doctype, voucher_name=saved.voucher_name,
                    reused=True, stock_posted=False)
    _, _, rows = _book_rows()
    row = _row(rows, item_code, 'Opening')
    linked = existing_stock.set_item(row['units'], item_code, 'Missing from books')['units']
    units = [dict(name=u['name'], modified=str(u['modified'])) for u in linked]
    return existing_stock.prepare_draft(request_id, 'Opening', units, posting_date, {item_code: rate})


@frappe.whitelist(methods=['POST'])
def reconcile_lines(item_codes):
    """Inks the books already hold in the Ink Room: mark their tins as in the books and return
    the lines for a new Stock Reconciliation (counted quantity at today's rate). Saves no voucher;
    the page opens an unsaved Stock Reconciliation for Tanuj to check, save and submit."""
    _book_gate()
    codes = json.loads(item_codes) if isinstance(item_codes, str) else item_codes
    if not isinstance(codes, list) or not codes:
        frappe.throw('Choose at least one ink to reconcile.')
    company, room, rows = _book_rows()
    chosen = [_row(rows, code, 'Reconcile') for code in sorted(set(codes))]
    lines = _validate(core.reconciliation_lines, chosen, room)
    for row in chosen:
        existing_stock.set_item(row['units'], row['item_code'], 'In books')
    held = [dict(item_code=r['item_code'], held=r['held'], held_qty=r['held_qty']) for r in chosen if r['held']]
    return dict(company=company, warehouse=room, posting_date=nowdate(), lines=lines, held=held, stock_posted=False)
