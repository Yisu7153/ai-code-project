"""数据模型定义。"""

from __future__ import annotations

from dataclasses import dataclass, field

# 交易类型常量
INCOME = "income"
EXPENSE = "expense"

# 预算表中表示「当月总预算」的特殊分类
TOTAL_BUDGET_CATEGORY = "*"


@dataclass
class Transaction:
    """一条收支记录。

    amount_cents 以「分」为单位存整数，避免浮点误差，例如 35.50 元存为 3550。
    date 为本地日期字符串，格式 YYYY-MM-DD。
    """

    id: int | None
    type: str  # INCOME 或 EXPENSE
    amount_cents: int
    category: str
    date: str
    note: str = ""
    created_at: str = ""


@dataclass
class Budget:
    """某个月某个分类的预算（category 为 '*' 时表示当月总预算）。"""

    month: str  # YYYY-MM
    category: str
    amount_cents: int


@dataclass
class CategoryStat:
    """分类统计条目：某分类的合计金额、笔数及占比（0~100）。"""

    category: str
    total_cents: int
    count: int
    percent: float


@dataclass
class MonthlyReport:
    """月度统计报表。"""

    month: str
    income_cents: int
    expense_cents: int
    balance_cents: int
    tx_count: int
    expense_by_category: list[CategoryStat] = field(default_factory=list)
    income_by_category: list[CategoryStat] = field(default_factory=list)


@dataclass
class BudgetStatus:
    """预算执行情况。remaining_cents 为负数表示超支金额。"""

    month: str
    category: str  # '*' 表示总预算
    budget_cents: int
    spent_cents: int
    remaining_cents: int
    percent: float
    over_budget: bool


@dataclass
class ImportResult:
    """导入结果：成功条数与逐行错误信息。"""

    success_count: int = 0
    errors: list[str] = field(default_factory=list)
    budget_count: int = 0
