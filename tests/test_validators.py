"""validators 模块的单元测试：金额、日期、月份、类型、分类、备注。"""

import unittest
from datetime import date

from ledger import validators


class ParseAmountTests(unittest.TestCase):
    def test_integer_amount(self):
        self.assertEqual(validators.parse_amount("35"), 3500)
        self.assertEqual(validators.parse_amount("100"), 10000)

    def test_decimal_amount(self):
        self.assertEqual(validators.parse_amount("35.5"), 3550)
        self.assertEqual(validators.parse_amount("35.50"), 3550)
        self.assertEqual(validators.parse_amount("0.29"), 29)
        self.assertEqual(validators.parse_amount("0.01"), 1)

    def test_surrounding_spaces_are_ignored(self):
        self.assertEqual(validators.parse_amount("  12.30  "), 1230)

    def test_maximum_amount_is_accepted(self):
        self.assertEqual(validators.parse_amount("99999999.99"), validators.MAX_AMOUNT_CENTS)

    def test_invalid_amounts_are_rejected(self):
        for bad in ["", "abc", "-5", "0", "0.00", "35.555", "35.", ".5", "100000000", "1e2"]:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    validators.parse_amount(bad)


class FormatAmountTests(unittest.TestCase):
    def test_formats_two_decimals(self):
        self.assertEqual(validators.format_amount(3550), "35.50")
        self.assertEqual(validators.format_amount(5), "0.05")
        self.assertEqual(validators.format_amount(0), "0.00")
        self.assertEqual(validators.format_amount(10000), "100.00")

    def test_negative_amount_keeps_sign(self):
        self.assertEqual(validators.format_amount(-12000), "-120.00")
        self.assertEqual(validators.format_amount(-5), "-0.05")

    def test_round_trip_with_parse_amount(self):
        for text in ["0.01", "35.50", "99999999.99"]:
            with self.subTest(text=text):
                self.assertEqual(validators.format_amount(validators.parse_amount(text)), text)


class DateAndMonthTests(unittest.TestCase):
    def test_valid_date(self):
        self.assertEqual(validators.validate_date("2026-12-16"), "2026-12-16")
        self.assertEqual(validators.validate_date(" 2026-02-28 "), "2026-02-28")

    def test_invalid_date(self):
        for bad in ["", "2026/12/16", "2026-2-1", "2026-02-30", "2026-13-01", "abc"]:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    validators.validate_date(bad)

    def test_valid_month(self):
        self.assertEqual(validators.validate_month("2026-12"), "2026-12")
        self.assertEqual(validators.validate_month("2026-01"), "2026-01")

    def test_invalid_month(self):
        for bad in ["", "2026-13", "2026-00", "2026-1", "202612", "abcd-ef", "1969-12"]:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    validators.validate_month(bad)

    def test_today_and_current_month_formats(self):
        today = validators.today_str()
        self.assertEqual(today, date.today().isoformat())
        self.assertRegex(today, r"^\d{4}-\d{2}-\d{2}$")
        self.assertRegex(validators.current_month(), r"^\d{4}-\d{2}$")


class TypeCategoryNoteTests(unittest.TestCase):
    def test_validate_type_accepts_multiple_spellings(self):
        self.assertEqual(validators.validate_type("1"), "expense")
        self.assertEqual(validators.validate_type("支出"), "expense")
        self.assertEqual(validators.validate_type("expense"), "expense")
        self.assertEqual(validators.validate_type("2"), "income")
        self.assertEqual(validators.validate_type("收入"), "income")
        self.assertEqual(validators.validate_type("income"), "income")
        with self.assertRaises(ValueError):
            validators.validate_type("3")

    def test_validate_category(self):
        self.assertEqual(validators.validate_category("  餐饮 "), "餐饮")
        self.assertEqual(validators.validate_category("自定义分类"), "自定义分类")
        self.assertEqual(validators.validate_category("学" * 20), "学" * 20)

    def test_invalid_category(self):
        for bad in ["", "   ", "*", "a,b", "a\nb", "学" * 21]:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    validators.validate_category(bad)

    def test_validate_note(self):
        self.assertEqual(validators.validate_note("  午饭 "), "午饭")
        self.assertEqual(validators.validate_note(""), "")
        self.assertEqual(validators.validate_note("备" * 200), "备" * 200)
        with self.assertRaises(ValueError):
            validators.validate_note("备" * 201)

    def test_categories_for(self):
        self.assertIn("餐饮", validators.categories_for("expense"))
        self.assertIn("工资", validators.categories_for("income"))
        # 返回的默认分类都能通过分类校验
        for tx_type in ("expense", "income"):
            for name in validators.categories_for(tx_type):
                self.assertEqual(validators.validate_category(name), name)


if __name__ == "__main__":
    unittest.main()
