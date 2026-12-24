"""The Desk's QuickBooks window: holds, checks, and that nothing on hold can be pushed.  python3 -m unittest vcl_procurement.tests.test_qbo_desk"""
import types
import unittest
from unittest import mock

from vcl_procurement.tests.test_port_api import frappe  # noqa: F401  (sets up the frappe stub)
from vcl_procurement.api import qbo_desk, qbo_desk_rules as d

CODES = {"3": "16.0% S", "4": "Exempt Purchase", "10": "No VAT"}
VAT = {"account_head": "VAT - VCL", "description": "VAT", "add_deduct_tax": "Add", "tax_amount": 160, "base_tax_amount": 160}
INV = {"is_import": False, "docnumber": "0190438130000017933", "txn_date": "2026-11-25", "net": 1000, "base_grand_total": 1160, "fx": 1, "taxes": [VAT]}
LINE = {"description": "Glue", "amount": 1000, "account": "100", "item": None, "taxcode": None}
VENDOR = {"id": "1", "name": "V", "approved": 1}


def failing(inv=INV, row=None, vendor=VENDOR, lines=(LINE,)):
    return [c["label"] for c in d.checks(inv, {"tax_qbo_taxcode": "3", "tax_calculation": "Exclusive", **(row or {})}, vendor, list(lines), CODES) if not c["ok"]]


class Hold(unittest.TestCase):
    def test_audit_holds(self):       # the wording on the live rows, 24/12/2026
        for why in ("QBO Bill 41103 already holds this (AUDIT26 VC-40b0). Do not push.", "Already recorded in existing QBO Bill 56746. ERP-only KES invoice; do not create another QBO Bill.",
                    "is_return=1 — debit notes need manual QBO entry until Phase 4", "", None):
            self.assertTrue(d.is_hold("BLOCKED", why), why)

    def test_missing_mapping_is_not_a_hold(self):
        self.assertFalse(d.is_hold("BLOCKED", "no QBO Vendor Map for supplier 'X'; line 1: no QBO Account Map for '2210 - Stock'; "
                                              "tax line 1: no QBO Purchase Tax Map for (Domestic VAT | VAT - VCL | 16.0)"))
        self.assertTrue(d.is_hold("BLOCKED", "no QBO Vendor Map for supplier 'X'; QBO Bill 1 already holds this"))
        self.assertFalse(d.is_hold("NEW", None))


class Checks(unittest.TestCase):
    def test_ready(self):
        self.assertEqual(failing(), [])

    def test_what_stops_it(self):
        self.assertEqual(failing(lines=[]), ["Every line has an item or account", "Lines add up to the invoice net", "VAT"])
        self.assertEqual(failing(lines=[{**LINE, "account": None}]), ["Every line has an item or account"])
        self.assertEqual(failing(vendor={"name": "V", "approved": 0}), ["Vendor in QuickBooks"])
        self.assertEqual(failing(row={"tax_qbo_taxcode": "4"}), ["VAT"])
        self.assertEqual(failing(row={"tax_qbo_taxcode": None}), ["VAT"])
        self.assertEqual(failing(row={"qbo_txn_type": "Expense"}), ["Payment and VAT"] * 4)

    def test_fixed_vat_replaces_the_tax_code_check(self):
        self.assertEqual(failing(row={"vat_line_manual": 1, "vat_line_amount": 160, "vat_line_account": "55", "tax_qbo_taxcode": None}), [])

    def test_import_charges(self):
        idf = {"account_head": "5118 - IDF", "description": "IDF", "add_deduct_tax": "Add", "tax_amount": 25, "base_tax_amount": 3250}
        inv = {**INV, "is_import": True, "taxes": [VAT, idf]}
        self.assertEqual(failing(inv), ["Import charges are on the bill"])
        charge = {"description": "Charge: IDF", "amount": 25, "account": None, "item": None, "taxcode": "10"}
        self.assertEqual(failing(inv, lines=[LINE, charge]), ["Every import charge has an account"])
        self.assertEqual(failing(inv, lines=[LINE, {**charge, "account": d.suggested_account("IDF")}]), [])

    def test_tax_choices(self):
        buys = '{"PurchaseTaxRateList": {"TaxRateDetail": [{}]}}'
        codes = [{"name": "3", "tax_code_name": "16.0% S", "description": "Standard", "raw_json": buys}, {"name": "5", "tax_code_name": "14.0% S", "description": "Standard", "raw_json": buys},
                 {"name": "13", "tax_code_name": "Exempt Sale", "description": "Exempt from VAT", "raw_json": "{}"}]
        self.assertEqual(d.tax_choices(codes), [{"value": "3", "label": "Standard (16%)"}])
        self.assertEqual([c["value"] for c in d.tax_choices(codes, {"5"})], ["3", "5"])


class Row(dict):
    __getattr__ = dict.get


class Summary(unittest.TestCase):
    def state(self, rows, docstatus=1, bill=None):
        return qbo_desk._summary(Row(name="PI", docstatus=docstatus, custom_qbo_bill_id=bill), [Row(r) for r in rows])["state"]

    def test_states(self):
        self.assertEqual(self.state([]), "none")
        self.assertEqual(self.state([], docstatus=0), "draft")
        self.assertEqual(self.state([], bill="58366"), "pushed")
        self.assertEqual(self.state([{"docstatus": 0, "push_status": "Pushed", "qbo_bill_id": "58366"}]), "pushed")
        self.assertEqual(self.state([{"docstatus": 0, "push_status": "Pending"}]), "ready")
        self.assertEqual(self.state([{"docstatus": 1, "push_status": "Pending"}]), "sending")
        self.assertEqual(self.state([{"docstatus": 1, "push_status": "Failed", "error_message": "x"}]), "failed")
        # A newer clean row must not hide an older hold, or the bill would go in twice.
        self.assertEqual(self.state([{"docstatus": 0, "push_status": "Pending"}, {"docstatus": 0, "category": "BLOCKED", "block_reason": "Do not push."}]), "hold")

    def test_hold_pushed_and_sending_are_refused_before_any_row_is_touched(self):
        for state in ("hold", "pushed", "sending", "draft"):
            with mock.patch.object(qbo_desk, "_gate"), mock.patch.object(qbo_desk, "_summary", return_value={"state": state, "text": state}), \
                    mock.patch.object(qbo_desk, "_open_row") as opened, mock.patch.object(qbo_desk, "frappe") as fr:
                fr.throw.side_effect = RuntimeError
                for call in (qbo_desk.open_review, lambda n: qbo_desk.save_review(n, "{}"), qbo_desk.push):
                    with self.assertRaises(RuntimeError):
                        call("PI")
                opened.assert_not_called()


if __name__ == "__main__":
    unittest.main()
