"""iTax amounts: what counts as confirmed, and what a KRA answer writes.  python3 -m unittest vcl_procurement.tests.test_itax"""
import types
import unittest

from vcl_procurement.tests.test_port_api import frappe  # noqa: F401  (sets up the frappe stub)
from vcl_procurement.api import itax, itax_rules as r

LOCAL = {"custom_purchase_invoice_type": "Local Purchase", "bill_no": "0190438130000017933"}
VAT = {"account_head": "VAT - VCL", "add_deduct_tax": "Add", "base_tax_amount": 160}


class Status(unittest.TestCase):
    def status(self, vat=160, total=1160, **more):
        return r.status({**LOCAL, **more}, vat, total)

    def test_vat_within_one_shilling_is_confirmed(self):
        self.assertEqual(self.status(custom_kra_tax_amount=160.9, custom_kra_total_amount=1160), r.CONFIRMED)
        self.assertEqual(self.status(custom_kra_tax_amount=162, custom_kra_total_amount=1160), r.VAT_DIFFERS)

    def test_levies_do_not_matter_when_vat_agrees(self):        # Kenya Power, ACC-PINV-2026-00679
        self.assertEqual(r.status({**LOCAL, "custom_kra_tax_amount": 58160.61, "custom_kra_total_amount": 421664.45}, 58160.61, 452176.98), r.CONFIRMED)

    def test_no_vat_compares_the_total(self):
        self.assertEqual(self.status(vat=0, total=15400, custom_kra_total_amount=15400), r.CONFIRMED)
        self.assertEqual(self.status(vat=0, total=15400, custom_kra_total_amount=9000), r.TOTAL_DIFFERS)

    def test_wrong_pin_is_never_confirmed(self):
        self.assertEqual(self.status(custom_kra_tax_amount=160, custom_kra_total_amount=1160, custom_itax_result=r.WRONG_BUYER), r.WRONG_BUYER)

    def test_reasons_without_figures(self):
        self.assertEqual(self.status(), r.NOT_CHECKED)
        self.assertEqual(self.status(custom_kra_pending_verification=1), r.NO_ANSWER)
        self.assertEqual(self.status(custom_kra_recheck="Pending"), r.NO_ANSWER)
        self.assertEqual(self.status(custom_itax_result=r.NOT_FOUND), r.NOT_FOUND)
        self.assertEqual(self.status(bill_no="PRF0503112"), r.NO_NUMBER)
        self.assertEqual(self.status(bill_no=None), r.NO_NUMBER)
        self.assertNotEqual(self.status(bill_no="KRACU0200108526/78"), r.NO_NUMBER)

    def test_imports_and_exempt_suppliers_are_left_out(self):
        self.assertEqual(self.status(custom_purchase_invoice_type="Importation"), r.NOT_NEEDED)
        self.assertEqual(self.status(custom_kra_cuin_exempt=1), r.NOT_NEEDED)

    def test_withholding_is_not_vat_and_is_added_back(self):
        wht = {"account_head": "Withholding VAT - VCL", "add_deduct_tax": "Deduct", "base_tax_amount": 20, "is_tax_withholding_account": 1}
        self.assertEqual(r.our_amounts(1140, [VAT, wht]), (160, 1160))

    def test_debit_note_is_positive(self):
        self.assertEqual(r.our_amounts(-1160, [{**VAT, "base_tax_amount": -160}]), (160, 1160))


class Store(unittest.TestCase):
    def setUp(self):
        self.old, self.had = itax.frappe.db, None
        self.now, itax.now_datetime = getattr(itax, "now_datetime"), lambda: "now"
        itax.frappe.db = types.SimpleNamespace(set_value=lambda *a, **k: self.written.append((a, k)), get_value=lambda *a: self.had)
        self.written = []

    def tearDown(self):
        itax.frappe.db, itax.now_datetime = self.old, self.now

    def test_answer_is_saved_without_touching_modified(self):
        v = itax.store("PI-1", {"valid": True, "tax_amt": -160, "total_inv_amt": -1160, "is_vcl_buyer": True})
        self.assertEqual((v["custom_kra_tax_amount"], v["custom_kra_total_amount"], v["custom_itax_result"]), (160, 1160, r.CONFIRMED))
        self.assertEqual(self.written[0][1], {"update_modified": False})

    def test_silence_never_wipes_figures(self):
        v = itax.store("PI-1", {"valid": False, "timed_out": True})
        self.assertNotIn("custom_kra_total_amount", v)
        self.assertEqual(v["custom_itax_result"], r.NO_ANSWER)
        self.had = r.WRONG_BUYER
        self.assertNotIn("custom_itax_result", itax.store("PI-1", {"valid": False, "timed_out": True}))

    def test_wrong_buyer_and_not_found(self):
        self.assertEqual(itax.store("PI-1", {"valid": True, "is_vcl_buyer": False})["custom_itax_result"], r.WRONG_BUYER)
        self.assertEqual(itax.store("PI-1", {"valid": False, "error": "Please enter valid Middleware Invoice Number"})["custom_itax_result"], r.NOT_FOUND)


if __name__ == "__main__":
    unittest.main()
