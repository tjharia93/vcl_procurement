"""Ink scan page (Desk /app/ink-scan): pure rules, no frappe.

One tin label QR opens one tin; one laminated ink card QR opens one colour. Agreed design
(stores review, 14-16/12/2026, prototype https://claude.ai/artifact/Dt7qHL5vDVZsMPo73QvGHS):
- Inks are handled per colour (Process Cyan) with a brand per supplier (Faha, Farben, LPC).
  The colour screen shows the colour total and the stock per brand.
- Issue (Ink Issuer role: Peter, and Gloria once she has a user): purpose is a job card
  (Material Issue, expense 5111.2), general use with a reason (also 5111.2, Tanuj 16/12), or a
  Work Order (Material Transfer for Manufacture to WIP, off until Work Orders are used).
  Quantity defaults to the whole tin. A tin issued once warns on every later scan.
- Reorder raises a Material Request per colour, "Any brand" by default, and warns instead of
  duplicating when a request or order is already open.
- Mark empty (anyone on the page, operators included) moves no stock; it records tin life.
- Move (Ink Issuer, rare) transfers the tin out of the Ink Room with a reason.

Until each ink is a template item with brand variants (needs Tanuj's go-ahead, it changes live
items), the colour of an item is read from its name with the brand word taken out, or from
site config `ink_colours` {item_code: colour}, or from the template when the item is a variant.
"""
import math
import re
from datetime import date, datetime

ISSUER = 'Ink Issuer'
MANAGERS = ('Stock Manager', 'System Manager')
VIEWERS = ('Stock User', 'Stock Manager', 'System Manager', ISSUER, 'Purchase User', 'Purchase Manager')
BUYERS = ('Purchase User', 'Purchase Manager', 'Stock Manager', 'System Manager')
DEFAULT_BRANDS = ('Faha', 'Farben', 'LPC')
ANY_BRAND = 'Any brand'
GENERAL_REASONS = ('Covers', 'Cleaning', 'Test', 'Other')
PURPOSES = ('job_card', 'general', 'work_order')
TIN_ID = re.compile(r'VCL-IC-\d{4}-\d{4,6}', re.I)
_JOB = re.compile(r'^[A-Z0-9][A-Z0-9 ./-]{0,39}$')


# ---------------------------------------------------------------- who may do what

def access(roles):
    roles = set(roles or ())
    view = bool(roles & set(VIEWERS))
    issue = bool(roles & ({ISSUER} | set(MANAGERS)))
    return dict(view=view, issue=issue, move=issue, empty=view, reorder=view,
                buy=bool(roles & set(BUYERS)))


# ---------------------------------------------------------------- reading a scan

def tin_id(code):
    """The tin ID in a scanned code: a bare ID or any link that carries one
    (/receive?c=ID, /compass/containers/ID, /compass/stock-tags/ID, /app/ink-scan/ID)."""
    match = TIN_ID.search(str(code or '')[:300])
    return match.group(0).upper() if match else None


def slug(text):
    return re.sub(r'[^a-z0-9]+', '-', str(text or '').casefold()).strip('-')


# ---------------------------------------------------------------- colour and brand

def brand_of(item_name, brands=DEFAULT_BRANDS):
    """The brand word in an item name, as the brand list spells it, or ''."""
    name = str(item_name or '')
    for b in brands:
        if re.search(r'(?<![A-Za-z0-9])' + re.escape(b) + r'(?![A-Za-z0-9])', name, re.I):
            return b
    return ''


def colour_of(item, brands=DEFAULT_BRANDS, overrides=None, template_names=None):
    """Colour name of an ink item: the config override, else its template's name, else the item
    name with the brand word (and any bracket or dash left hanging) taken out."""
    overrides = overrides or {}
    if item.get('name') in overrides:
        return str(overrides[item['name']]).strip()
    if item.get('variant_of'):
        return (template_names or {}).get(item['variant_of']) or item['variant_of']
    name = str(item.get('item_name') or item.get('name') or '')
    for b in brands:
        name = re.sub(r'(?<![A-Za-z0-9])' + re.escape(b) + r'(?![A-Za-z0-9])', ' ', name, flags=re.I)
    name = re.sub(r'\(\s*\)|\[\s*\]', ' ', name)
    name = re.sub(r'\s*[-/,]\s*$', '', re.sub(r'^\s*[-/,]\s*', '', re.sub(r'\s+', ' ', name).strip()))
    return re.sub(r'\s+', ' ', name).strip() or str(item.get('item_name') or item.get('name'))


