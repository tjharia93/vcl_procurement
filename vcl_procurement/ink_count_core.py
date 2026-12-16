"""Ink Room count (Desk page): pure rules, no frappe.

One Register press is one group of tins of one item: some full tins and some opened tins,
each opened tin with its own estimated quantity. It becomes one tagging sheet
(EXIST-BULK-<batch>-<row>), so Tick and Book see it as one sheet. Plans are built here so
a retry of the same press rebuilds exactly the same references and plans.
"""
import re
import uuid

from vcl_procurement.tagged_stock_core import text, number, event_date
from vcl_procurement.existing_stock_core import ledger_qty

COUNTER = 'Ink Room Counter'
# Tanuj 16/12/2026: Stock User may Register and Tick too, so Peter and Gloria need no extra role.
COUNTERS = (COUNTER, 'Stock User')
MANAGERS = ('Stock Manager', 'System Manager')
DEFAULT_INK_ROOM = 'Ink Room - VCL'
_UUID = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')


def access(roles, user, approvers):
    """What this user may do on the page. Book stays with the existing approvers."""
    roles = set(roles or ())
    count = bool(roles & (set(MANAGERS) | set(COUNTERS)))
    return dict(count=count, book=count and bool(roles & set(MANAGERS)) and user in approvers)


def batch_id(value):
    value = str(value or '').strip().lower()
    if not _UUID.match(value):
        raise ValueError('Reload the page: this Register press has no valid batch reference.')
    return value


def reference(batch, index):
    """Row reference inside one batch. Same batch and row number always give the same reference."""
    return 'EXIST-BULK-%s-%s' % (batch, uuid.uuid5(uuid.UUID(batch), str(index)))


def group_plans(form, company, warehouse, today):
    """[(reference, plan)] for one Register press.

    form: batch, item_code, stock_uom, nominal_qty, full_count, opened (list of estimated
    quantities, '' = not known), supplier_name, supplier_lot, expiry_date, notes, observed_on.
    Full tins go in one registration; each opened tin is its own (the tagging rules refuse
    a part-used group).
    """
    if not isinstance(form, dict):
        raise ValueError('Enter the tins to register.')
    batch = batch_id(form.get('batch'))
    nominal = number(form.get('nominal_qty'), 'pack size per tin')
    full = form.get('full_count')
    full = 0 if full in (None, '', 0, '0') else number(full, 'number of full tins', integer=True, maximum=200)
    opened = form.get('opened') or []
    if not isinstance(opened, list):
        raise ValueError('List the opened tins one by one.')
    if not full and not opened:
        raise ValueError('Enter at least one full or opened tin.')
    if full + len(opened) > 200:
        raise ValueError('Register at most 200 tins at a time.')
    base = dict(kind='Container', company=text(company, 'Company'), warehouse=text(warehouse, 'Ink Room warehouse'),
                material=text(form.get('item_name') or form.get('item_code'), 'Ink'),
                item_code=text(form.get('item_code'), 'Ink'), stock_uom=form.get('stock_uom'),
                nominal_qty=nominal, observed_on=event_date(form.get('observed_on'), today),
                supplier_name=text(form.get('supplier_name') or '', 'Brand / supplier', 140, False),
                supplier_lot=text(form.get('supplier_lot') or '', 'Lot', 140, False),
                expiry_date=text(form.get('expiry_date') or '', 'Expiry date', 10, False),
                notes=text(form.get('notes') or '', 'Notes', 2000, False),
                ledger_status='Not sure', existing_ids=[])
    plans = []
    if full:
        plans.append(dict(base, count=full, fill_state='Full'))
    for qty in opened:
        if qty in (None, ''):
            plans.append(dict(base, count=1, fill_state='Unknown', observed_qty=''))
            continue
        left = number(qty, 'estimated quantity left in an opened tin')
        if left >= nominal:
            raise ValueError('An opened tin must hold less than the pack size. Count a full one as full.')
        plans.append(dict(base, count=1, fill_state='Part used', observed_qty=left))
    return [(reference(batch, i), p) for i, p in enumerate(plans)]


def in_scope(kind, warehouse, ink_room):
    return kind == 'Container' and warehouse == ink_room


def unit_qty(u):
    """Quantity in one tin in its own unit, or None when not known. Never guessed."""
    if not u.get('quantity_known') or u.get('observed_qty') in (None, ''):
        return None
    return float(u['observed_qty'])


def tin_totals(units, po_tins):
    """Per ink, what the tins registered so far hold: {code: {tins, qty, unknown}}.

    units: Ink Room container units; a tin ticked Not found is left out.
    po_tins: {code: {tins, qty}} for labelled purchase tins already in the books.
    """
    out = {}
    for code, t in (po_tins or {}).items():
        out[code] = dict(tins=int(t.get('tins') or 0), qty=float(t.get('qty') or 0), unknown=0)
    for u in units:
        if u.get('count_outcome') == 'Not found' or not u.get('item_code'):
            continue
        t = out.setdefault(u['item_code'], dict(tins=0, qty=0.0, unknown=0))
        t['tins'] += 1
        q = unit_qty(u)
        if q is None:
            t['unknown'] += 1
        else:
            t['qty'] += q
    for t in out.values():
        t['qty'] = round(t['qty'], 6)
    return out


