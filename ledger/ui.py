"""控制台菜单界面。

界面层只负责输入输出：向用户要数据、调用 repository / reports / io_utils、
把结果打印出来。这里不写 SQL，也不做复杂统计计算。
"""

from __future__ import annotations

import sqlite3
import unicodedata
from datetime import datetime
from pathlib import Path

from . import io_utils, reports, repository, validators
from .db import PROJECT_ROOT
from .models import EXPENSE, INCOME, TOTAL_BUDGET_CATEGORY, CategoryStat, Transaction

PAGE_SIZE = 10  # 查看记录时每页显示的条数


# ---------------------------------------------------------------------------
# 显示辅助函数
# ---------------------------------------------------------------------------


def display_width(text: str) -> int:
    """计算字符串在控制台中的显示宽度（中文等全角字符占 2 列）。"""
    width = 0
    for ch in text:
        width += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return width


def pad(text: str, width: int, align: str = "left") -> str:
    """按显示宽度把文本补齐到 width 列；align 为 'right' 时右对齐。"""
    text = str(text)
    fill = max(0, width - display_width(text))
    if align == "right":
        return " " * fill + text
    return text + " " * fill


def print_table(headers: list[str], rows: list[list[str]], aligns: list[str] | None = None) -> None:
    """打印带分隔线的文本表格（按显示宽度对齐）。"""
    if aligns is None:
        aligns = ["left"] * len(headers)
    widths = [display_width(str(h)) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], display_width(str(cell)))

    def fmt(cells: list[str]) -> str:
        return "  ".join(pad(str(c), widths[i], aligns[i]) for i, c in enumerate(cells))

    print(fmt(headers))
    print("  ".join("-" * w for w in widths))
    for row in rows:
        print(fmt(row))


def budget_name(category: str) -> str:
    """预算项目的显示名称：'*' 显示为「总预算」。"""
    return "总预算" if category == TOTAL_BUDGET_CATEGORY else f"「{category}」预算"


# ---------------------------------------------------------------------------
# 界面主体
# ---------------------------------------------------------------------------


