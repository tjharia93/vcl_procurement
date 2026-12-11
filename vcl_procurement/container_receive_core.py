"""Pure rules for scan-to-receive of ink and chemical containers. No Frappe here.

Tanuj, 11/12/2026: scanning a container label marks it arrived in one tap. The quantity
defaults to the nominal pack; supplier lot, expiry, arrival date and warehouse default to
the last container checked on the same Purchase Order, so only the first can needs typing.
Only a Stock Manager may turn the scanned containers into the draft Purchase Receipt.
"""
import re

ID = re.compile(r'VCL-IC-\d{4}-\d{4,6}', re.I)
RECEIVE_ROLES = {'Stock User', 'Stock Manager', 'Purchase User', 'Purchase Manager', 'System Manager'}
FINISH_ROLES = {'Stock Manager', 'System Manager'}


def container_id(code):
    """The container ID inside a scanned code: a bare ID, /receive?c=ID or /compass/containers/ID."""
    match = ID.search(str(code or '')[:300])
    return match.group(0).upper() if match else None


def _blank(value):
    return value is None or (isinstance(value, str) and not value.strip())


def last_checked(rows):
    """The most recently checked container (status Arrival checked) among rows, or None."""
    done = [r for r in rows if r.get('status') == 'Arrival checked' and r.get('checked_at')]
    return max(done, key=lambda r: str(r.get('checked_at'))) if done else None


def defaults(rows, today, line_warehouse=None):
    """What a new scan fills in when the storekeeper leaves a field blank."""
    last = last_checked(rows) or {}
    return dict(supplier_lot=last.get('supplier_lot') or '',
                expiry_date=str(last.get('expiry_date') or '') or '',
                received_on=str(last.get('received_on') or '') or today,
                warehouse=last.get('warehouse') or line_warehouse or '')


def arrival(container, form, fallback):
    """Fields for check_container: the form wins, then the fallback, then the nominal pack."""
    out = {}
    for key in ('supplier_lot', 'expiry_date', 'received_on', 'warehouse'):
        value = form.get(key)
        out[key] = (fallback.get(key) or '') if _blank(value) else str(value).strip()
    qty = form.get('received_qty')
    out['received_qty'] = container.get('nominal_qty') if _blank(qty) else qty
    out['notes'] = str(form.get('notes') or '').strip()
    return out


def scan_state(container, po):
    """Why a scanned container cannot be ticked on this order, or None when it can."""
    if not container:
        return 'not_found'
    if container.get('purchase_order') != po:
        return 'other_po'
    if container.get('purchase_receipt'):
        return 'on_receipt'
    if container.get('status') == 'Replaced':
        return 'replaced'
    if container.get('status') == 'Arrival checked':
        return 'already'
    return None


MESSAGES = {
    'not_found': 'This is not a container label for this order.',
    'other_po': 'This container belongs to another Purchase Order ({po}).',
    'on_receipt': 'Already received on {receipt}.',
    'replaced': 'This label was replaced after a packing change. Do not use it.',
    'already': 'Already scanned in.',
}


def progress(rows):
    """Counts for the 'n of m scanned' line, ignoring replaced IDs."""
    live = [r for r in rows if r.get('status') != 'Replaced']
    return dict(total=len(live),
                arrived=len([r for r in live if r.get('status') == 'Arrival checked']),
                on_hold=len([r for r in live if r.get('status') == 'On hold']),
                ready=len([r for r in live if r.get('status') == 'Arrival checked' and not r.get('purchase_receipt')]),
                on_receipt=len([r for r in live if r.get('purchase_receipt')]))
