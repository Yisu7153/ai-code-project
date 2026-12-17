"""ui 模块的单元测试：显示辅助函数、输入校验循环、各菜单交互流程。"""

import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from ledger import db, io_utils, repository, ui
from ledger.models import EXPENSE, INCOME, TOTAL_BUDGET_CATEGORY


class DisplayHelperTests(unittest.TestCase):
    def test_display_width(self):
        self.assertEqual(ui.display_width(""), 0)
        self.assertEqual(ui.display_width("abc"), 3)
        self.assertEqual(ui.display_width("餐饮"), 4)
        self.assertEqual(ui.display_width("a餐b"), 4)  # 1 + 2 + 1

    def test_pad_left_and_right(self):
        self.assertEqual(ui.pad("餐饮", 6), "餐饮  ")
        self.assertEqual(ui.pad("35.5", 8, "right"), "    35.5")
        self.assertEqual(ui.pad("长文本", 2), "长文本")  # 超出宽度时不截断

    def test_budget_name(self):
        self.assertEqual(ui.budget_name(TOTAL_BUDGET_CATEGORY), "总预算")
        self.assertEqual(ui.budget_name("餐饮"), "「餐饮」预算")

    def test_print_table(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            ui.print_table(["ID", "类型"], [["1", "支出"]], aligns=["right", "left"])
        lines = buf.getvalue().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertEqual(lines[0], "ID  类型")
        self.assertEqual(lines[1], "--  ----")
        self.assertEqual(lines[2], " 1  支出")


class UiTestCase(unittest.TestCase):
    """UI 测试基类：每个测试使用独立的内存数据库。"""

    def setUp(self):
        self.conn = db.connect(":memory:")
        db.init_db(self.conn)
        self.ui = ui.LedgerUI(self.conn)

    def tearDown(self):
        self.conn.close()

    def call(self, func, *inputs) -> str:
        """用给定的输入序列调用 func，返回它打印到标准输出的文本。"""
        buf = io.StringIO()
        with patch("builtins.input", side_effect=list(inputs)), redirect_stdout(buf):
            func()
        return buf.getvalue()

    def seed_expense(self, cents=3550, category="餐饮", day="2026-12-16", note="午饭"):
        return repository.add_transaction(self.conn, EXPENSE, cents, category, day, note)

    def seed_income(self, cents=800000, category="工资", day="2026-12-10", note=""):
        return repository.add_transaction(self.conn, INCOME, cents, category, day, note)


class PromptHelperTests(UiTestCase):
    def test_prompt_valid_uses_default_on_blank(self):
        with patch("builtins.input", side_effect=[""]):
            result = self.ui._prompt_valid("日期：", lambda s: s, default="默认值")
        self.assertEqual(result, "默认值")

    def test_prompt_valid_allow_blank(self):
        with patch("builtins.input", side_effect=[""]):
            result = self.ui._prompt_valid("备注：", lambda s: s, allow_blank=True)
        self.assertEqual(result, "")

    def test_prompt_valid_rejects_blank_without_default(self):
        buf = io.StringIO()
        with patch("builtins.input", side_effect=["", "ok"]), redirect_stdout(buf):
            result = self.ui._prompt_valid("输入：", lambda s: s)
        self.assertEqual(result, "ok")
        self.assertIn("输入不能为空", buf.getvalue())

    def test_prompt_valid_retries_after_parse_error(self):
        def parse_even(raw: str) -> int:
            value = int(raw)
            if value % 2 != 0:
                raise ValueError("必须是偶数")
            return value

        buf = io.StringIO()
        with patch("builtins.input", side_effect=["abc", "3", "4"]), redirect_stdout(buf):
            result = self.ui._prompt_valid("数字：", parse_even)
        self.assertEqual(result, 4)
        out = buf.getvalue()
        self.assertIn("必须是偶数", out)
        self.assertEqual(out.count("输入有误"), 2)

    def test_parse_type_filter(self):
        self.assertIsNone(ui.LedgerUI._parse_type_filter("1"))
        self.assertEqual(ui.LedgerUI._parse_type_filter("2"), EXPENSE)
        self.assertEqual(ui.LedgerUI._parse_type_filter("3"), INCOME)
        with self.assertRaises(ValueError):
            ui.LedgerUI._parse_type_filter("9")

    def test_choose_category_defaults_and_custom(self):
        # 回车默认「其他」
        with patch("builtins.input", side_effect=[""]), redirect_stdout(io.StringIO()):
            self.assertEqual(self.ui._choose_category(EXPENSE), "其他")
        # 序号选择
        with patch("builtins.input", side_effect=["2"]), redirect_stdout(io.StringIO()):
            self.assertEqual(self.ui._choose_category(EXPENSE), "交通")
        # 自定义分类 + 非法值重试
        buf = io.StringIO()
        with patch("builtins.input", side_effect=["*", "宠物"]), redirect_stdout(buf):
            self.assertEqual(self.ui._choose_category(EXPENSE), "宠物")
        self.assertIn("输入有误", buf.getvalue())
        # 编辑时回车保持当前分类
        with patch("builtins.input", side_effect=[""]), redirect_stdout(io.StringIO()):
            self.assertEqual(self.ui._choose_category(EXPENSE, current="餐饮"), "餐饮")

    def test_prompt_month_default(self):
        from ledger import validators

        with patch("builtins.input", side_effect=[""]):
            self.assertEqual(self.ui._prompt_month(), validators.current_month())


class AddRecordMenuTests(UiTestCase):
    def test_add_expense(self):
        out = self.call(self.ui.add_record_menu, "1", "35.5", "1", "2026-12-16", "午饭")
        self.assertIn("添加成功", out)
        self.assertIn("记录 ID：1", out)
        tx = repository.get_transaction(self.conn, 1)
        self.assertEqual(tx.type, EXPENSE)
        self.assertEqual(tx.amount_cents, 3550)
        self.assertEqual(tx.category, "餐饮")
        self.assertEqual(tx.date, "2026-12-16")
        self.assertEqual(tx.note, "午饭")

    def test_add_income_with_default_category_and_note(self):
        out = self.call(self.ui.add_record_menu, "2", "8000", "", "2026-12-10", "")
        self.assertIn("添加成功", out)
        tx = repository.get_transaction(self.conn, 1)
        self.assertEqual(tx.type, INCOME)
        self.assertEqual(tx.category, "其他")  # 分类回车默认「其他」
        self.assertEqual(tx.note, "")

    def test_add_retries_invalid_inputs(self):
        out = self.call(
            self.ui.add_record_menu,
            "x", "1",            # 类型：错一次再输对
            "abc", "0", "10",    # 金额：两次非法后输对
            "1",                 # 分类：餐饮
            "2026-02-30", "2026-12-16",  # 日期：不存在再输对
            "",                  # 备注留空
        )
        self.assertEqual(out.count("输入有误"), 4)
        self.assertIn("类型请选择", out)
        self.assertIn("金额格式不正确", out)
        self.assertIn("金额必须大于 0", out)
        self.assertIn("日期无效", out)
        self.assertIn("添加成功", out)
        self.assertEqual(repository.get_transaction(self.conn, 1).amount_cents, 1000)

    def test_add_expense_triggers_budget_alert(self):
        repository.set_budget(self.conn, "2026-12", "餐饮", 3000)
        out = self.call(self.ui.add_record_menu, "1", "40", "1", "2026-12-16", "")
        self.assertIn("预算提醒", out)
        self.assertIn("「餐饮」预算已超支", out)
        self.assertIn("超出 10.00 元", out)


class ListRecordsMenuTests(UiTestCase):
    # 查看记录的输入顺序：月份、开始日期、结束日期、类型、分类、翻页操作

    def test_filter_by_month_type_and_category(self):
        self.seed_expense(3550, "餐饮", "2026-12-16", "午饭")
        self.seed_income(800000, "工资", "2026-12-10")
        self.seed_expense(500, "交通", "2026-11-02", "地铁")

        out = self.call(self.ui.list_records_menu, "2026-12", "", "", "2", "餐饮", "0")
        self.assertIn("午饭", out)
        self.assertNotIn("工资", out)
        self.assertNotIn("地铁", out)
        self.assertIn("合计：收入 0.00 元，支出 35.50 元，结余 -35.50 元", out)

    def test_show_all_records_with_blank_filters(self):
        self.seed_expense(3550, "餐饮", "2026-12-16", "午饭")
        self.seed_income(800000, "工资", "2026-12-10")
        out = self.call(self.ui.list_records_menu, "", "", "", "", "", "0")
        self.assertIn("午饭", out)
        self.assertIn("工资", out)
        self.assertIn("合计：收入 8000.00 元，支出 35.50 元，结余 7964.50 元", out)

    def test_type_filter_income_only(self):
        self.seed_expense(3550, "餐饮", "2026-12-16", "午饭")
        self.seed_income(800000, "工资", "2026-12-10")
        out = self.call(self.ui.list_records_menu, "", "", "", "3", "", "0")
        self.assertIn("工资", out)
        self.assertNotIn("午饭", out)

    def test_empty_result(self):
        self.seed_expense()
        out = self.call(self.ui.list_records_menu, "2026-10", "", "", "", "", )
        self.assertIn("没有符合条件的记录", out)

    def test_invalid_type_filter_reprompts(self):
        self.seed_expense()
        out = self.call(self.ui.list_records_menu, "2026-12", "", "", "9", "1", "", "0")
        self.assertIn("输入有误", out)
        self.assertIn("午饭", out)

    def test_date_range_filter_is_inclusive(self):
        self.seed_expense(100, "餐饮", "2026-12-01", "一号")
        self.seed_expense(200, "餐饮", "2026-12-10", "十号")
        self.seed_expense(300, "餐饮", "2026-12-15", "十五号")
        self.seed_expense(400, "餐饮", "2026-12-20", "二十号")
        out = self.call(
            self.ui.list_records_menu, "", "2026-12-10", "2026-12-15", "", "", "0"
        )
        self.assertIn("十号", out)
        self.assertIn("十五号", out)
        self.assertNotIn("一号", out)
        self.assertNotIn("二十号", out)
        self.assertIn("共 2 条", out)
        self.assertIn("支出 5.00 元", out)

    def test_open_ended_date_filters(self):
        self.seed_expense(100, "餐饮", "2026-12-01", "一号")
        self.seed_expense(200, "餐饮", "2026-12-10", "十号")
        self.seed_expense(300, "餐饮", "2026-12-20", "二十号")
        # 只填开始日期
        out = self.call(self.ui.list_records_menu, "", "2026-12-10", "", "", "", "0")
        self.assertIn("十号", out)
        self.assertIn("二十号", out)
        self.assertNotIn("一号", out)
        # 只填结束日期
        out = self.call(self.ui.list_records_menu, "", "", "2026-12-10", "", "", "0")
        self.assertIn("一号", out)
        self.assertIn("十号", out)
        self.assertNotIn("二十号", out)

    def test_month_and_date_range_combine(self):
        self.seed_expense(100, "餐饮", "2026-11-20", "十一月")
        self.seed_expense(200, "餐饮", "2026-12-05", "初")
        self.seed_expense(300, "餐饮", "2026-12-20", "末")
        out = self.call(
            self.ui.list_records_menu,
            "2026-12", "2026-12-01", "2026-12-10", "", "", "0",
        )
        self.assertIn("初", out)
        self.assertNotIn("末", out)
        self.assertNotIn("十一月", out)
        self.assertIn("共 1 条", out)

    def test_end_date_before_start_date_reprompts(self):
        self.seed_expense(100, "餐饮", "2026-12-05", "初")
        self.seed_expense(200, "餐饮", "2026-12-20", "末")
        out = self.call(
            self.ui.list_records_menu,
            "", "2026-12-20", "2026-12-10", "2026-12-25", "", "", "0",
        )
        self.assertIn("结束日期不能早于开始日期", out)
        self.assertIn("末", out)
        self.assertNotIn("初", out)

    def _seed_many(self, count: int):
        # 日期从 2026-12-01 递增，金额 1.00 元，备注「记录01」…「记录25」
        for i in range(1, count + 1):
            self.seed_expense(100, "餐饮", f"2026-12-{i:02d}", f"记录{i:02d}")

    def test_pagination_first_page_and_totals_across_all_pages(self):
        self._seed_many(25)
        out = self.call(self.ui.list_records_menu, "", "", "", "", "", "0")
        self.assertIn("第 1/3 页，共 25 条（每页 10 条）", out)
        # 第一页显示最新的 10 条：记录25 ~ 记录16
        self.assertIn("记录25", out)
        self.assertIn("记录16", out)
        self.assertNotIn("记录15", out)
        self.assertNotIn("记录01", out)
        # 合计覆盖全部 25 条，而不是只算当前页 10 条
        self.assertIn("合计：收入 0.00 元，支出 25.00 元，结余 -25.00 元", out)

    def test_pagination_jump_to_last_page(self):
        self._seed_many(25)
        out = self.call(self.ui.list_records_menu, "", "", "", "", "", "3", "0")
        self.assertIn("第 3/3 页，共 25 条（每页 10 条）", out)
        page3 = out.split("第 3/3 页", 1)[1]
        self.assertIn("记录05", page3)
        self.assertIn("记录01", page3)
        self.assertNotIn("记录25", page3)
        self.assertNotIn("记录06", page3)

    def test_pagination_navigation_and_boundaries(self):
        self._seed_many(25)
        out = self.call(
            self.ui.list_records_menu,
            "", "", "", "", "",
            "p",    # 第一页再上一页 -> 提示
            "n",    # -> 第 2 页
            "n",    # -> 第 3 页
            "n",    # 最后一页下一页 -> 提示
            "p",    # -> 第 2 页
            "99",   # 页码越界 -> 提示
            "abc",  # 非法输入 -> 提示
            "1",    # 跳回第 1 页
            "0",    # 返回
        )
        self.assertIn("已经是第一页", out)
        self.assertIn("第 2/3 页", out)
        self.assertIn("第 3/3 页", out)
        self.assertIn("已经是最后一页", out)
        self.assertIn("页码应在 1 到 3 之间", out)
        self.assertIn("请输入 n、p、页码或 0", out)
        self.assertIn("记录15", out)  # 第 2 页首条
        self.assertIn("记录01", out)  # 第 3 页
        self.assertIn("记录25", out)  # 第 1 页

    def test_single_page_when_records_fit(self):
        self._seed_many(10)
        out = self.call(self.ui.list_records_menu, "", "", "", "", "", "0")
        self.assertIn("第 1/1 页，共 10 条（每页 10 条）", out)
        self.assertIn("记录10", out)
        self.assertIn("记录01", out)


class EditRecordMenuTests(UiTestCase):
    def test_blank_keeps_existing_values(self):
        tx_id = self.seed_expense(3550, "餐饮", "2026-12-16", "午饭")
        out = self.call(self.ui.edit_record_menu, str(tx_id), "", "40", "", "", "")
        self.assertIn("修改成功", out)
        tx = repository.get_transaction(self.conn, tx_id)
        self.assertEqual(tx.type, EXPENSE)          # 回车保持
        self.assertEqual(tx.amount_cents, 4000)      # 改成 40.00
        self.assertEqual(tx.category, "餐饮")        # 回车保持
        self.assertEqual(tx.date, "2026-12-16")      # 回车保持
        self.assertEqual(tx.note, "午饭")             # 回车保持

    def test_change_all_fields(self):
        tx_id = self.seed_expense(3550, "餐饮", "2026-12-16", "午饭")
        out = self.call(
            self.ui.edit_record_menu, str(tx_id), "2", "8000", "1", "2026-12-10", "补发"
        )
        self.assertIn("修改成功", out)
        tx = repository.get_transaction(self.conn, tx_id)
        self.assertEqual(tx.type, INCOME)
        self.assertEqual(tx.amount_cents, 800000)
        self.assertEqual(tx.category, "工资")
        self.assertEqual(tx.date, "2026-12-10")
        self.assertEqual(tx.note, "补发")

    def test_detail_shows_all_original_fields(self):
        tx_id = self.seed_expense(3550, "餐饮", "2026-12-16", "午饭")
        out = self.call(self.ui.edit_record_menu, str(tx_id), "", "", "", "", "")
        self.assertIn(f"记录 #{tx_id} 详情", out)
        self.assertIn("类型：支出", out)
        self.assertIn("金额：35.50 元", out)
        self.assertIn("分类：餐饮", out)
        self.assertIn("日期：2026-12-16", out)
        self.assertIn("备注：午饭", out)
        self.assertIn("直接回车表示保持不变", out)

    def test_detail_shows_placeholder_for_empty_note(self):
        tx_id = self.seed_expense(100, "交通", "2026-12-16", "")
        out = self.call(self.ui.edit_record_menu, str(tx_id), "", "", "", "", "")
        self.assertIn("备注：（无）", out)

    def test_invalid_fields_reprompt_then_update(self):
        tx_id = self.seed_expense(3550, "餐饮", "2026-12-16", "午饭")
        out = self.call(
            self.ui.edit_record_menu,
            str(tx_id),
            "x", "1",                 # 类型非法 -> 重输为支出
            "abc", "20",              # 金额非法 -> 重输为 20 元
            "",                       # 分类回车保持
            "2026-02-30", "2026-12-17",  # 日期不存在 -> 重输
            "",                       # 备注回车保持
        )
        self.assertEqual(out.count("输入有误"), 3)
        self.assertIn("修改成功", out)
        tx = repository.get_transaction(self.conn, tx_id)
        self.assertEqual(tx.type, EXPENSE)
        self.assertEqual(tx.amount_cents, 2000)
        self.assertEqual(tx.category, "餐饮")
        self.assertEqual(tx.date, "2026-12-17")
        self.assertEqual(tx.note, "午饭")

    def test_cancel_with_zero(self):
        tx_id = self.seed_expense()
        out = self.call(self.ui.edit_record_menu, "0")
        self.assertIn("已取消。", out)
        self.assertNotIn("详情", out)
        self.assertIsNotNone(repository.get_transaction(self.conn, tx_id))

    def test_missing_id_returns_to_menu(self):
        tx_id = self.seed_expense()
        # 只提供 "99" 一个输入：若继续循环等待输入会抛 StopIteration，说明没有返回菜单
        out = self.call(self.ui.edit_record_menu, "99")
        self.assertIn("未找到 ID 为 99 的记录。", out)
        self.assertNotIn("详情", out)
        tx = repository.get_transaction(self.conn, tx_id)
        self.assertEqual(tx.amount_cents, 3550)

    def test_non_numeric_id_returns_to_menu(self):
        tx_id = self.seed_expense()
        out = self.call(self.ui.edit_record_menu, "abc")
        self.assertIn("输入有误", out)
        self.assertIn("数字 ID", out)
        self.assertNotIn("详情", out)
        self.assertIsNotNone(repository.get_transaction(self.conn, tx_id))


class DeleteRecordMenuTests(UiTestCase):
    def test_detail_is_printed_before_confirmation(self):
        tx_id = self.seed_expense(3550, "餐饮", "2026-12-16", "午饭")
        out = self.call(self.ui.delete_record_menu, str(tx_id), "n")
        for expected in [
            f"记录 #{tx_id} 详情",
            "类型：支出",
            "金额：35.50 元",
            "分类：餐饮",
            "日期：2026-12-16",
            "备注：午饭",
        ]:
            self.assertIn(expected, out)
        self.assertLess(out.index("详情"), out.index("已取消删除"))
        self.assertIsNotNone(repository.get_transaction(self.conn, tx_id))

    def test_cancel_delete_with_n(self):
        tx_id = self.seed_expense()
        out = self.call(self.ui.delete_record_menu, str(tx_id), "n")
        self.assertIn("已取消删除", out)
        self.assertIsNotNone(repository.get_transaction(self.conn, tx_id))

    def test_other_confirmation_inputs_cancel_delete(self):
        tx_id = self.seed_expense()
        for answer in ["N", "yes", "", "x", "1"]:
            with self.subTest(answer=answer):
                out = self.call(self.ui.delete_record_menu, str(tx_id), answer)
                self.assertIn("已取消删除", out)
                self.assertNotIn("已删除记录", out)
                self.assertIsNotNone(repository.get_transaction(self.conn, tx_id))

    def test_confirm_delete_with_y_or_uppercase_Y(self):
        for answer in ["y", "Y", " y "]:
            with self.subTest(answer=answer):
                tx_id = self.seed_expense(100, "餐饮", "2026-12-17", f"待删{answer}"[:4])
                out = self.call(self.ui.delete_record_menu, str(tx_id), answer)
                self.assertIn(f"已删除记录 #{tx_id}", out)
                self.assertIsNone(repository.get_transaction(self.conn, tx_id))

    def test_missing_id_returns_to_menu_without_confirm(self):
        tx_id = self.seed_expense()
        out = self.call(self.ui.delete_record_menu, "99")
        self.assertIn("未找到 ID 为 99 的记录。", out)
        self.assertNotIn("详情", out)
        self.assertNotIn("已取消删除", out)
        self.assertIsNotNone(repository.get_transaction(self.conn, tx_id))

    def test_non_numeric_id_returns_to_menu(self):
        tx_id = self.seed_expense()
        out = self.call(self.ui.delete_record_menu, "abc")
        self.assertIn("输入有误", out)
        self.assertIn("数字 ID", out)
        self.assertNotIn("详情", out)
        self.assertIsNotNone(repository.get_transaction(self.conn, tx_id))

    def test_zero_returns_without_delete(self):
        tx_id = self.seed_expense()
        out = self.call(self.ui.delete_record_menu, "0")
        self.assertIn("已取消。", out)
        self.assertNotIn("详情", out)
        self.assertIsNotNone(repository.get_transaction(self.conn, tx_id))


class ReportMenuTests(UiTestCase):
    def test_monthly_report_output(self):
        self.seed_income(800000, "工资", "2026-12-10")
        self.seed_expense(3550, "餐饮", "2026-12-16")
        out = self.call(self.ui.report_menu, "2026-12")
        self.assertIn("2026-12 月度报表", out)
        self.assertIn("记录笔数：2", out)
        self.assertIn("收入合计：8000.00 元", out)
        self.assertIn("支出合计：35.50 元", out)
        self.assertIn("本月结余：7964.50 元", out)
        self.assertIn("占比图", out)
        self.assertIn("#" * 20, out)  # 单一分类占 100%

    def test_empty_month(self):
        out = self.call(self.ui.report_menu, "2026-10")
        self.assertIn("2026-10 暂无记录", out)


class BudgetMenuTests(UiTestCase):
    def test_set_view_and_delete_budgets(self):
        self.seed_expense(4000, "餐饮", "2026-12-16")
        out = self.call(
            self.ui.budget_menu,
            "1", "2026-12", "50",     # 设置总预算 50.00
            "2", "2026-12", "1", "30",  # 设置餐饮预算 30.00（此时已超支）
            "3", "2026-12",           # 查看执行
            "4", "2026-12", "*",      # 删除总预算
            "4", "2026-12", "交通", "0",  # 不存在的项目后输入 0 返回
            "0",                      # 返回主菜单
        )
        self.assertIn("已设置 2026-12 总预算：50.00 元", out)
        self.assertIn("已设置 2026-12「餐饮」预算：30.00 元", out)
        self.assertIn("总预算", out)
        self.assertIn("已超支", out)
        self.assertIn("预算提醒", out)
        self.assertIn("超出 10.00 元", out)
        self.assertIn("已删除 2026-12 总预算", out)
        self.assertIn("该月没有这个预算项目", out)

        budgets = repository.list_budgets(self.conn, "2026-12")
        self.assertEqual([(b.category, b.amount_cents) for b in budgets], [("餐饮", 3000)])

    def test_view_without_budgets(self):
        out = self.call(self.ui.budget_menu, "3", "2026-12", "0")
        self.assertIn("尚未设置预算", out)

    def test_delete_without_budgets(self):
        out = self.call(self.ui.budget_menu, "4", "2026-12", "0")
        self.assertIn("没有设置任何预算", out)

    def test_invalid_menu_choice(self):
        out = self.call(self.ui.budget_menu, "9", "0")
        self.assertIn("无效的选择", out)


class ImportExportMenuTests(UiTestCase):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.seed_expense(3550, "餐饮", "2026-12-16", "午饭")
        self.seed_income(800000, "工资", "2026-12-10")

    def tearDown(self):
        super().tearDown()
        self.tmp.cleanup()

    def test_export_json_via_menu(self):
        path = self.dir / "backup.json"
        out = self.call(self.ui.import_export_menu, "2", str(path), "0")
        self.assertIn("导出成功！记录 2 条、预算 0 条", out)
        self.assertTrue(path.exists())

    def test_export_csv_via_menu(self):
        path = self.dir / "records.csv"
        out = self.call(self.ui.import_export_menu, "1", "2026-12", str(path), "0")
        self.assertIn("导出成功！共 2 条记录", out)
        self.assertTrue(path.exists())

    def test_import_csv_via_menu_reports_bad_rows(self):
        path = self.dir / "import.csv"
        path.write_text(
            "类型,金额,分类,日期,备注\n"
            "支出,12.50,交通,2026-12-17,地铁\n"
            "支出,abc,交通,2026-12-17,坏金额\n",
            encoding="utf-8-sig",
        )
        out = self.call(self.ui.import_export_menu, "3", str(path), "0")
        self.assertIn("CSV 导入完成：成功 1 条，失败 1 条", out)
        self.assertIn("第 3 行", out)
        self.assertEqual(len(repository.list_transactions(self.conn)), 3)

    def test_import_csv_cancel(self):
        out = self.call(self.ui.import_export_menu, "3", "", "0")
        self.assertIn("已取消", out)

    def test_import_csv_invalid_file_reports_error(self):
        out = self.call(self.ui.import_export_menu, "3", str(self.dir / "nope.csv"), "0")
        self.assertIn("导入失败", out)

    def test_import_json_cancel_confirm(self):
        src = db.connect(":memory:")
        db.init_db(src)
        repository.add_transaction(src, EXPENSE, 999, "购物", "2026-01-01", "新数据")
        backup = self.dir / "backup.json"
        io_utils.export_json(src, backup)
        src.close()

        out = self.call(self.ui.import_export_menu, "4", str(backup), "n", "0")
        self.assertIn("已取消导入", out)
        self.assertEqual(len(repository.list_transactions(self.conn)), 2)  # 原数据未变

        out = self.call(self.ui.import_export_menu, "4", str(backup), "y", "0")
        self.assertIn("恢复成功！共恢复记录 1 条、预算 0 条", out)
        txs = repository.list_transactions(self.conn)
        self.assertEqual(len(txs), 1)
        self.assertEqual(txs[0].category, "购物")

    def test_import_json_failure_keeps_data(self):
        bad = self.dir / "bad.json"
        bad.write_text("{ not valid json", encoding="utf-8")
        out = self.call(self.ui.import_export_menu, "4", str(bad), "y", "0")
        self.assertIn("导入失败，原有数据未改变", out)
        self.assertEqual(len(repository.list_transactions(self.conn)), 2)

    def test_export_csv_failure_is_handled(self):
        # 把文件路径指向一个已存在的目录，写入会失败并给出提示而不是崩溃
        target_dir = self.dir / "a_directory"
        target_dir.mkdir()
        out = self.call(self.ui.import_export_menu, "1", "", str(target_dir), "0")
        self.assertIn("导出失败", out)


class MainMenuTests(UiTestCase):
    def test_run_invalid_choice_then_exit(self):
        out = self.call(self.ui.run, "9", "0")
        self.assertIn("无效的选择", out)
        self.assertIn("感谢使用，再见", out)

    def test_run_dispatches_to_add_menu(self):
        out = self.call(self.ui.run, "1", "1", "10", "1", "2026-12-16", "测试", "0")
        self.assertIn("添加成功", out)
        self.assertEqual(len(repository.list_transactions(self.conn)), 1)


if __name__ == "__main__":
    unittest.main()
