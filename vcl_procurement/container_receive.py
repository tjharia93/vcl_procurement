"""Scan-to-receive for ink and chemical containers (the /receive page). Posts no stock.

A scan marks one Stock Container "Arrival checked" with the nominal pack and the lot, expiry,
date and warehouse of the last container checked on the same order. The draft Purchase Receipt
is still made by the Server Script method vcl_container_make_receipt (Stock Manager only), and
a person submits it in Desk. Rules live in container_receive_core.
"""
import frappe
from frappe import _
from frappe.utils import nowdate, now_datetime
from vcl_procurement import container_receive_core as core
from vcl_procurement.container_core import allocation_key, capture
from vcl_procurement.container_tracking import FIELDS, _data, _item

NOTICE = 'Scanning posts no stock. Stock is posted when the draft Purchase Receipt is submitted.'


def _gate():
    if not core.RECEIVE_ROLES.intersection(frappe.get_roles()):
        frappe.throw(_('Receiving containers is not available to your role.'), frappe.PermissionError)


def _po(po):
    if not po or not frappe.db.exists('Purchase Order', po):
        frappe.throw(_('Purchase Order {0} was not found.').format(po))
    doc = frappe.get_doc('Purchase Order', po)
    if doc.docstatus != 1:
        frappe.throw(_('Use a submitted Purchase Order.'))
    return doc


def _all_rows(po):
    rows = frappe.get_all('Stock Container', filters={'purchase_order': po}, fields=FIELDS + ['checked_at'],
                          order_by='name asc', limit_page_length=0)
    return [dict(_data(r), checked_at=r.get('checked_at')) for r in rows]


def _lines(doc, rows):
    lines = []
    for row in doc.items:
        try:
            item = _item(row.item_code)
        except frappe.PermissionError:
            raise
        except frappe.ValidationError:
            continue
        key = allocation_key(doc.name, row.name)
        mine = [r for r in rows if r.get('allocation') == key and r.get('status') != 'Replaced']
        lines.append(dict(po_detail=row.name, item_code=row.item_code, item_name=row.item_name,
                          stock_uom=item.stock_uom, ordered_stock_qty=row.stock_qty, warehouse=row.warehouse,
                          registered=bool(mine), containers=mine,
                          expiry_required=bool(item.get('has_expiry_date') or item.get('shelf_life_in_days'))))
    return lines


def _page(doc, focus=None):
    rows = _all_rows(doc.name)
    first_wh = next((r.warehouse for r in doc.items if r.warehouse), '')
    return dict(po=doc.name, supplier_name=doc.supplier_name or doc.supplier, company=doc.company,
                lines=_lines(doc, rows), progress=core.progress(rows),
                defaults=core.defaults(rows, nowdate(), first_wh), focus=focus,
                can_finish=bool(core.FINISH_ROLES.intersection(frappe.get_roles())),
                warehouses=frappe.get_all('Warehouse', filters={'company': doc.company, 'disabled': 0, 'is_group': 0},
                                          pluck='name', limit_page_length=0),
                notice=NOTICE)


@frappe.whitelist()
def receive_page(po=None, code=None):
    """The receiving screen for an order, or for the order of a scanned container label."""
    _gate()
    focus = None
    if code:
        uid = core.container_id(code)
        if not uid or not frappe.db.exists('Stock Container', uid):
            frappe.throw(_(core.MESSAGES['not_found']))
        focus = uid
        po = frappe.db.get_value('Stock Container', uid, 'purchase_order')
    return _page(_po(po), focus)


def _scanned(po, code):
    uid = core.container_id(code)
    if not uid or not frappe.db.exists('Stock Container', uid):
        return None, None
    frappe.db.sql('select name from `tabPurchase Order` where name=%s for update', (po,))
    frappe.db.sql('select name from `tabStock Container` where name=%s for update', (uid,))
    return uid, frappe.get_doc('Stock Container', uid)


def _refuse(state, doc, po):
    message = core.MESSAGES[state].format(po=doc.purchase_order if doc else '',
                                          receipt=doc.purchase_receipt if doc else '')
    return dict(ok=False, state=state, message=message, container=_data(doc) if doc else None,
                progress=core.progress(_all_rows(po)))


@frappe.whitelist(methods=['POST'])
def arrive(po, code, received_qty=None, supplier_lot='', expiry_date='', received_on='', warehouse='', notes=''):
    """Mark one scanned container arrived. Blank fields take the order's last scan, quantity the pack."""
    _gate()
    doc_po = _po(po)
    uid, doc = _scanned(po, code)
    state = core.scan_state(doc.as_dict() if doc else None, po)
    if state:
        return _refuse(state, doc, po)
    rows = _all_rows(po)
    line_wh = next((r.warehouse for r in doc_po.items if r.name == doc.po_detail), '')
    form = dict(received_qty=received_qty, supplier_lot=supplier_lot, expiry_date=expiry_date,
                received_on=received_on, warehouse=warehouse, notes=notes)
    fields = core.arrival(doc.as_dict(), form, core.defaults(rows, nowdate(), line_wh))
    item = frappe.get_doc('Item', doc.item_code)
    try:
        checked = capture('verify', fields['received_qty'], fields['supplier_lot'], fields['expiry_date'],
                          fields['received_on'], str(nowdate()),
                          bool(item.get('has_expiry_date') or item.get('shelf_life_in_days')), fields['notes'])
    except ValueError as error:
        return dict(ok=False, state='needs_details', message=str(error), container=_data(doc),
                    progress=core.progress(rows))
    if not fields['warehouse']:
        return dict(ok=False, state='needs_details', message=_('Choose the warehouse it was received into.'),
                    container=_data(doc), progress=core.progress(rows))
    wh = frappe.db.get_value('Warehouse', fields['warehouse'], ['company', 'disabled', 'is_group'], as_dict=True)
    if not wh or wh.company != doc.company or wh.disabled or wh.is_group:
        frappe.throw(_('Choose an active receiving warehouse in this company.'))
    doc.update(checked)
    doc.warehouse = fields['warehouse']
    doc.checked_by = frappe.session.user
    doc.checked_at = now_datetime()
    doc.save(ignore_permissions=True)
    return dict(ok=True, state='arrived', message=_('{0} arrived: {1} {2}.').format(uid, doc.received_qty, doc.stock_uom),
                container=_data(doc), progress=core.progress(_all_rows(po)))


@frappe.whitelist(methods=['POST'])
def hold(po, code, notes=''):
    """Put a scanned container on hold (damaged, short, wrong or expired) with a reason."""
    _gate()
    _po(po)
    uid, doc = _scanned(po, code)
    state = core.scan_state(doc.as_dict() if doc else None, po)
    if state and state != 'already':
        return _refuse(state, doc, po)
    try:
        fields = capture('hold', None, doc.supplier_lot or '', '', '', str(nowdate()), False, notes or '')
    except ValueError as error:
        frappe.throw(str(error))
    doc.status = fields['status']
    doc.notes = fields['notes']
    doc.checked_by = frappe.session.user
    doc.checked_at = now_datetime()
    doc.save(ignore_permissions=True)
    return dict(ok=True, state='on_hold', message=_('{0} put on hold.').format(uid),
                container=_data(doc), progress=core.progress(_all_rows(po)))


def receiving_qr(po):
    """Jinja: the QR on the receiving note, which opens /receive for this order."""
    from urllib.parse import quote
    from vcl_procurement.reel_intake import _qr
    return _qr('/receive?po=' + quote(po, safe=''))
