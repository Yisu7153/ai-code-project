"""repository 模块的单元测试：记录增删改查、筛选、预算、恢复。"""

import unittest

from ledger import db, repository
from ledger.models import EXPENSE, INCOME, TOTAL_BUDGET_CATEGORY, Budget, Transaction


class RepositoryTestCase(unittest.TestCase):
    """所有 repository 测试的基类：每个测试都使用独立的内存数据库。"""

    def setUp(self):
        self.conn = db.connect(":memory:")
        db.init_db(self.conn)

    def tearDown(self):
        self.conn.close()

    def add_expense(self, cents, category="餐饮", day="2026-12-16", note=""):
        return repository.add_transaction(
            self.conn, EXPENSE, cents, category, day, note
        )

    def add_income(self, cents, category="工资", day="2026-12-16", note=""):
        return repository.add_transaction(
            self.conn, INCOME, cents, category, day, note
        )


class TransactionCrudTests(RepositoryTestCase):
    def test_add_and_get(self):
        tx_id = self.add_expense(3550, "餐饮", "2026-12-16", "午饭")
        tx = repository.get_transaction(self.conn, tx_id)
        self.assertIsNotNone(tx)
        self.assertEqual(tx.id, tx_id)
        self.assertEqual(tx.type, EXPENSE)
        self.assertEqual(tx.amount_cents, 3550)
        self.assertEqual(tx.category, "餐饮")
        self.assertEqual(tx.date, "2026-12-16")
        self.assertEqual(tx.note, "午饭")
        self.assertTrue(tx.created_at)  # 自动记录了创建时间

    def test_get_missing_returns_none(self):
        self.assertIsNone(repository.get_transaction(self.conn, 999))

    def test_add_rejects_invalid_fields(self):
        with self.assertRaises(ValueError):
            repository.add_transaction(self.conn, "other", 100, "餐饮", "2026-12-16")
        with self.assertRaises(ValueError):
            repository.add_transaction(self.conn, EXPENSE, 0, "餐饮", "2026-12-16")
        with self.assertRaises(ValueError):
            repository.add_transaction(self.conn, EXPENSE, -100, "餐饮", "2026-12-16")
        with self.assertRaises(ValueError):
            repository.add_transaction(self.conn, EXPENSE, 100, "餐饮", "2026-13-01")
        # 校验失败不应写入任何数据
        self.assertEqual(repository.list_transactions(self.conn), [])

    def test_update_existing(self):
        tx_id = self.add_expense(3550, "餐饮", "2026-12-16", "午饭")
        ok = repository.update_transaction(
            self.conn, tx_id, INCOME, 500000, "工资", "2026-12-15", "补发"
        )
        self.assertTrue(ok)
        tx = repository.get_transaction(self.conn, tx_id)
        self.assertEqual(tx.type, INCOME)
        self.assertEqual(tx.amount_cents, 500000)
        self.assertEqual(tx.category, "工资")
        self.assertEqual(tx.date, "2026-12-15")
        self.assertEqual(tx.note, "补发")

    def test_update_missing_returns_false(self):
        ok = repository.update_transaction(
            self.conn, 999, EXPENSE, 100, "餐饮", "2026-12-16", ""
        )
        self.assertFalse(ok)

    def test_update_rejects_invalid_fields_and_keeps_original(self):
        tx_id = self.add_expense(3550, "餐饮", "2026-12-16", "午饭")
        with self.assertRaises(ValueError):
            repository.update_transaction(
                self.conn, tx_id, EXPENSE, -1, "餐饮", "2026-12-16", ""
            )
        with self.assertRaises(ValueError):
            repository.update_transaction(
                self.conn, tx_id, EXPENSE, 100, "餐饮", "2026-13-99", ""
            )
        with self.assertRaises(ValueError):
            repository.update_transaction(
                self.conn, tx_id, "unknown", 100, "餐饮", "2026-12-16", ""
            )
        tx = repository.get_transaction(self.conn, tx_id)
        self.assertEqual(tx.amount_cents, 3550)
        self.assertEqual(tx.date, "2026-12-16")
        self.assertEqual(tx.note, "午饭")

    def test_delete_existing_and_missing(self):
        tx_id = self.add_expense(100)
        self.assertTrue(repository.delete_transaction(self.conn, tx_id))
        self.assertIsNone(repository.get_transaction(self.conn, tx_id))
        self.assertFalse(repository.delete_transaction(self.conn, tx_id))

    def test_update_and_delete_missing_id_leave_other_records_untouched(self):
        tx_id = self.add_expense(3550, "餐饮", "2026-12-16", "午饭")
        self.assertFalse(
            repository.update_transaction(
                self.conn, 999, INCOME, 100, "工资", "2026-12-15", "改错"
            )
        )
        self.assertFalse(repository.delete_transaction(self.conn, 999))
        tx = repository.get_transaction(self.conn, tx_id)
        self.assertEqual(tx.type, EXPENSE)
        self.assertEqual(tx.amount_cents, 3550)
        self.assertEqual(tx.category, "餐饮")
        self.assertEqual(tx.date, "2026-12-16")
        self.assertEqual(tx.note, "午饭")


