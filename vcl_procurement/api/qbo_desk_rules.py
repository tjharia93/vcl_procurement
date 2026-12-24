"""What the Desk's "Send to QuickBooks" window checks before a bill may go. Pure rules, no frappe (tests/test_qbo_desk.py).

The checks are the ones the Compass push review shows (frontend/src/purchasing/qboSyncLogic.ts), so a bill that is
ready on one screen is ready on the other.
"""

import json
import re

from vcl_procurement.api import rules

CHARGE = "Charge: "
# The QuickBooks account usually used for each import charge (Compass suggests the same ones).
CHARGE_ACCOUNTS = [(r"duty", "1150040036"), (r"idf", "112"), (r"mss", "1150040101"), (r"rdl|railway", "113")]
NO_VAT_CODE = "10"

_MAPPING_BLOCK = re.compile(r"QBO (Vendor|Item|Account|Purchase Tax) Map\b.*|^missing (bill_no|KRA customs entry (number|date))\b.*"
                            r"|^line \d+: no item_code and no expense_account$", re.I)


def is_hold(category, block_reason):
    """True when a person or an audit put the row on hold ("QBO Bill 41103 already holds this. Do not push."), or it is a
    debit note. False when it is blocked only because a vendor, item or account was not mapped: choosing it clears that."""
    if (category or "") != "BLOCKED":
        return False
    parts = [p.strip() for p in (block_reason or "").split("; ") if p.strip()]
    return not parts or not all(_MAPPING_BLOCK.search(p) for p in parts)


def _is_vat(tax):
    return bool(re.search(r"\bvat\b", tax.get("description") or tax.get("account_head") or "", re.I))


def _signed(tax, field):
    return (-1 if tax.get("add_deduct_tax") == "Deduct" else 1) * float(tax.get(field) or 0)


def invoice_vat(taxes):
    """VAT on the ERPNext invoice, in KES."""
    return round(sum(_signed(t, "base_tax_amount") for t in taxes or [] if _is_vat(t)), 2)


def expected_charges(taxes):
    """Import charges in the taxes table other than VAT, in the invoice currency: [{key, amount}]. Rows that net to zero drop out."""
    by = {}
    for t in taxes or []:
        if int(t.get("is_tax_withholding_account") or 0) or _is_vat(t):
            continue
        key = t.get("description") or t.get("account_head")
        by[key] = by.get(key, 0) + _signed(t, "tax_amount")
    return [{"key": k, "amount": round(v, 2)} for k, v in by.items() if abs(v) > 0.005]


def missing_charges(charges, lines):
    return [c for c in charges if not any((l.get("description") or "").strip() == CHARGE + c["key"]
                                          and abs(float(l.get("amount") or 0) - c["amount"]) <= 0.01 for l in lines)]


def suggested_account(key):
    return next((acc for pattern, acc in CHARGE_ACCOUNTS if re.search(pattern, key or "", re.I)), None)


def tax_rate(code_name):
    """'16.0% S' -> 0.16; 'No VAT', 'Exempt Purchase' -> 0; anything else None."""
    m = re.match(r"^(\d+(?:\.\d+)?)%", code_name or "")
    if m:
        return float(m.group(1)) / 100
    return 0.0 if re.search(r"exempt|no vat|out of scope|zero", code_name or "", re.I) else None


def tax_choices(codes, used=()):
    """[{value, label}] of the codes a purchase may use. The old 14% codes show only where a bill already carries one."""
    out = []
    for c in codes:
        try:
            buys = (json.loads(c.get("raw_json") or "{}").get("PurchaseTaxRateList") or {}).get("TaxRateDetail")
        except ValueError:
            buys = None
        rate = tax_rate(c.get("tax_code_name"))
        if c["name"] in used or (buys and rate != 0.14):
            label = c.get("description") or c.get("tax_code_name") or c["name"]
            out.append({"value": c["name"], "label": "%s (%g%%)" % (label, rate * 100) if rate else label})
    return out


def quickbooks_vat(lines, default_code, calculation, codes, fx):
    """(VAT in KES QuickBooks will work out, goods lines with no usable tax code). `codes` is {id: tax code name}."""
    vat, unknown = 0.0, 0
    for l in lines:
        if (l.get("description") or "").startswith(CHARGE):
            continue
        code = l.get("taxcode") or default_code
        rate = tax_rate(codes.get(str(code))) if code else None
        if rate is None:
            unknown += 1
            continue
        amount = float(l.get("amount") or 0) * float(fx or 1)
        if calculation == "Inclusive":
            vat += amount - amount / (1 + rate)
        elif calculation != "Out of Scope":
            vat += amount * rate
    return round(vat, 2), unknown


def checks(inv, row, vendor, lines, codes):
    """[{ok, label, why}] for one queue row. `inv`: is_import, docnumber, txn_date, net, base_grand_total, fx, taxes."""
    goods = [l for l in lines if not (l.get("description") or "").startswith(CHARGE)]
    charge_lines = [l for l in lines if l not in goods]
    # A mapping block clears once the missing vendor, item or account is chosen, so it is not a check of its own.
    out = rules.qbo_checks(inv["docnumber"], rules.dmy(inv["txn_date"]) or None, vendor, goods, inv["net"], None)
    out = [c for c in out if c["label"] != "Staging"]
    if inv["is_import"]:
        missing = missing_charges(expected_charges(inv["taxes"]), lines)
        loose = [l["description"][len(CHARGE):] for l in charge_lines if not l.get("account")]
        if missing:
            out.append({"ok": False, "label": "Import charges are on the bill", "why": ", ".join(c["key"] for c in missing) + " not on the bill: press Add import charges"})
        if loose:
            out.append({"ok": False, "label": "Every import charge has an account", "why": ", ".join(loose)})
    # rules.qbo_payment_errors reads the lines off the row it is given.
    out += [{"ok": False, "label": "Payment and VAT", "why": e}
            for e in rules.qbo_payment_errors({**row, "lines": lines}, inv["base_grand_total"], inv["fx"])]
    if not int(row.get("vat_line_manual") or 0):
        ours = invoice_vat(inv["taxes"])
        theirs, unknown = quickbooks_vat(lines, row.get("tax_qbo_taxcode"), row.get("tax_calculation") or "Exclusive", codes, inv["fx"])
        why = f"QuickBooks {theirs:,.2f}, invoice {ours:,.2f}"
        out.append({"ok": not unknown and bool(goods) and abs(theirs - ours) <= 1, "label": "VAT",
                    "why": f"choose a tax code ({why})" if unknown else why})
    return out
