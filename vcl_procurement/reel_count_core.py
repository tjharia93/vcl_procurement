"""Reel Count (Desk form): pure rules, no frappe.

One Reel Count is one count of reels in one warehouse on one day. Each line is one reel.
Register turns every line into the existing custody records (one registration per reel, all
on one tagging sheet EXIST-BULK-<batch>-<row>), so the IDs (VCL-RL series), labels, scan page
and worklist stay the same as the Compass "Register existing stock" page. Make draft records
the count as the signed sheet, links the items and prepares the existing draft Opening Stock
reconciliation, one row per reel with the reel's tag as its batch. Nothing here submits.
"""
import re
import uuid

from vcl_procurement.tagged_stock_core import text, number, event_date

CONDITIONS = ('Good', 'Part reel', 'Damaged or wet')
_TAG = re.compile(r'^VCL-RL-\d{4}-\d{5}$')
_GSM = re.compile(r'(\d+(?:\.\d+)?)\s*GSM', re.I)
_MM = re.compile(r'(\d+(?:\.\d+)?)\s*mm', re.I)


def batch_for(count_name):
    """The tagging-sheet batch of one Reel Count. Same count, same batch, so a retry rebuilds
    the same references."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, 'vcl-reel-count:' + text(count_name, 'Reel Count')))


def reference(batch, row_name):
    return 'EXIST-BULK-%s-%s' % (batch, uuid.uuid5(uuid.UUID(batch), str(row_name)))


def spec_from_name(item_name):
    """(width_mm, gsm) read from an item name such as 'NCR Reel - ... - 55 GSM - 250 mm'."""
    name = str(item_name or '')
    g, w = _GSM.search(name), _MM.search(name)
    return (float(w.group(1)) if w else None, float(g.group(1)) if g else None)


def tag(value):
    value = str(value or '').strip().upper()
    if value and not _TAG.match(value):
        raise ValueError(f'{value}: use the full VCL reel tag, for example VCL-RL-2026-00123, or leave it blank for a new tag.')
    return value


def check_lines(lines):
    """Problems that stop Register. lines: [{idx, tag, item_code, width_mm, gsm, net_kg, condition}]."""
    errors, seen = [], {}
    if not lines:
        return ['Add at least one reel.']
    if len(lines) > 200:
        errors.append('Count at most 200 reels on one Reel Count. Start a second one for the rest.')
    for l in lines:
        row = f'Row {l.get("idx")}'
        try:
            t = tag(l.get('tag'))
            if t and t in seen:
                errors.append(f'{row}: tag {t} is also on row {seen[t]}.')
            if t:
                seen[t] = l.get('idx')
        except ValueError as exc:
            errors.append(f'{row}: {exc}')
        if not l.get('item_code'):
            errors.append(f'{row}: choose the ERPNext item.')
        for field, label in (('net_kg', 'weighed kg'), ('width_mm', 'width in mm'), ('gsm', 'GSM')):
            try:
                number(l.get(field), label)
            except ValueError:
                errors.append(f'{row}: enter the {label}.')
        if (l.get('condition') or 'Good') not in CONDITIONS:
            errors.append(f'{row}: choose Good, Part reel or Damaged or wet.')
    return errors


def plan(header, line, today):
    """The tagged_stock plan for one reel line (count 1, its own weight)."""
    notes = '; '.join(x for x in (
        'Reel Count ' + text(header['name'], 'Reel Count'),
        ('Bay ' + line['bay']) if line.get('bay') else '',
        line.get('condition') or 'Good',
        ('Mill reel no. ' + line['supplier_reel_no']) if line.get('supplier_reel_no') else '') if x)
    t = tag(line.get('tag'))
    return dict(kind='Reel', company=header['company'], warehouse=header['warehouse'],
                material=text(line.get('item_name') or line.get('item_code'), 'Item', 80)[:80],
                colour=(line.get('colour') or '').strip()[:30], width_mm=number(line.get('width_mm'), 'width in mm'),
                gsm=number(line.get('gsm'), 'GSM'), observed_on=event_date(str(header['count_date']), today),
                notes=notes, existing_ids=[t] if t else [], count=1, net_kg=number(line.get('net_kg'), 'weighed kg'))


def outcome(condition):
    """How a reel goes on the signed sheet. Damaged or wet reels are held, so they stay out of the draft."""
    if condition == 'Damaged or wet':
        return 'Held', 'Damaged or wet at the count. Review before it is booked.'
    return 'Present', ''


def rates(lines):
    """{item_code: rate per kg} for the draft. Every reel of one item must carry the same rate."""
    out, errors = {}, []
    for l in lines:
        code = l.get('item_code')
        try:
            r = number(l.get('rate'), f'rate per kg for {code}', maximum=1e9)
        except ValueError:
            errors.append(f'Row {l.get("idx")}: enter the rate per kg for {code}.')
            continue
        if code in out and abs(out[code] - r) > 1e-6:
            errors.append(f'{code} has two rates ({out[code]:g} and {r:g}). Use one rate per item.')
        out.setdefault(code, r)
    if errors:
        raise ValueError('\n'.join(errors))
    return out