class TransactionQueryTests(RepositoryTestCase):
    def setUp(self):
        super().setUp()
        # 故意不按日期顺序插入，验证排序由查询负责
        self.t1 = self.add_expense(1000, "餐饮", "2026-12-10")
        self.t2 = self.add_expense(2000, "交通", "2026-12-16")
        self.t3 = self.add_income(500000, "工资", "2026-12-16")
        self.t4 = self.add_expense(3000, "餐饮", "2026-11-30")

    def test_order_is_date_desc_then_id_desc(self):
        ids = [tx.id for tx in repository.list_transactions(self.conn)]
        self.assertEqual(ids, [self.t3, self.t2, self.t1, self.t4])

    def test_filter_by_month(self):
        txs = repository.list_transactions(self.conn, month="2026-12")
        self.assertEqual({tx.id for tx in txs}, {self.t1, self.t2, self.t3})

    def test_filter_by_type(self):
        txs = repository.list_transactions(self.conn, tx_type=EXPENSE)
        self.assertEqual({tx.id for tx in txs}, {self.t1, self.t2, self.t4})

    def test_filter_by_category(self):
        txs = repository.list_transactions(self.conn, category="餐饮")
        self.assertEqual([tx.id for tx in txs], [self.t1, self.t4])

    def test_combined_filters(self):
        txs = repository.list_transactions(
            self.conn, month="2026-12", tx_type=EXPENSE, category="交通"
        )
        self.assertEqual([tx.id for tx in txs], [self.t2])

    def test_limit_and_offset(self):
        self.assertEqual(
            [tx.id for tx in repository.list_transactions(self.conn, limit=2)],
            [self.t3, self.t2],
        )
        self.assertEqual(
            [tx.id for tx in repository.list_transactions(self.conn, limit=2, offset=1)],
            [self.t2, self.t1],
        )

    def test_category_totals(self):
        totals = repository.category_totals(self.conn, "2026-12", EXPENSE)
        # [(分类, 合计金额分, 笔数)]，按合计降序
        self.assertEqual(totals, [("交通", 2000, 1), ("餐饮", 1000, 1)])

    def test_filter_by_start_date_is_inclusive(self):
        txs = repository.list_transactions(self.conn, start_date="2026-12-16")
        self.assertEqual([tx.id for tx in txs], [self.t3, self.t2])

    def test_filter_by_end_date_is_inclusive(self):
        txs = repository.list_transactions(self.conn, end_date="2026-12-10")
        self.assertEqual([tx.id for tx in txs], [self.t1, self.t4])

    def test_filter_by_date_range_is_inclusive(self):
        txs = repository.list_transactions(
            self.conn, start_date="2026-12-10", end_date="2026-12-16"
        )
        self.assertEqual([tx.id for tx in txs], [self.t3, self.t2, self.t1])

    def test_date_range_combined_with_month_type_and_category(self):
        txs = repository.list_transactions(
            self.conn,
            month="2026-12",
            start_date="2026-12-16",
            end_date="2026-12-31",
            tx_type=EXPENSE,
        )
        self.assertEqual([tx.id for tx in txs], [self.t2])

        # 月份与日期范围取交集：11 月的记录被月份条件排除
        txs = repository.list_transactions(
            self.conn, month="2026-12", start_date="2026-11-01", end_date="2026-12-31"
        )
        self.assertEqual({tx.id for tx in txs}, {self.t1, self.t2, self.t3})

    def test_date_range_with_limit_and_offset(self):
        self.assertEqual(
            [
                tx.id
                for tx in repository.list_transactions(
                    self.conn, start_date="2026-12-01", limit=1, offset=1
                )
            ],
            [self.t2],
        )

    def test_invalid_date_filters_raise(self):
        with self.assertRaises(ValueError):
            repository.list_transactions(self.conn, start_date="2026-13-01")
        with self.assertRaises(ValueError):
            repository.list_transactions(self.conn, end_date="not-a-date")
        with self.assertRaises(ValueError):
            repository.list_transactions(
                self.conn, start_date="2026-12-16", end_date="2026-12-10"
            )

    def test_count_transactions(self):
        self.assertEqual(repository.count_transactions(self.conn), 4)
        self.assertEqual(repository.count_transactions(self.conn, month="2026-12"), 3)
        self.assertEqual(
            repository.count_transactions(self.conn, month="2026-12", tx_type=EXPENSE), 2
        )
        self.assertEqual(repository.count_transactions(self.conn, category="餐饮"), 2)
        self.assertEqual(
            repository.count_transactions(
                self.conn, start_date="2026-12-10", end_date="2026-12-16"
            ),
            3,
        )
        self.assertEqual(
            repository.count_transactions(
                self.conn, start_date="2026-12-10", end_date="2026-12-16", tx_type=INCOME
            ),
            1,
        )
        self.assertEqual(repository.count_transactions(self.conn, month="2026-10"), 0)

    def test_count_transactions_rejects_invalid_range(self):
        with self.assertRaises(ValueError):
            repository.count_transactions(
                self.conn, start_date="2026-12-16", end_date="2026-12-10"
            )

    def test_transaction_totals(self):
        self.assertEqual(repository.transaction_totals(self.conn), (500000, 6000))
        self.assertEqual(
            repository.transaction_totals(self.conn, month="2026-12"), (500000, 3000)
        )
        self.assertEqual(
            repository.transaction_totals(
                self.conn, start_date="2026-11-30", end_date="2026-12-10"
            ),
            (0, 4000),
        )
        self.assertEqual(
            repository.transaction_totals(self.conn, month="2026-12", tx_type=INCOME),
            (500000, 0),
        )
        self.assertEqual(
            repository.transaction_totals(self.conn, category="餐饮"), (0, 4000)
        )
        self.assertEqual(repository.transaction_totals(self.conn, month="2026-10"), (0, 0))

    def test_transaction_totals_rejects_invalid_filters(self):
        with self.assertRaises(ValueError):
            repository.transaction_totals(self.conn, start_date="bad")
        with self.assertRaises(ValueError):
            repository.transaction_totals(self.conn, tx_type="other")


