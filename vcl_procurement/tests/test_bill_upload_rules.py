"""Bill Upload paste parsing, tested without a bench.

    python3 -m unittest vcl_procurement.tests.test_bill_upload_rules
"""
import sys
import unittest

sys.path.insert(0, __file__.rsplit("/vcl_procurement/tests/", 1)[0])
from vcl_procurement.api import bill_upload_rules as R  # noqa: E402

QBO_HEADER = "Post?\tType\tBill Date\tDue Date\tBill No\tVendor\tProduct/Service\tDescription\tQty\tRate\tAmount\tAccount\tClass\tCurrency"


class TestColumns(unittest.TestCase):
    def test_qbo_template_headers(self):
        col = R.map_columns(QBO_HEADER)
        self.assertEqual(col["supplier"], 5)
        self.assertEqual(col["item_code"], 6)
        self.assertEqual(col["rate"], 9)            # Rate wins over Amount
        self.assertEqual(col["posting_date"], 2)
        self.assertEqual(col["expense_account"], 11)
        self.assertEqual(col["cost_center"], 12)

    def test_amount_only_sheet(self):
        col = R.map_columns("Date\tVendor\tAmount\tMemo")
        self.assertEqual((col["posting_date"], col["supplier"], col["rate"], col["description"]), (0, 1, 2, 3))
        self.assertNotIn("qty", col)

    def test_header_with_nbsp_and_case(self):
        self.assertEqual(R.map_columns("SUPPLIER\xa0NAME\tbill\xa0no")["bill_no"], 1)


class TestLine(unittest.TestCase):
    col = R.map_columns(QBO_HEADER)

    def parse(self, line):
        return R.parse_line(line.split("\t"), self.col)

    def test_bill(self):
        row, raw, notes = self.parse("Yes\tBill\t15/11/2026\t15/12/2026\t102509\tNELION INSURANCE BROKERS LIMITED\tINSURANCE-BOND\tRisk note\t1\t11,050.00\t11,050.00\t5114.1 Bond Insurance\tMain\tKES")
        self.assertEqual(notes, [])
        self.assertEqual(row["entry_type"], "Bill")
        self.assertEqual((row["posting_date"], row["due_date"]), ("2026-11-15", "2026-12-15"))
        self.assertEqual((row["qty"], row["rate"], row["post"]), (1, 11050.0, 1))
        self.assertEqual(raw["item_code"], "INSURANCE-BOND")

    def test_credit_note_is_positive(self):
        row, _, _ = self.parse("Yes\tVendor Credit\t15/11/2026\t\tCN1\tNelion\tX\t\t1\t(9,800.00)\t\t\t\t")
        self.assertEqual((row["entry_type"], row["rate"]), ("Credit Note", 9800.0))

    def test_negative_amount_means_credit(self):
        row, _, _ = self.parse("Yes\t\t2026-11-15\t\tCN2\tNelion\tX\t\t1\t-3214\t\t\t\t")
        self.assertEqual((row["entry_type"], row["rate"]), ("Credit Note", 3214.0))

    def test_post_no_and_bad_date(self):
        row, _, notes = self.parse("No\tBill\t31/31/2026\t\tB1\tNelion\tX\t\t1\t100\t\t\t\t")
        self.assertEqual(row["post"], 0)
        self.assertIn("date '31/31/2026' not understood", notes)
        self.assertIn("no posting date", notes)

    def test_no_post_column_means_post(self):
        col = R.map_columns("Date\tVendor\tAmount")
        row, _, notes = R.parse_line(["01-Nov-2026", "Nelion", "KES 500"], col)
        self.assertEqual((row["post"], row["posting_date"], row["rate"], notes), (1, "2026-11-01", 500.0, []))


class TestAccounts(unittest.TestCase):
    def test_candidates(self):
        self.assertEqual(R.account_candidates("5114.1 Bond Insurance"), ["5114.1 bond insurance", "5114.1"])
        self.assertIn("bond insurance", R.account_candidates("Insurance:Bond Insurance"))


if __name__ == "__main__":
    unittest.main()