def colours(items, bins=None, tins=None, levels=None, brands=DEFAULT_BRANDS, overrides=None, template_names=None):
    """{key: colour} for the ink items.

    items: [{name, item_name, stock_uom, variant_of}]; bins: {code: qty in the Ink Room};
    tins: {code: [tin qty, ...]} labelled tins in the room; levels: {code: (reorder level, reorder qty)}.
    """
    bins, tins, levels = bins or {}, tins or {}, levels or {}
    out = {}
    for it in items:
        name = colour_of(it, brands, overrides, template_names)
        key = slug(name)
        c = out.setdefault(key, dict(key=key, colour=name, qty=0.0, tins=0, uom=it.get('stock_uom') or 'Kg',
                                     brands=[], level=0.0, reorder_qty=0.0))
        qty = float(bins.get(it['name']) or 0)
        t = tins.get(it['name']) or []
        lvl, rq = levels.get(it['name']) or (0, 0)
        c['qty'] += qty
        c['tins'] += len(t)
        c['level'] = max(c['level'], float(lvl or 0))
        c['reorder_qty'] = max(c['reorder_qty'], float(rq or 0))
        c['brands'].append(dict(brand=brand_of(it.get('item_name'), brands) or '-', item_code=it['name'],
                                item_name=it.get('item_name'), qty=round(qty, 3), tins=len(t),
                                pack=max(t) if t else None))
    for c in out.values():
        c['qty'] = round(c['qty'], 3)
        c['brands'].sort(key=lambda b: (b['brand'] == '-', b['brand'].casefold(), b['item_code']))
        c['state'] = stock_state(c['qty'], c['level'])
    return out


def stock_state(qty, level):
    if not qty or qty <= 0:
        return 'out'
    if level and qty < level:
        return 'low'
    return 'ok'


def find(colour_map, query, limit=12):
    """Colours whose name, a brand or an item code holds every word typed."""
    words = [w for w in str(query or '').casefold().split() if w]
    if not words:
        return []
    hits = []
    for c in colour_map.values():
        hay = ' '.join([c['colour']] + [f"{b['brand']} {b['item_code']} {b['item_name'] or ''}" for b in c['brands']]).casefold()
        if all(w in hay for w in words):
            hits.append(c)
    return sorted(hits, key=lambda c: c['colour'].casefold())[:limit]


# ---------------------------------------------------------------- one tin

def tin_qty(tin):
    """What one tin holds as far as we know: the counted or received quantity, else the pack."""
    for k in ('observed_qty', 'received_qty', 'nominal_qty'):
        v = tin.get(k)
        if k == 'observed_qty' and not tin.get('quantity_known'):
            continue
        try:
            v = float(v)
        except (TypeError, ValueError):
            continue
        if v > 0:
            return v
    return None


def tin_state(tin, events, room):
    """Where one tin stands. tin: {source, status, warehouse}; events: its Ink Tin Events, oldest first."""
    last = {}
    for e in events or []:
        last[e['event']] = e
    if 'Empty' in last:
        return dict(state='empty', label='Marked empty', chip='bad', event=last['Empty'], issued=last.get('Issued'))
    if 'Issued' in last:
        return dict(state='issued', label='Issued', chip='warn', event=last['Issued'])
    if tin.get('source') == 'Stock Container':
        if tin.get('status') == 'Expected':
            return dict(state='not_arrived', label='Not received yet', chip='warn')
        if tin.get('status') == 'Replaced':
            return dict(state='replaced', label='Replaced label', chip='bad')
    if tin.get('status') == 'On hold':
        return dict(state='on_hold', label='On hold', chip='warn')
    if tin.get('count_outcome') == 'Not found':
        return dict(state='not_found', label='Not found at the count', chip='bad')
    if tin.get('warehouse') == room:
        return dict(state='in_room', label='In Ink Room', chip='ok', event=last.get('Moved'))
    return dict(state='elsewhere', label='In ' + str(tin.get('warehouse') or 'no warehouse'), chip='warn',
                event=last.get('Moved'))