class LedgerUI:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    # ---- 通用输入工具 ----

    def _prompt_valid(self, prompt: str, parse, default=None, allow_blank: bool = False):
        """反复提示输入，直到 parse(输入) 通过校验；校验失败会打印原因并重试。

        - default 不为 None 时，直接回车返回 default（默认值视为已校验通过）；
        - allow_blank 为 True 时，直接回车返回空字符串。
        """
        while True:
            raw = input(prompt).strip()
            if raw == "":
                if default is not None:
                    return default
                if allow_blank:
                    return ""
                print("  输入不能为空，请重新输入。")
                continue
            try:
                return parse(raw)
            except ValueError as exc:
                print(f"  输入有误：{exc}，请重新输入。")

    def _prompt_month(self, prompt: str = "月份（YYYY-MM，直接回车默认当月）：") -> str:
        """询问月份，回车默认当前月份。"""
        return self._prompt_valid(
            prompt, validators.validate_month, default=validators.current_month()
        )

    def _ask_transaction(self, prompt: str) -> Transaction | None:
        """询问一次记录 ID 并查询；失败时给出提示并返回 None（回到菜单）。

        - 输入 0：取消，返回 None；
        - 空输入或非数字：提示输入有误，返回 None；
        - 数据库中不存在：提示未找到，返回 None。
        """
        raw = input(prompt).strip()
        if raw == "0":
            print("已取消。")
            return None
        if not raw.isdigit():
            print("  输入有误：请输入数字 ID（输入 0 返回）。")
            return None
        tx = repository.get_transaction(self.conn, int(raw))
        if tx is None:
            print(f"  未找到 ID 为 {int(raw)} 的记录。")
            return None
        return tx

    def _choose_category(self, tx_type: str, current: str | None = None) -> str:
        """选择分类：可输入序号或自定义名称；current 不为 None 时回车保持 current。"""
        categories = validators.categories_for(tx_type)
        print("可选分类：")
        for i, name in enumerate(categories, start=1):
            print(f"  {i}. {name}")
        if current is not None:
            prompt = f"请选择分类序号或输入分类名称（直接回车保持「{current}」）："
        else:
            prompt = "请选择分类序号或输入分类名称（直接回车默认「其他」）："
        while True:
            raw = input(prompt).strip()
            if raw == "":
                return current if current is not None else "其他"
            if raw.isdigit() and 1 <= int(raw) <= len(categories):
                return categories[int(raw) - 1]
            try:
                return validators.validate_category(raw, tx_type)
            except ValueError as exc:
                print(f"  输入有误：{exc}，请重新输入。")

    # ---- 展示辅助 ----

    @staticmethod
    def _print_transaction_detail(tx: Transaction) -> None:
        """逐项打印一条记录的详情，用于修改/删除前核对。"""
        print(f"记录 #{tx.id} 详情：")
        print(f"  类型：{validators.TYPE_LABELS[tx.type]}")
        print(f"  金额：{validators.format_amount(tx.amount_cents)} 元")
        print(f"  分类：{tx.category}")
        print(f"  日期：{tx.date}")
        print(f"  备注：{tx.note or '（无）'}")

    @staticmethod
    def _print_alerts(alerts: list) -> None:
        """打印预算超支提醒。"""
        for status in alerts:
            print(
                f"  [预算提醒] {status.month} {budget_name(status.category)}已超支："
                f"预算 {validators.format_amount(status.budget_cents)} 元，"
                f"已用 {validators.format_amount(status.spent_cents)} 元，"
                f"超出 {validators.format_amount(-status.remaining_cents)} 元"
            )

    # ---- 主循环 ----

    def run(self) -> None:
        handlers = {
            "1": self.add_record_menu,
            "2": self.list_records_menu,
            "3": self.edit_record_menu,
            "4": self.delete_record_menu,
            "5": self.report_menu,
            "6": self.budget_menu,
            "7": self.import_export_menu,
        }
        while True:
            self._print_main_menu()
            choice = input("请选择操作（0-7）：").strip()
            if choice == "0":
                print("感谢使用，再见！")
                return
            handler = handlers.get(choice)
            if handler is None:
                print("无效的选择，请输入 0 到 7 之间的数字。")
                continue
            handler()

    @staticmethod
    def _print_main_menu() -> None:
        print()
        print("=" * 40)
        print("              个人记账本")
        print("=" * 40)
        print("  1. 添加记录")
        print("  2. 查看记录")
        print("  3. 修改记录")
        print("  4. 删除记录")
        print("  5. 月度统计报表")
        print("  6. 预算管理")
        print("  7. 导入导出")
        print("  0. 退出")
        print("-" * 40)

    # ---- 1. 添加记录 ----

    def add_record_menu(self) -> None:
        print("\n--- 添加记录 ---")
        tx_type = self._prompt_valid("类型（1.支出  2.收入）：", validators.validate_type)
        amount_cents = self._prompt_valid("金额（元）：", validators.parse_amount)
        category = self._choose_category(tx_type)
        today = validators.today_str()
        date = self._prompt_valid(
            f"日期（YYYY-MM-DD，直接回车默认 {today}）：", validators.validate_date, default=today
        )
        note = self._prompt_valid("备注（可留空，直接回车跳过）：", validators.validate_note, allow_blank=True)

        tx_id = repository.add_transaction(self.conn, tx_type, amount_cents, category, date, note)
        print(
            f"添加成功！记录 ID：{tx_id}"
            f"（{validators.TYPE_LABELS[tx_type]} {validators.format_amount(amount_cents)} 元，"
            f"{category}，{date}）"
        )

        # 支出立即检查相关预算是否超支
        if tx_type == EXPENSE:
            alerts = reports.over_budget_alerts(self.conn, date[:7], category)
            self._print_alerts(alerts)

    # ---- 2. 查看记录 ----

    @staticmethod
    def _parse_type_filter(raw: str) -> str | None:
        if raw == "1":
            return None
        if raw == "2":
            return EXPENSE
        if raw == "3":
            return INCOME
        raise ValueError("请输入 1、2 或 3")

    def list_records_menu(self) -> None:
        print("\n--- 查看记录 ---")
        month = self._prompt_valid(
            "月份（YYYY-MM，直接回车查看全部）：", validators.validate_month, allow_blank=True
        )
        month_filter = month or None
        start_raw = self._prompt_valid(
            "开始日期（YYYY-MM-DD，直接回车不限）：", validators.validate_date, allow_blank=True
        )
        start_date = start_raw or None
        while True:
            end_raw = self._prompt_valid(
                "结束日期（YYYY-MM-DD，直接回车不限）：", validators.validate_date, allow_blank=True
            )
            end_date = end_raw or None
            if start_date is not None and end_date is not None and end_date < start_date:
                print("  输入有误：结束日期不能早于开始日期，请重新输入。")
                continue
            break
        type_raw = self._prompt_valid(
            "类型筛选（1.全部  2.支出  3.收入，直接回车默认 1）：",
            self._parse_type_filter,
            allow_blank=True,
        )
        type_filter = type_raw or None  # 空字符串或 '1' 都表示不筛选
        category_raw = self._prompt_valid(
            "分类筛选（直接回车不筛选）：", validators.validate_category, allow_blank=True
        )
        category_filter = category_raw if category_raw else None

        filter_kwargs = {
            "month": month_filter,
            "tx_type": type_filter,
            "category": category_filter,
            "start_date": start_date,
            "end_date": end_date,
        }
        total = repository.count_transactions(self.conn, **filter_kwargs)
        if total == 0:
            print("没有符合条件的记录。")
            return

        total_pages = (total + PAGE_SIZE - 1) // PAGE_SIZE
        income, expense = repository.transaction_totals(self.conn, **filter_kwargs)
        page = 1
        while True:
            transactions = repository.list_transactions(
                self.conn, **filter_kwargs, limit=PAGE_SIZE, offset=(page - 1) * PAGE_SIZE
            )
            rows = [
                [
                    str(tx.id),
                    validators.TYPE_LABELS[tx.type],
                    validators.format_amount(tx.amount_cents),
                    tx.category,
                    tx.date,
                    tx.note or "-",
                ]
                for tx in transactions
            ]
            print()
            print(f"第 {page}/{total_pages} 页，共 {total} 条（每页 {PAGE_SIZE} 条）")
            print_table(
                ["ID", "类型", "金额(元)", "分类", "日期", "备注"],
                rows,
                aligns=["right", "left", "right", "left", "left", "left"],
            )
            print(
                f"\n合计：收入 {validators.format_amount(income)} 元，"
                f"支出 {validators.format_amount(expense)} 元，"
                f"结余 {validators.format_amount(income - expense)} 元"
            )

            action = input("翻页（n=下一页，p=上一页，输入页码跳转，0=返回）：").strip().lower()
            if action == "0":
                return
            if action == "n":
                if page < total_pages:
                    page += 1
                else:
                    print("  已经是最后一页。")
            elif action == "p":
                if page > 1:
                    page -= 1
                else:
                    print("  已经是第一页。")
            elif action.isdigit():
                target = int(action)
                if 1 <= target <= total_pages:
                    page = target
                else:
                    print(f"  输入有误：页码应在 1 到 {total_pages} 之间。")
            else:
                print("  输入有误：请输入 n、p、页码或 0。")

    # ---- 3. 修改记录 ----

    def edit_record_menu(self) -> None:
        print("\n--- 修改记录 ---")
        tx = self._ask_transaction("请输入要修改的记录 ID（输入 0 返回）：")
        if tx is None:
            return
        self._print_transaction_detail(tx)
        print("以下各项直接回车表示保持不变：")

        tx_type = self._prompt_valid(
            f"类型（1.支出  2.收入，直接回车保持{validators.TYPE_LABELS[tx.type]}）：",
            validators.validate_type,
            default=tx.type,
        )
        amount_cents = self._prompt_valid(
            f"金额（元，直接回车保持 {validators.format_amount(tx.amount_cents)}）：",
            validators.parse_amount,
            default=tx.amount_cents,
        )
        category = self._choose_category(tx_type, current=tx.category)
        date = self._prompt_valid(
            f"日期（YYYY-MM-DD，直接回车保持 {tx.date}）：",
            validators.validate_date,
            default=tx.date,
        )
        note = self._prompt_valid(
            f"备注（直接回车保持「{tx.note or '空'}」）：",
            validators.validate_note,
            default=tx.note,
        )

        updated = repository.update_transaction(
            self.conn, tx.id, tx_type, amount_cents, category, date, note
        )
        if not updated:
            print(f"修改失败：未找到记录 #{tx.id}。")
            return
        print(f"修改成功！记录 #{tx.id} 已更新。")
        # 如果改后仍为支出，顺便检查预算
        if tx_type == EXPENSE:
            alerts = reports.over_budget_alerts(self.conn, date[:7], category)
            self._print_alerts(alerts)

    # ---- 4. 删除记录 ----

    def delete_record_menu(self) -> None:
        print("\n--- 删除记录 ---")
        tx = self._ask_transaction("请输入要删除的记录 ID（输入 0 返回）：")
        if tx is None:
            return
        self._print_transaction_detail(tx)
        confirm = input("确认删除这条记录？(y/n，其他输入取消)：").strip().lower()
        if confirm != "y":
            print("已取消删除。")
            return
        if repository.delete_transaction(self.conn, tx.id):
            print(f"已删除记录 #{tx.id}。")
        else:
            print(f"删除失败：未找到记录 #{tx.id}。")

    # ---- 5. 月度统计报表 ----

    def report_menu(self) -> None:
        print("\n--- 月度统计报表 ---")
        month = self._prompt_month()
        report = reports.monthly_report(self.conn, month)
        if report.tx_count == 0:
            print(f"{month} 暂无记录。")
            return

        print()
        print(f"========== {month} 月度报表 ==========")
        print(f"记录笔数：{report.tx_count}")
        print(f"收入合计：{validators.format_amount(report.income_cents)} 元")
        print(f"支出合计：{validators.format_amount(report.expense_cents)} 元")
        print(f"本月结余：{validators.format_amount(report.balance_cents)} 元")
        self._print_category_section("支出分类", report.expense_by_category)
        self._print_category_section("收入分类", report.income_by_category)

    def _print_category_section(self, title: str, stats: list[CategoryStat]) -> None:
        """打印一组分类统计：表格 + 文本条形图。"""
        print(f"\n--- {title} ---")
        if not stats:
            print("  （无）")
            return
        rows = [
            [s.category, validators.format_amount(s.total_cents), str(s.count), f"{s.percent:.1f}%"]
            for s in stats
        ]
        print_table(
            ["分类", "金额(元)", "笔数", "占比"],
            rows,
            aligns=["left", "right", "right", "right"],
        )
        print("\n占比图（100% = 20 格）：")
        for s in stats:
            bar = "#" * round(s.percent / 5)
            print(f"  {pad(s.category, 10)} {bar} {s.percent:.1f}%")

    # ---- 6. 预算管理 ----

    def budget_menu(self) -> None:
        while True:
            print()
            print("--- 预算管理 ---")
            print("  1. 设置总预算")
            print("  2. 设置分类预算")
            print("  3. 查看预算执行")
            print("  4. 删除预算")
            print("  0. 返回主菜单")
            choice = input("请选择操作（0-4）：").strip()
            if choice == "0":
                return
            if choice == "1":
                self._set_total_budget()
            elif choice == "2":
                self._set_category_budget()
            elif choice == "3":
                self._show_budget_status()
            elif choice == "4":
                self._delete_budget()
            else:
                print("无效的选择，请输入 0 到 4 之间的数字。")

    def _set_total_budget(self) -> None:
        print("\n--- 设置总预算 ---")
        month = self._prompt_month()
        existing = repository.get_budget(self.conn, month, TOTAL_BUDGET_CATEGORY)
        hint = f"（当前 {validators.format_amount(existing.amount_cents)} 元）" if existing else ""
        amount_cents = self._prompt_valid(f"总预算金额（元）{hint}：", validators.parse_amount)
        repository.set_budget(self.conn, month, TOTAL_BUDGET_CATEGORY, amount_cents)
        print(f"已设置 {month} 总预算：{validators.format_amount(amount_cents)} 元。")

    def _set_category_budget(self) -> None:
        print("\n--- 设置分类预算 ---")
        month = self._prompt_month()
        category = self._choose_category(EXPENSE)
        existing = repository.get_budget(self.conn, month, category)
        hint = f"（当前 {validators.format_amount(existing.amount_cents)} 元）" if existing else ""
        amount_cents = self._prompt_valid(
            f"「{category}」预算金额（元）{hint}：", validators.parse_amount
        )
        repository.set_budget(self.conn, month, category, amount_cents)
        print(f"已设置 {month}「{category}」预算：{validators.format_amount(amount_cents)} 元。")

    def _show_budget_status(self) -> None:
        print("\n--- 查看预算执行 ---")
        month = self._prompt_month()
        statuses = reports.budget_statuses(self.conn, month)
        if not statuses:
            print(f"{month} 尚未设置预算。")
            return
        rows = [
            [
                budget_name(s.category),
                validators.format_amount(s.budget_cents),
                validators.format_amount(s.spent_cents),
                validators.format_amount(s.remaining_cents),
                f"{s.percent:.1f}%",
                "已超支" if s.over_budget else "正常",
            ]
            for s in statuses
        ]
        print()
        print_table(
            ["预算项目", "预算(元)", "已用(元)", "剩余(元)", "使用率", "状态"],
            rows,
            aligns=["left", "right", "right", "right", "right", "left"],
        )
        self._print_alerts([s for s in statuses if s.over_budget])

    def _delete_budget(self) -> None:
        print("\n--- 删除预算 ---")
        month = self._prompt_month()
        budgets = repository.list_budgets(self.conn, month)
        if not budgets:
            print(f"{month} 没有设置任何预算。")
            return
        print("当前预算：")
        for budget in budgets:
            print(
                f"  - {budget_name(budget.category)}："
                f"{validators.format_amount(budget.amount_cents)} 元"
            )
        while True:
            raw = input("请输入要删除的预算类别（输入 * 删除总预算，输入 0 返回）：").strip()
            if raw == "0":
                return
            if raw == TOTAL_BUDGET_CATEGORY:
                category = TOTAL_BUDGET_CATEGORY
            else:
                try:
                    category = validators.validate_category(raw)
                except ValueError as exc:
                    print(f"  输入有误：{exc}，请重新输入。")
                    continue
            if repository.delete_budget(self.conn, month, category):
                print(f"已删除 {month} {budget_name(category)}。")
            else:
                print("该月没有这个预算项目，请重新输入（输入 0 返回）。")
            return

    # ---- 7. 导入导出 ----

    def import_export_menu(self) -> None:
        while True:
            print()
            print("--- 导入导出 ---")
            print("  1. 导出记录为 CSV")
            print("  2. 导出完整备份为 JSON")
            print("  3. 从 CSV 导入记录")
            print("  4. 从 JSON 导入恢复")
            print("  0. 返回主菜单")
            choice = input("请选择操作（0-4）：").strip()
            if choice == "0":
                return
            if choice == "1":
                self._export_csv()
            elif choice == "2":
                self._export_json()
            elif choice == "3":
                self._import_csv()
            elif choice == "4":
                self._import_json()
            else:
                print("无效的选择，请输入 0 到 4 之间的数字。")

    @staticmethod
    def _default_export_path(prefix: str, suffix: str) -> Path:
        """生成默认导出路径：<项目根>/exports/<prefix>_<时间戳>.<suffix>。"""
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        return PROJECT_ROOT / "exports" / f"{prefix}_{stamp}.{suffix}"

    @staticmethod
    def _ask_path(prompt: str, default_path: Path) -> Path:
        raw = input(f"{prompt}（直接回车默认 {default_path}）：").strip()
        return Path(raw) if raw else default_path

    def _export_csv(self) -> None:
        print("\n--- 导出记录为 CSV ---")
        month = self._prompt_valid(
            "月份（YYYY-MM，直接回车导出全部）：", validators.validate_month, allow_blank=True
        )
        path = self._ask_path(
            "导出文件路径", self._default_export_path("transactions", "csv")
        )
        try:
            count = io_utils.export_csv(self.conn, path, month=month or None)
        except (OSError, ValueError) as exc:
            print(f"导出失败：{exc}")
            return
        print(f"导出成功！共 {count} 条记录，文件：{path}")

    def _export_json(self) -> None:
        print("\n--- 导出完整备份为 JSON ---")
        path = self._ask_path("导出文件路径", self._default_export_path("backup", "json"))
        try:
            tx_count, budget_count = io_utils.export_json(self.conn, path)
        except (OSError, ValueError) as exc:
            print(f"导出失败：{exc}")
            return
        print(f"导出成功！记录 {tx_count} 条、预算 {budget_count} 条，文件：{path}")

    def _import_csv(self) -> None:
        print("\n--- 从 CSV 导入记录 ---")
        raw = input("请输入要导入的 CSV 文件路径（直接回车取消）：").strip()
        if not raw:
            print("已取消。")
            return
        try:
            result = io_utils.import_csv(self.conn, raw)
        except (OSError, ValueError) as exc:
            print(f"导入失败：{exc}")
            return
        print(f"CSV 导入完成：成功 {result.success_count} 条，失败 {len(result.errors)} 条。")
        if result.errors:
            print("失败明细（最多显示前 10 条）：")
            for error in result.errors[:10]:
                print(f"  - {error}")
            if len(result.errors) > 10:
                print(f"  ... 另有 {len(result.errors) - 10} 条未显示")

    def _import_json(self) -> None:
        print("\n--- 从 JSON 导入恢复 ---")
        raw = input("请输入要恢复的 JSON 备份文件路径（直接回车取消）：").strip()
        if not raw:
            print("已取消。")
            return
        confirm = input("导入将覆盖当前全部记录和预算，确认继续？(y/n)：").strip().lower()
        if confirm != "y":
            print("已取消导入。")
            return
        try:
            result = io_utils.import_json(self.conn, raw)
        except (OSError, ValueError) as exc:
            print(f"导入失败，原有数据未改变：{exc}")
            return
        print(
            f"恢复成功！共恢复记录 {result.success_count} 条、"
            f"预算 {result.budget_count} 条。"
        )