class BudgetTests(RepositoryTestCase):
    def test_set_get_and_overwrite(self):
        repository.set_budget(self.conn, "2026-12", TOTAL_BUDGET_CATEGORY, 300000)
        budget = repository.get_budget(self.conn, "2026-12", TOTAL_BUDGET_CATEGORY)
        self.assertEqual(budget.amount_cents, 300000)

        # 再次设置同一项目 = 更新金额，而不是报错或产生两行
        repository.set_budget(self.conn, "2026-12", TOTAL_BUDGET_CATEGORY, 250000)
        budget = repository.get_budget(self.conn, "2026-12", TOTAL_BUDGET_CATEGORY)
        self.assertEqual(budget.amount_cents, 250000)
        self.assertEqual(len(repository.list_budgets(self.conn, "2026-12")), 1)

    def test_get_missing_budget_returns_none(self):
        self.assertIsNone(repository.get_budget(self.conn, "2026-12", "餐饮"))

    def test_list_order_total_first_then_category(self):
        repository.set_budget(self.conn, "2026-12", "餐饮", 100000)
        repository.set_budget(self.conn, "2026-12", "交通", 50000)
        repository.set_budget(self.conn, "2026-12", TOTAL_BUDGET_CATEGORY, 300000)
        categories = [b.category for b in repository.list_budgets(self.conn, "2026-12")]
        self.assertEqual(categories, [TOTAL_BUDGET_CATEGORY, "交通", "餐饮"])

    def test_budgets_are_scoped_by_month(self):
        repository.set_budget(self.conn, "2026-12", "餐饮", 100000)
        repository.set_budget(self.conn, "2026-11", "餐饮", 80000)
        self.assertEqual(len(repository.list_budgets(self.conn, "2026-12")), 1)
        self.assertEqual(repository.get_budget(self.conn, "2026-11", "餐饮").amount_cents, 80000)
        self.assertEqual(len(repository.list_all_budgets(self.conn)), 2)

    def test_delete_budget(self):
        repository.set_budget(self.conn, "2026-12", "餐饮", 100000)
        self.assertTrue(repository.delete_budget(self.conn, "2026-12", "餐饮"))
        self.assertIsNone(repository.get_budget(self.conn, "2026-12", "餐饮"))
        self.assertFalse(repository.delete_budget(self.conn, "2026-12", "餐饮"))

    def test_budget_rejects_invalid_input(self):
        with self.assertRaises(ValueError):
            repository.set_budget(self.conn, "2026-13", "餐饮", 100)
        with self.assertRaises(ValueError):
            repository.set_budget(self.conn, "2026-12", "餐饮", 0)