def actions(state, can):
    """Buttons for a tin in this state, for this user."""
    s = state['state']
    return dict(issue=s == 'in_room' and can['issue'], move=s == 'in_room' and can['move'],
                empty=s == 'issued' and can['empty'], reorder=can['reorder'])


# ---------------------------------------------------------------- Issue

def _text(value, label, limit, required=False):
    if value is None:
        value = ''
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        raise ValueError(f'{label} must be text.')
    value = re.sub(r'\s+', ' ', str(value)).strip()
    if required and not value:
        raise ValueError(f'Enter {label.lower()}.')
    if len(value) > limit:
        raise ValueError(f'{label} is longer than {limit} characters.')
    return value


def quantity(value, most, label='Quantity'):
    if value in (None, ''):
        return most
    try:
        q = float(str(value).replace(',', '').strip())
    except (TypeError, ValueError):
        raise ValueError(f'{label} must be a number.')
    if not math.isfinite(q) or q <= 0:
        raise ValueError(f'{label} must be more than 0.')
    if most is not None and q > most + 1e-9:
        raise ValueError(f'{label} is more than the tin holds ({most:g}).')
    return round(q, 6)


def job_card(value):
    """A job card number as typed or scanned. The format is not settled yet, so any short code
    of letters, digits, dash, slash or dot is taken, in capitals."""
    v = _text(value, 'Job card', 40, required=True).upper()
    if not _JOB.match(v):
        raise ValueError('A job card number uses letters, digits, dash, slash or dot only.')
    return v


def issue_plan(form, held, work_orders_on=False):
    """Check an Issue form. held: what the tin holds (None if unknown).

    form: purpose, job_card, work_order, reason, note, collected_by, qty.
    """
    if not isinstance(form, dict):
        raise ValueError('Fill in the issue form.')
    purpose = form.get('purpose') or 'job_card'
    if purpose not in PURPOSES or (purpose == 'work_order' and not work_orders_on):
        raise ValueError('Choose what the ink is for: a job card or general use.')
    if held is None and form.get('qty') in (None, ''):
        raise ValueError('This tin has no known quantity. Enter the kg issued.')
    out = dict(purpose=purpose, qty=quantity(form.get('qty'), held),
               collected_by=_text(form.get('collected_by'), 'Collected by', 80, required=True),
               note=_text(form.get('note'), 'Note', 300), job_card='', work_order='', reason='')
    if purpose == 'job_card':
        out['job_card'] = job_card(form.get('job_card'))
        out['entry_type'] = 'Material Issue'
        out['remarks'] = f"Ink issued to job card {out['job_card']}"
    elif purpose == 'general':
        reason = form.get('reason')
        if reason not in GENERAL_REASONS:
            raise ValueError('Choose why the ink is used: ' + ', '.join(GENERAL_REASONS) + '.')
        if reason == 'Other' and not out['note']:
            raise ValueError('Say what the ink is for.')
        out['reason'] = reason
        out['entry_type'] = 'Material Issue'
        out['remarks'] = f'Ink for general use: {reason}'
    else:
        out['work_order'] = _text(form.get('work_order'), 'Work order', 140, required=True)
        out['entry_type'] = 'Material Transfer for Manufacture'
        out['remarks'] = f"Ink transferred for work order {out['work_order']}"
    out['remarks'] += f" · collected by {out['collected_by']}" + (f" · {out['note']}" if out['note'] else '')
    return out


def move_plan(form, held, room, warehouses):
    if not isinstance(form, dict):
        raise ValueError('Fill in the move form.')
    to = form.get('to')
    if not to or to == room or to not in warehouses:
        raise ValueError('Choose the warehouse the tin goes to.')
    return dict(to=to, qty=quantity(form.get('qty'), held),
                reason=_text(form.get('reason'), 'Reason', 300, required=True))


# ---------------------------------------------------------------- Reorder

