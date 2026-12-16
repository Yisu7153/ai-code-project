"""reports 模块的单元测试：月度报表、分类占比、预算执行、超支提醒。"""

import unittest

from ledger import db, reports, repository
from ledger.models import EXPENSE, INCOME, TOTAL_BUDGET_CATEGORY


class ReportTestCase(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        db.init_db(self.conn)
        # 2026-11 的数据
        repository.add_transaction(self.conn, INCOME, 5000, "工资", "2026-11-10")
        repository.add_transaction(self.conn, EXPENSE, 1000, "餐饮", "2026-11-05")
        # 2026-12 的数据：收入 8100.00，支出 100.50，共 6 笔
        repository.add_transaction(self.conn, INCOME, 800000, "工资", "2026-12-10")
        repository.add_transaction(self.conn, INCOME, 10000, "理财", "2026-12-11")
        repository.add_transaction(self.conn, EXPENSE, 3550, "餐饮", "2026-12-16")
        repository.add_transaction(self.conn, EXPENSE, 4500, "餐饮", "2026-12-16")
        repository.add_transaction(self.conn, EXPENSE, 800, "交通", "2026-12-16")
        repository.add_transaction(self.conn, EXPENSE, 1200, "购物", "2026-12-16")

    def tearDown(self):
        self.conn.close()


class MonthlyReportTests(ReportTestCase):
    def test_totals_and_count(self):
        report = reports.monthly_report(self.conn, "2026-12")
        self.assertEqual(report.month, "2026-12")
        self.assertEqual(report.income_cents, 810000)
        self.assertEqual(report.expense_cents, 10050)
        self.assertEqual(report.balance_cents, 810000 - 10050)
        self.assertEqual(report.tx_count, 6)

    def test_expense_category_stats_sorted_by_total_desc(self):
        report = reports.monthly_report(self.conn, "2026-12")
        stats = report.expense_by_category
        self.assertEqual([s.category for s in stats], ["餐饮", "购物", "交通"])
        self.assertEqual([s.total_cents for s in stats], [8050, 1200, 800])
        self.assertEqual([s.count for s in stats], [2, 1, 1])
        self.assertEqual([s.percent for s in stats], [80.1, 11.9, 8.0])
        self.assertAlmostEqual(sum(s.percent for s in stats), 100.0, places=6)

    def test_income_category_stats(self):
        report = reports.monthly_report(self.conn, "2026-12")
        stats = report.income_by_category
        self.assertEqual([s.category for s in stats], ["工资", "理财"])
        self.assertEqual([s.total_cents for s in stats], [800000, 10000])
        self.assertEqual([s.percent for s in stats], [98.8, 1.2])

    def test_empty_month(self):
        report = reports.monthly_report(self.conn, "2026-10")
        self.assertEqual(report.income_cents, 0)
        self.assertEqual(report.expense_cents, 0)
        self.assertEqual(report.balance_cents, 0)
        self.assertEqual(report.tx_count, 0)
        self.assertEqual(report.expense_by_category, [])
        self.assertEqual(report.income_by_category, [])

    def test_percent_rounds_to_one_decimal(self):
        # 2026-10：三个分类各 1.00 元，各占 33.3%
        for category in ["餐饮", "交通", "购物"]:
            repository.add_transaction(self.conn, EXPENSE, 100, category, "2026-10-01")
        report = reports.monthly_report(self.conn, "2026-10")
        self.assertEqual([s.percent for s in report.expense_by_category], [33.3, 33.3, 33.3])

    def test_invalid_month_raises(self):
        with self.assertRaises(ValueError):
            reports.monthly_report(self.conn, "2026-13")


class BudgetStatusTests(ReportTestCase):
    def set_default_budgets(self):
        # 大小都选整除友好的数字，方便断言百分比
        repository.set_budget(self.conn, "2026-12", TOTAL_BUDGET_CATEGORY, 20100)  # 总预算 201.00
        repository.set_budget(self.conn, "2026-12", "餐饮", 8050)  # 恰好等于餐饮支出
        repository.set_budget(self.conn, "2026-12", "交通", 500)  # 小于交通支出 -> 超支
        repository.set_budget(self.conn, "2026-12", "娱乐", 10000)  # 没有支出

    def test_no_budgets_returns_empty(self):
        self.assertEqual(reports.budget_statuses(self.conn, "2026-12"), [])

    def test_statuses_for_total_category_and_unused(self):
        self.set_default_budgets()
        statuses = reports.budget_statuses(self.conn, "2026-12")
        # 顺序：总预算在前，其余按分类名排序（交通、娱乐、餐饮）
        self.assertEqual(
            [s.category for s in statuses],
            [TOTAL_BUDGET_CATEGORY, "交通", "娱乐", "餐饮"],
        )
        by_cat = {s.category: s for s in statuses}

        total = by_cat[TOTAL_BUDGET_CATEGORY]
        self.assertEqual(total.spent_cents, 10050)  # 只统计支出，不含收入
        self.assertEqual(total.remaining_cents, 20100 - 10050)
        self.assertEqual(total.percent, 50.0)
        self.assertFalse(total.over_budget)

        traffic = by_cat["交通"]
        self.assertEqual(traffic.spent_cents, 800)
        self.assertEqual(traffic.remaining_cents, -300)
        self.assertEqual(traffic.percent, 160.0)
        self.assertTrue(traffic.over_budget)

        fun = by_cat["娱乐"]
        self.assertEqual(fun.spent_cents, 0)
        self.assertEqual(fun.remaining_cents, 10000)
        self.assertEqual(fun.percent, 0.0)
        self.assertFalse(fun.over_budget)

    def test_spending_exactly_equal_to_budget_is_not_over(self):
        self.set_default_budgets()
        statuses = {s.category: s for s in reports.budget_statuses(self.conn, "2026-12")}
        food = statuses["餐饮"]
        self.assertEqual(food.spent_cents, 8050)
        self.assertEqual(food.remaining_cents, 0)
        self.assertEqual(food.percent, 100.0)
        self.assertFalse(food.over_budget)

    def test_invalid_month_raises(self):
        with self.assertRaises(ValueError):
            reports.budget_statuses(self.conn, "bad-month")


class OverBudgetAlertTests(ReportTestCase):
    def test_no_budgets_no_alerts(self):
        self.assertEqual(reports.over_budget_alerts(self.conn, "2026-12"), [])

    def test_only_over_budget_budgets_alert(self):
        repository.set_budget(self.conn, "2026-12", TOTAL_BUDGET_CATEGORY, 20100)
        repository.set_budget(self.conn, "2026-12", "餐饮", 5000)
        repository.set_budget(self.conn, "2026-12", "交通", 800)  # 恰好花完不算超支
        alerts = reports.over_budget_alerts(self.conn, "2026-12")
        self.assertEqual([s.category for s in alerts], ["餐饮"])

    def test_alerts_filtered_by_expense_category(self):
        repository.set_budget(self.conn, "2026-12", TOTAL_BUDGET_CATEGORY, 5000)  # 总预算超支
        repository.set_budget(self.conn, "2026-12", "餐饮", 8050)  # 恰好花完
        repository.set_budget(self.conn, "2026-12", "交通", 500)  # 超支

        # 交通支出：相关的是总预算 + 交通预算
        self.assertEqual(
            [s.category for s in reports.over_budget_alerts(self.conn, "2026-12", "交通")],
            [TOTAL_BUDGET_CATEGORY, "交通"],
        )
        # 餐饮支出：餐饮预算没超，但总预算超了
        self.assertEqual(
            [s.category for s in reports.over_budget_alerts(self.conn, "2026-12", "餐饮")],
            [TOTAL_BUDGET_CATEGORY],
        )
        # 娱乐支出：娱乐没有单独预算，但总预算已超支（管所有支出），所以仍提醒总预算
        self.assertEqual(
            [s.category for s in reports.over_budget_alerts(self.conn, "2026-12", "娱乐")],
            [TOTAL_BUDGET_CATEGORY],
        )

    def test_unrelated_category_gets_no_alert_when_total_is_fine(self):
        repository.set_budget(self.conn, "2026-12", TOTAL_BUDGET_CATEGORY, 20100)  # 未超支
        repository.set_budget(self.conn, "2026-12", "餐饮", 5000)  # 餐饮预算超支
        # 交通支出与超支的餐饮预算无关，总预算也正常 -> 没有提醒
        self.assertEqual(reports.over_budget_alerts(self.conn, "2026-12", "交通"), [])


if __name__ == "__main__":
    unittest.main()