def split(book_qty, in_tins_qty):
    """Book stock of one ink split into the part held in labelled tins and the part in no tin.
    A negative 'not in a tin' means the tins hold more than the books."""
    book = round(float(book_qty or 0), 6)
    tins = round(float(in_tins_qty or 0), 6)
    return dict(book_qty=book, in_tins_qty=tins, not_in_tins_qty=round(book - tins, 6))


def book_rows(units, items, balances, po_tins=None):
    """One row per ink in the Ink Room: book stock, what labelled tins hold, what no tin holds,
    and the way into the books.

    units: Ink Room container units (dicts: name, item_code, kind, stock_uom, fill_state,
      quantity_known, observed_qty, count_outcome, status, active_movement, stock_draft,
      stock_draft_status, modified).
    items: {item_code: {stock_uom, has_batch_no, item_name}}.
    balances: {item_code: {qty, valuation_rate}} in the Ink Room today.
    po_tins: {item_code: {tins, qty}}: labelled purchase tins in the Ink Room whose receipt is
      submitted, so already in the books.
    Inks with book stock but no tin are listed too, all of it "not in a tin".
    route: 'Not counted', 'Tick first', 'Nothing to book', 'Matches', 'Opening' (the books hold
    none here), 'Reconcile' (books and tins differ), 'In draft', 'Done'.
    """
    po_tins = po_tins or {}
    by_item = {code: [] for code in set(balances) | set(po_tins)}
    for u in units:
        by_item.setdefault(u.get('item_code') or '', []).append(u)
    out = []
    for code in sorted(by_item):
        mine = sorted(by_item[code], key=lambda u: u['name'])
        item = items.get(code) or {}
        bal = balances.get(code) or {}
        po = po_tins.get(code) or {}
        row = dict(item_code=code, item_name=item.get('item_name') or code, stock_uom=item.get('stock_uom'),
                   has_batch_no=bool(item.get('has_batch_no')), tins=len(mine), unticked=0, present=0, held=0,
                   not_found=0, counted_qty=0.0, held_qty=0.0, po_tins=int(po.get('tins') or 0),
                   po_qty=round(float(po.get('qty') or 0), 6), unknown=[],
                   valuation_rate=float(bal.get('valuation_rate') or 0), units=[], blockers=[], in_draft=[])
        for u in mine:
            outcome = u.get('count_outcome') or ''
            if not outcome:
                row['unticked'] += 1
                continue
            if outcome == 'Not found':
                row['not_found'] += 1
                continue
            try:
                qty = ledger_qty(u, row['stock_uom']) if code else None
            except ValueError as exc:
                row['unknown'].append(str(exc))
                qty = None
            if outcome == 'Held' or u.get('status') != 'Available' or u.get('active_movement'):
                row['held'] += 1
                row['held_qty'] += qty or 0
                continue
            row['present'] += 1
            row['counted_qty'] += qty or 0
            row['units'].append(dict(name=u['name'], modified=str(u.get('modified'))))
            if u.get('stock_draft') and u.get('stock_draft_status') in ('Draft', 'Submitted'):
                row['in_draft'].append((u['stock_draft'], u['stock_draft_status']))
        row['counted_qty'] = round(row['counted_qty'], 6)
        row['held_qty'] = round(row['held_qty'], 6)
        # Tins that hold book stock: labelled purchase tins plus the counted tins, held ones included.
        row.update(split(bal.get('qty'), row['po_qty'] + row['counted_qty'] + row['held_qty']))
        # What the Ink Room balance becomes: every tin present. Held tins are left out.
        row['target_qty'] = round(row['po_qty'] + row['counted_qty'], 6)
        if not code:
            row['blockers'].append('These tins have no item. Register them again with the right ink.')
        if row['unknown']:
            row['blockers'] += row['unknown']
        if not mine:
            route = 'Not counted'
        elif row['unticked']:
            route = 'Tick first'
        elif not row['present']:
            route = 'Nothing to book'
        elif row['in_draft'] and len(row['in_draft']) == row['present'] and all(s == 'Submitted' for _, s in row['in_draft']):
            route = 'Done'
        elif row['in_draft']:
            route = 'In draft'
        elif not row['book_qty']:
            route = 'Opening'
        elif abs(row['book_qty'] - row['target_qty']) < 1e-6:
            route = 'Matches'
        else:
            route = 'Reconcile'
            if row['has_batch_no']:
                row['blockers'].append('This ink is batch-tracked. Reconcile its batches in Stock Reconciliation by hand.')
        row['route'] = route
        row['drafts'] = sorted({d for d, _ in row.pop('in_draft')})
        row.pop('unknown')
        out.append(row)
    return out


def reconciliation_lines(rows, warehouse):
    """Lines for a new Stock Reconciliation: what the tins present hold (labelled purchase tins plus
    counted tins) per ink, at today's rate."""
    lines = []
    for r in rows:
        if r['route'] != 'Reconcile' or r['blockers']:
            raise ValueError('%s cannot be reconciled from here yet.' % r['item_code'])
        lines.append(dict(item_code=r['item_code'], warehouse=warehouse, qty=r['target_qty'],
                          valuation_rate=r['valuation_rate']))
    if not lines:
        raise ValueError('Choose at least one ink to reconcile.')
    return lines