def reorder_plan(form, brand_items, default_item, today):
    """Check a Reorder form. brand_items: {brand: item_code} for the colour."""
    if not isinstance(form, dict):
        raise ValueError('Fill in the reorder form.')
    try:
        qty = float(str(form.get('qty') or '').replace(',', ''))
    except ValueError:
        qty = 0
    if not math.isfinite(qty) or qty <= 0 or qty > 100000:
        raise ValueError('Enter the quantity to order.')
    brand = form.get('brand') or ANY_BRAND
    if brand != ANY_BRAND and brand not in brand_items:
        raise ValueError('Choose Any brand or one of this colour\'s brands.')
    needed = form.get('needed_by') or ''
    if needed:
        try:
            needed = date.fromisoformat(str(needed)[:10]).isoformat()
        except ValueError:
            raise ValueError('Enter a valid needed-by date.')
        if needed < str(today):
            raise ValueError('The needed-by date is in the past.')
    item = brand_items[brand] if brand != ANY_BRAND else default_item
    if not item:
        raise ValueError('This colour has no item to order.')
    note = _text(form.get('note'), 'Note', 500)
    desc = ('ANY BRAND OK' if brand == ANY_BRAND else f'{brand} ONLY') + (f' - {note}' if note else '')
    return dict(qty=round(qty, 3), brand=brand, item_code=item, needed_by=needed, note=note, description=desc)


def open_orders(mr_lines, po_lines):
    """What is already on order for a colour, newest first, so Reorder can warn instead of duplicating.

    mr_lines: open Material Request lines {parent, item_code, qty, ordered_qty, docstatus, transaction_date, owner}
    po_lines: open Purchase Order lines {parent, item_code, qty, received_qty, supplier, transaction_date}
    """
    out = []
    for m in mr_lines or []:
        left = float(m.get('qty') or 0) - float(m.get('ordered_qty') or 0)
        if left > 1e-9:
            out.append(dict(kind='Material Request', name=m['parent'], item_code=m['item_code'], qty=round(left, 3),
                            draft=m.get('docstatus') == 0, on=str(m.get('transaction_date') or ''), by=m.get('owner')))
    for p in po_lines or []:
        left = float(p.get('qty') or 0) - float(p.get('received_qty') or 0)
        if left > 1e-9:
            out.append(dict(kind='Purchase Order', name=p['parent'], item_code=p['item_code'], qty=round(left, 3),
                            draft=p.get('docstatus') == 0, on=str(p.get('transaction_date') or ''),
                            supplier=p.get('supplier')))
    return sorted(out, key=lambda o: (o['on'], o['name']), reverse=True)


# ---------------------------------------------------------------- tin life

def _day(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def life_days(issued_at, emptied_at):
    a, b = _day(issued_at), _day(emptied_at)
    if not a or not b or b < a:
        return None
    return (b - a).days


def life_summary(pairs, last=10):
    """Average days a tin lasts, per brand and overall, from the last emptied tins.
    pairs: [{brand, issued_at, emptied_at}] newest first."""
    rows = [(p.get('brand') or '-', life_days(p.get('issued_at'), p.get('emptied_at'))) for p in pairs[:last]]
    rows = [(b, d) for b, d in rows if d is not None]
    if not rows:
        return None
    by = {}
    for b, d in rows:
        by.setdefault(b, []).append(d)
    avg = lambda xs: round(sum(xs) / len(xs), 1)
    return dict(tins=len(rows), days=avg([d for _, d in rows]),
                brands=[dict(brand=b, tins=len(v), days=avg(v)) for b, v in sorted(by.items())])


# ---------------------------------------------------------------- PO step

def supplier_options(brands, last_buys, lead_times, wanted_brand=ANY_BRAND):
    """One option per brand item of the colour for the person raising the PO.

    brands: colour['brands']; last_buys: {item_code: {supplier, rate, date}}; lead_times: {item_code: days}.
    """
    out = []
    priced = [last_buys[b['item_code']]['rate'] for b in brands
              if last_buys.get(b['item_code']) and last_buys[b['item_code']].get('rate')]
    cheapest = min(priced) if priced else None
    newest = max((last_buys[b['item_code']]['date'] for b in brands if last_buys.get(b['item_code'])), default=None)
    for b in brands:
        lb = last_buys.get(b['item_code']) or {}
        out.append(dict(brand=b['brand'], item_code=b['item_code'], item_name=b['item_name'], stock=b['qty'],
                        supplier=lb.get('supplier'), rate=lb.get('rate'), last_date=str(lb.get('date') or '') or None,
                        lead_days=lead_times.get(b['item_code']),
                        cheapest=bool(cheapest and lb.get('rate') == cheapest),
                        last_bought=bool(newest and lb.get('date') == newest),
                        off_brand=wanted_brand not in (ANY_BRAND, b['brand'])))
    return out
