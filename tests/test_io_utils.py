"""io_utils 模块的单元测试：CSV/JSON 导出导入、坏行处理、失败回滚。"""

import json
import tempfile
import unittest
from pathlib import Path

from ledger import db, io_utils, repository
from ledger.models import EXPENSE, INCOME, TOTAL_BUDGET_CATEGORY


class IoTestCase(unittest.TestCase):
    """每个测试使用独立的临时目录 + 独立的内存数据库。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.conn = db.connect(":memory:")
        db.init_db(self.conn)
        repository.add_transaction(self.conn, EXPENSE, 3550, "餐饮", "2026-12-16", "午饭,加饮料")
        repository.add_transaction(self.conn, INCOME, 800000, "工资", "2026-12-10", "")
        repository.add_transaction(self.conn, EXPENSE, 500, "交通", "2026-11-02", "地铁")
        repository.set_budget(self.conn, "2026-12", TOTAL_BUDGET_CATEGORY, 300000)
        repository.set_budget(self.conn, "2026-12", "餐饮", 100000)
        repository.set_budget(self.conn, "2026-11", "餐饮", 80000)

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def new_conn(self):
        conn = db.connect(":memory:")
        db.init_db(conn)
        return conn


class CsvTests(IoTestCase):
    def test_export_csv_all_records(self):
        path = self.dir / "all.csv"
        count = io_utils.export_csv(self.conn, path)
        self.assertEqual(count, 3)

        raw = path.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))  # UTF-8 BOM，Excel 识别用
        lines = path.read_text(encoding="utf-8-sig").splitlines()
        self.assertEqual(lines[0], "类型,金额,分类,日期,备注")
        self.assertEqual(len(lines), 4)
        # 按日期正序导出；备注里的逗号被 csv 模块自动加了引号
        self.assertEqual(lines[1], "支出,5.00,交通,2026-11-02,地铁")
        self.assertEqual(lines[2], "收入,8000.00,工资,2026-12-10,")
        self.assertEqual(lines[3], '支出,35.50,餐饮,2026-12-16,"午饭,加饮料"')

    def test_export_csv_month_filter(self):
        path = self.dir / "dec.csv"
        count = io_utils.export_csv(self.conn, path, month="2026-12")
        self.assertEqual(count, 2)
        lines = path.read_text(encoding="utf-8-sig").splitlines()
        self.assertEqual(len(lines), 3)  # 表头 + 2 行

    def test_export_csv_invalid_month_raises_without_creating_file(self):
        path = self.dir / "bad.csv"
        with self.assertRaises(ValueError):
            io_utils.export_csv(self.conn, path, month="2026-13")
        self.assertFalse(path.exists())

    def test_csv_export_then_import_round_trip(self):
        path = self.dir / "roundtrip.csv"
        io_utils.export_csv(self.conn, path)

        target = self.new_conn()
        try:
            result = io_utils.import_csv(target, path)
            self.assertEqual(result.success_count, 3)
            self.assertEqual(result.errors, [])

            txs = repository.list_transactions(target)
            self.assertEqual(len(txs), 3)
            # CSV 没有 id 列，导入时会按导出顺序重新分配 id；用「分类 + 日期」定位记录
            by_key = {(tx.category, tx.date): tx for tx in txs}
            food = by_key[("餐饮", "2026-12-16")]
            self.assertEqual(food.amount_cents, 3550)
            self.assertEqual(food.note, "午饭,加饮料")  # 带逗号的备注无损还原
            salary = by_key[("工资", "2026-12-10")]
            self.assertEqual(salary.type, INCOME)
            self.assertEqual(salary.amount_cents, 800000)
            traffic = by_key[("交通", "2026-11-02")]
            self.assertEqual(traffic.amount_cents, 500)
        finally:
            target.close()

    def test_import_csv_skips_bad_rows_and_reports_line_numbers(self):
        path = self.dir / "partial.csv"
        path.write_text(
            "类型,金额,分类,日期,备注\n"
            "支出,12.50,交通,2026-12-17,地铁\n"
            "支出,abc,交通,2026-12-17,坏金额\n"
            "收入,100,工资,2026-13-01,坏日期\n"
            "\n"
            "支出,8.00,餐饮,2026-12-17,早餐\n",
            encoding="utf-8-sig",
        )
        result = io_utils.import_csv(self.conn, path)
        self.assertEqual(result.success_count, 2)
        self.assertEqual(len(result.errors), 2)
        self.assertTrue(result.errors[0].startswith("第 3 行："))
        self.assertIn("金额", result.errors[0])
        self.assertTrue(result.errors[1].startswith("第 4 行："))
        self.assertIn("日期", result.errors[1])

        # 原有 3 条 + 新导入 2 条
        txs = repository.list_transactions(self.conn)
        self.assertEqual(len(txs), 5)

    def test_import_csv_supports_gbk_encoding(self):
        path = self.dir / "gbk.csv"
        content = "类型,金额,分类,日期,备注\n支出,6.00,餐饮,2026-12-17,豆浆\n"
        path.write_bytes(content.encode("gbk"))
        result = io_utils.import_csv(self.conn, path)
        self.assertEqual(result.success_count, 1)
        self.assertEqual(result.errors, [])
        newest = repository.list_transactions(self.conn)[0]
        self.assertEqual(newest.note, "豆浆")
        self.assertEqual(newest.category, "餐饮")

    def test_import_csv_missing_columns_raises(self):
        path = self.dir / "missing.csv"
        path.write_text("类型,金额\n支出,1.00\n", encoding="utf-8-sig")
        with self.assertRaises(ValueError):
            io_utils.import_csv(self.conn, path)

    def test_import_csv_empty_file_raises(self):
        path = self.dir / "empty.csv"
        path.write_text("", encoding="utf-8")
        with self.assertRaises(ValueError):
            io_utils.import_csv(self.conn, path)

    def test_import_csv_missing_file_raises(self):
        with self.assertRaises(ValueError):
            io_utils.import_csv(self.conn, self.dir / "nope.csv")

    def test_import_csv_bad_encoding_raises(self):
        path = self.dir / "binary.csv"
        path.write_bytes(b"\xff\xfe\x00\x81\x82\x83\x84")
        with self.assertRaises(ValueError):
            io_utils.import_csv(self.conn, path)


class JsonTests(IoTestCase):
    def test_export_json_structure_and_readable_chinese(self):
        path = self.dir / "backup.json"
        tx_count, budget_count = io_utils.export_json(self.conn, path)
        self.assertEqual((tx_count, budget_count), (3, 3))

        text = path.read_text(encoding="utf-8")
        self.assertIn("工资", text)  # ensure_ascii=False，中文原样保存
        data = json.loads(text)
        self.assertEqual(data["version"], 1)
        self.assertIn("exported_at", data)
        self.assertEqual(len(data["transactions"]), 3)
        self.assertEqual(len(data["budgets"]), 3)
        first = data["transactions"][0]
        self.assertEqual(first["amount"], "5.00")
        self.assertEqual(first["type"], "expense")
        self.assertEqual(first["date"], "2026-11-02")

    def test_json_export_then_import_round_trip(self):
        path = self.dir / "backup.json"
        io_utils.export_json(self.conn, path)

        target = self.new_conn()
        try:
            # 目标库里先放一些旧数据，导入后应被完全覆盖
            repository.add_transaction(target, EXPENSE, 999, "购物", "2026-01-01", "旧数据")
            repository.set_budget(target, "2026-01", "购物", 500)

            result = io_utils.import_json(target, path)
            self.assertEqual(result.success_count, 3)
            self.assertEqual(result.budget_count, 3)
            self.assertEqual(result.errors, [])

            txs = {tx.id: tx for tx in repository.list_transactions(target)}
            self.assertEqual(set(txs.keys()), {1, 2, 3})  # 原 id 保留，旧数据已消失
            self.assertEqual(txs[1].amount_cents, 3550)
            self.assertEqual(txs[1].note, "午饭,加饮料")
            self.assertEqual(txs[2].type, INCOME)
            self.assertEqual(txs[3].date, "2026-11-02")

            budgets = {(b.month, b.category): b.amount_cents for b in repository.list_all_budgets(target)}
            self.assertEqual(
                budgets,
                {
                    ("2026-11", "餐饮"): 80000,
                    ("2026-12", TOTAL_BUDGET_CATEGORY): 300000,
                    ("2026-12", "餐饮"): 100000,
                },
            )
        finally:
            target.close()

    def _exported_payload(self):
        path = self.dir / "backup.json"
        io_utils.export_json(self.conn, path)
        return json.loads(path.read_text(encoding="utf-8"))

    def test_import_json_rejects_invalid_files_without_touching_data(self):
        good = self._exported_payload()
        before_txs = repository.list_transactions(self.conn)
        before_budgets = repository.list_all_budgets(self.conn)

        # 构造几种有问题的备份内容
        bad_version = dict(good, version=2)

        bad_tx = json.loads(json.dumps(good))
        bad_tx["transactions"][1]["amount"] = "-5"

        bad_budget = json.loads(json.dumps(good))
        bad_budget["budgets"][0]["amount"] = "abc"

        missing_list = dict(good, transactions="not-a-list")

        cases = {
            "not json": "{ this is not json",
            "wrong version": json.dumps(bad_version, ensure_ascii=False),
            "bad transaction amount": json.dumps(bad_tx, ensure_ascii=False),
            "bad budget amount": json.dumps(bad_budget, ensure_ascii=False),
            "transactions not a list": json.dumps(missing_list, ensure_ascii=False),
        }
        path = self.dir / "bad.json"
        for name, text in cases.items():
            with self.subTest(case=name):
                path.write_text(text, encoding="utf-8")
                with self.assertRaises(ValueError):
                    io_utils.import_json(self.conn, path)
                # 原有数据纹丝不动
                self.assertEqual(repository.list_transactions(self.conn), before_txs)
                self.assertEqual(repository.list_all_budgets(self.conn), before_budgets)

    def test_import_json_missing_file_raises(self):
        with self.assertRaises(ValueError):
            io_utils.import_json(self.conn, self.dir / "nope.json")


if __name__ == "__main__":
    unittest.main()
