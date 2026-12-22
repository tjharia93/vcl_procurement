# Server Script (API). Name: "VCL Reel Count". Method: vcl_reel_count
# Desk-first build (Tanuj, 22/12/2026). Moves to vcl_procurement later.
# action=register: every line becomes the existing custody records (Physical Stock Unit, one
#   registration per reel, all on one tagging sheet EXIST-BULK-<count>-<row>) through the
#   whitelisted vcl_procurement.tagged_stock.register. Tags typed on a line are kept; blank lines
#   get the next VCL-RL tag.
# action=draft: records the count as the signed tagging sheet, then makes ONE draft voucher:
#   Opening      -> existing prepare_draft: Stock Reconciliation (Opening Stock), one row per reel,
#                   batch = tag, at the line's rate per kg.
#   Move from old item -> Repack Stock Entry: out of the old untracked item(s) in the warehouse the
#                   books hold them, into the batch-tracked item in the counted warehouse, one batch
#                   per reel, at the old item's valuation rate there.
#   Damaged or wet reels are recorded Held and left out. Nothing submits.
# action=labels / sheet: printable reel labels or the A4 tagging sheet.

def has_any_role(roles):
    return bool(frappe.get_all('Has Role', filters={'parent': frappe.session.user, 'parenttype': 'User',
        'role': ['in', roles]}, limit_page_length=1))

def hexid(text, n):
    out = ''
    for c in text:
        out = out + ('%02x' % ord(c))
    out = (out + '0' * 64)[:32] if n == 32 else out
    return out[0:8] + '-' + out[8:12] + '-' + out[12:16] + '-' + out[16:20] + '-' + out[20:32]

def fresh(names):
    rows = frappe.get_all('Physical Stock Unit', filters={'name': ['in', names]}, fields=['name', 'modified'],
        limit_page_length=0)
    return [{'name': r.name, 'modified': str(r.modified)} for r in rows]

action = frappe.form_dict.get('action')
doc = frappe.get_doc('Reel Count', frappe.form_dict.get('name'))
doc.check_permission('write')
batch = hexid(doc.name, 32)
sheet = 'EXIST-BULK-' + batch

if action == 'register':
    if not has_any_role(['Stock Manager', 'System Manager']):
        frappe.throw('Registering reels needs the Stock Manager role for now.')
    if str(doc.count_date) > frappe.utils.nowdate():
        frappe.throw('The count date cannot be in the future.')
    done = 0
    for line in doc.reels:
        if line.unit:
            continue
        tag = (line.tag or '').strip().upper()
        notes = 'Reel Count ' + doc.name
        if line.bay:
            notes = notes + '; bay ' + line.bay
        notes = notes + '; ' + (line.condition or 'Good')
        if line.supplier_reel_no:
            notes = notes + '; mill reel no. ' + line.supplier_reel_no
        plan = {'kind': 'Reel', 'company': doc.company, 'warehouse': doc.warehouse,
            'material': (line.item_name or line.item_code)[:80], 'colour': (line.colour or '')[:30],
            'width_mm': line.width_mm, 'gsm': line.gsm, 'observed_on': str(doc.count_date), 'notes': notes,
            'existing_ids': [tag] if tag else [], 'count': 1, 'net_kg': line.net_kg}
        ref = sheet + '-' + hexid(line.name, 32)
        out = frappe.call('vcl_procurement.tagged_stock.register', reference=ref, plan=json.dumps(plan),
            physically_verified=1)
        unit = out['units'][0]['name']
        frappe.db.set_value('Reel Count Line', line.name, {'unit': unit, 'tag': unit})
        done = done + 1
    frappe.db.set_value('Reel Count', doc.name, {'status': 'Registered', 'sheet': sheet})
    frappe.response['message'] = {'registered': done, 'sheet': sheet}

