"""Has KRA's amount for a purchase invoice been confirmed? Pure rules, no frappe (tests/test_itax.py).

Used by the "Check on iTax" button on the Desk, the "Unconfirmed iTax Amounts" report and the weekly email, so all
three give the same answer.

The VAT must agree within KES 1, the same rule that already guards the submit of a local purchase. The total is
compared only when there is no VAT to compare: a bill can carry levies KRA does not count (Kenya Power), so its total
may differ while its VAT is right.
"""

import re

TOLERANCE = 1.0

CONFIRMED = "Confirmed"
NOT_NEEDED = "Not needed"
NO_NUMBER = "No KRA number"
NOT_CHECKED = "Not checked yet"
NO_ANSWER = "KRA did not answer"
NOT_FOUND = "KRA has no such invoice"
WRONG_BUYER = "Not made out to VCL's PIN"
VAT_DIFFERS = "VAT differs from KRA"
TOTAL_DIFFERS = "Total differs from KRA"

# The order the report and the email list them in: what a person can act on first.
REASONS = [WRONG_BUYER, VAT_DIFFERS, TOTAL_DIFFERS, NOT_FOUND, NO_NUMBER, NO_ANSWER, NOT_CHECKED]

NOT_ON_ITAX = ("Importation",)   # a customs entry is not on the iTax invoice checker


def looks_like_cuin(v):
    """A long KRA control number, or an eTIMS number with a slash (the same test the invoice form uses)."""
    v = (v or "").strip()
    if "/" in v:
        return len(v) >= 8
    return bool(re.match(r"^[A-Za-z0-9-]{15,}$", v))


def our_amounts(base_grand_total, taxes):
    """(vat, total) in KES as KRA would count them: positive on a debit note too, and before any tax VCL withholds."""
    vat = withheld = 0.0
    for t in taxes or []:
        amount = float(t.get("base_tax_amount") or 0)
        if int(t.get("is_tax_withholding_account") or 0):
            withheld += abs(amount)
        elif "vat" in (t.get("account_head") or "").lower():
            vat += -amount if t.get("add_deduct_tax") == "Deduct" else amount
    return round(abs(vat), 2), round(abs(float(base_grand_total or 0)) + withheld, 2)


def status(inv, vat, total):
    """One of the constants above for an invoice (a dict of its fields) and our own amounts."""
    if inv.get("custom_purchase_invoice_type") in NOT_ON_ITAX or int(inv.get("custom_kra_cuin_exempt") or 0):
        return NOT_NEEDED
    if not looks_like_cuin(inv.get("bill_no")):
        return NO_NUMBER
    if inv.get("custom_itax_result") == WRONG_BUYER:
        return WRONG_BUYER
    kra_vat = abs(float(inv.get("custom_kra_tax_amount") or 0))
    kra_total = abs(float(inv.get("custom_kra_total_amount") or 0))
    if kra_total or kra_vat:
        if abs(vat - kra_vat) > TOLERANCE:
            return VAT_DIFFERS
        if not vat and abs(total - kra_total) > TOLERANCE:
            return TOTAL_DIFFERS
        return CONFIRMED
    if inv.get("custom_itax_result") in (NOT_FOUND, NO_ANSWER):
        return inv.get("custom_itax_result")
    if inv.get("custom_kra_recheck") == "Pending" or int(inv.get("custom_kra_pending_verification") or 0):
        return NO_ANSWER
    return NOT_CHECKED


def summarise(rows):
    """[(reason, number of invoices, VAT in KES)] in REASONS order, for the top of the email."""
    out = []
    for reason in REASONS:
        hit = [r for r in rows if r.get("reason") == reason]
        if hit:
            out.append((reason, len(hit), round(sum(float(r.get("vat") or 0) for r in hit), 2)))
    return out