class ClearAndRestoreTests(RepositoryTestCase):
    def test_clear_all_empties_both_tables(self):
        self.add_expense(100)
        repository.set_budget(self.conn, "2026-12", "餐饮", 1000)
        repository.clear_all(self.conn)
        self.assertEqual(repository.list_transactions(self.conn), [])
        self.assertEqual(repository.list_all_budgets(self.conn), [])

    def test_restore_all_replaces_existing_data_and_keeps_ids(self):
        self.add_expense(999, "购物", "2026-12-01")
        repository.set_budget(self.conn, "2026-12", "购物", 500)

        transactions = [
            Transaction(
                id=7,
                type=INCOME,
                amount_cents=500000,
                category="工资",
                date="2026-12-10",
                note="",
                created_at="2026-12-10T09:00:00",
            )
        ]
        budgets = [Budget(month="2026-12", category="餐饮", amount_cents=100000)]
        repository.restore_all(self.conn, transactions, budgets)

        all_txs = repository.list_transactions(self.conn)
        self.assertEqual(len(all_txs), 1)
        self.assertEqual(all_txs[0].id, 7)
        self.assertEqual([b.category for b in repository.list_all_budgets(self.conn)], ["餐饮"])

    def test_restore_all_assigns_id_when_none(self):
        repository.restore_all(
            self.conn,
            [
                Transaction(
                    id=None,
                    type=EXPENSE,
                    amount_cents=100,
                    category="餐饮",
                    date="2026-12-16",
                    note="",
                    created_at="2026-12-16T10:00:00",
                )
            ],
            [],
        )
        txs = repository.list_transactions(self.conn)
        self.assertEqual(len(txs), 1)
        self.assertIsNotNone(txs[0].id)


if __name__ == "__main__":
    unittest.main()