elif action == 'draft':
    if doc.voucher:
        frappe.throw('This count is already on ' + doc.voucher + '. Delete that draft first to make another.')
    if [l for l in doc.reels if not l.unit]:
        frappe.throw('Register every reel first.')
    route = doc.book_route
    if route not in ('Opening', 'Move from old item'):
        frappe.throw('Choose how it goes into the books: Move from old item, or Opening.')
    # 1. The count is the signed sheet. Damaged or wet reels are Held and stay out.
    rows = []
    stamp = {}
    for u in fresh([l.unit for l in doc.reels]):
        stamp[u['name']] = u['modified']
    for l in doc.reels:
        held = l.condition == 'Damaged or wet'
        rows.append({'name': l.unit, 'modified': stamp[l.unit], 'outcome': 'Held' if held else 'Present',
            'note': 'Damaged or wet at the count. Review before it is booked.' if held else ''})
    frappe.call('vcl_procurement.existing_stock.record_sheet', sheet_id=doc.name + '-SHEET', reference=sheet,
        signed_by=doc.counted_by, signed_on=str(doc.count_date), rows=json.dumps(rows))
    present = [l for l in doc.reels if l.condition != 'Damaged or wet']
    if not present:
        frappe.throw('Every reel is held as damaged or wet. Nothing to put into the books.')
    by_item = {}
    for l in present:
        by_item.setdefault(l.item_code, []).append(l.unit)
    treatment = 'Missing from books' if route == 'Opening' else 'In books'
    for code in by_item:
        frappe.call('vcl_procurement.existing_stock.set_item', units=json.dumps(fresh(by_item[code])),
            item_code=code, treatment=treatment)
    if route == 'Opening':
        rates = {}
        for l in present:
            r = frappe.utils.flt(l.rate)
            if r <= 0:
                frappe.throw('Row ' + str(l.idx) + ': enter the rate per kg for the opening.')
            if l.item_code in rates and abs(rates[l.item_code] - r) > 0.000001:
                frappe.throw(l.item_code + ' has two rates. Use one rate per item.')
            rates[l.item_code] = r
        out = frappe.call('vcl_procurement.existing_stock.prepare_draft', request_id=doc.name + '-OPENING',
            kind='Opening', units=json.dumps(fresh([l.unit for l in present])), posting_date=str(doc.count_date),
            rates=json.dumps(rates))
        vtype = out['voucher_doctype']
        vname = out['voucher_name']
    else:
        if not has_any_role(['System Manager']) and frappe.session.user != 'tanuj.haria@vimit.com':
            frappe.throw('Only Tanuj prepares a move from an old item.')
        if not doc.old_warehouse:
            frappe.throw('Choose the warehouse the books hold the old item in.')
        need = {}
        for l in present:
            old = l.old_item or doc.old_item
            if not old:
                frappe.throw('Row ' + str(l.idx) + ': choose the old item it is booked under.')
            new = frappe.db.get_value('Item', l.item_code, ['stock_uom', 'has_batch_no'], as_dict=True)
            oi = frappe.db.get_value('Item', old, ['stock_uom', 'has_batch_no'], as_dict=True)
            if old == l.item_code or oi.has_batch_no:
                frappe.throw('Row ' + str(l.idx) + ': the old item must be an untracked item, not ' + l.item_code + '.')
            if not new.has_batch_no:
                frappe.throw('Row ' + str(l.idx) + ': ' + l.item_code + ' is not batch-tracked.')
            if (oi.stock_uom or '').lower() != 'kg' or (new.stock_uom or '').lower() != 'kg':
                frappe.throw('Row ' + str(l.idx) + ': both items must be stocked in Kg.')
            need[old] = frappe.utils.flt(need.get(old, 0) + frappe.utils.flt(l.net_kg), 3)
        rate = {}
        items = []
        for old in need:
            b = frappe.db.get_value('Bin', {'item_code': old, 'warehouse': doc.old_warehouse},
                ['actual_qty', 'valuation_rate'], as_dict=True)
            have = frappe.utils.flt(b.actual_qty) if b else 0
            if have < need[old]:
                frappe.throw('The reels weigh ' + str(need[old]) + ' kg of ' + old + ' but the books hold ' + str(have) +
                    ' kg in ' + doc.old_warehouse + '.')
            rate[old] = frappe.utils.flt(b.valuation_rate)
            items.append({'item_code': old, 's_warehouse': doc.old_warehouse, 'qty': need[old]})
        for l in present:
            old = l.old_item or doc.old_item
            if frappe.db.exists('Batch', l.unit):
                if frappe.db.get_value('Batch', l.unit, 'item') != l.item_code:
                    frappe.throw(l.unit + ' is already a batch of another item.')
            else:
                frappe.get_doc({'doctype': 'Batch', 'batch_id': l.unit, 'item': l.item_code,
                    'description': 'Existing reel, Reel Count ' + doc.name + ', moved from ' + old,
                    'reference_doctype': 'Physical Stock Unit', 'reference_name': l.unit}).insert(ignore_permissions=True)
            items.append({'item_code': l.item_code, 't_warehouse': doc.warehouse, 'qty': frappe.utils.flt(l.net_kg),
                'batch_no': l.unit, 'use_serial_batch_fields': 1, 'basic_rate': rate[old], 'set_basic_rate_manually': 1})
        se = frappe.get_doc({'doctype': 'Stock Entry', 'stock_entry_type': 'Repack', 'purpose': 'Repack',
            'company': doc.company, 'posting_date': str(doc.count_date), 'set_posting_time': 1,
            'remarks': 'Reel Count ' + doc.name + ': ' + str(len(present)) + ' counted reels moved from old item code(s) in ' +
                doc.old_warehouse + ' to batch-tracked items in ' + doc.warehouse + '.', 'items': items})
        se.insert()
        vtype = 'Stock Entry'
        vname = se.name
        for l in present:
            frappe.db.set_value('Physical Stock Unit', l.unit, {'stock_draft_doctype': vtype, 'stock_draft': vname,
                'stock_draft_status': 'Draft'})
    frappe.db.set_value('Reel Count', doc.name, {'status': 'In draft voucher', 'voucher_type': vtype, 'voucher': vname,
        'drafted_by': frappe.session.user})
    frappe.response['message'] = {'voucher_type': vtype, 'voucher': vname}

elif action == 'labels':
    html = ''
    for l in doc.reels:
        if l.unit:
            reg = frappe.db.get_value('Physical Stock Unit', l.unit, 'registration')
            html = html + frappe.call('vcl_procurement.tagged_stock.print_labels', reference=reg)['html']
    frappe.response['message'] = {'html': html}

elif action == 'sheet':
    frappe.response['message'] = frappe.call('vcl_procurement.existing_stock.tagging_sheet', reference=sheet)

elif action == 'ping':
    frappe.response['message'] = frappe.call('vcl_procurement.existing_stock.permissions')

else:
    frappe.throw('Unknown action.')
