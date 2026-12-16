"""统计报表：月度收支汇总、分类占比、预算执行情况。

本模块只读：所有查询都通过 repository 的聚合函数完成，不直接写 SQL，也不修改数据。
"""

from __future__ import annotations

import sqlite3

from . import repository, validators
from .models import (
    EXPENSE,
    INCOME,
    TOTAL_BUDGET_CATEGORY,
    BudgetStatus,
    CategoryStat,
    MonthlyReport,
)


def _category_stats(conn: sqlite3.Connection, month: str, tx_type: str) -> list[CategoryStat]:
    """计算某月某类型下各分类的合计与占比（占比保留一位小数）。"""
    totals = repository.category_totals(conn, month, tx_type)
    grand_total = sum(total_cents for _, total_cents, _ in totals)
    stats: list[CategoryStat] = []
    for category, total_cents, count in totals:
        percent = round(total_cents * 100.0 / grand_total, 1) if grand_total else 0.0
        stats.append(
            CategoryStat(category=category, total_cents=total_cents, count=count, percent=percent)
        )
    return stats


def monthly_report(conn: sqlite3.Connection, month: str) -> MonthlyReport:
    """生成某月的统计报表。

    包含收入合计、支出合计、结余（收入 - 支出）、笔数，以及按分类的收支明细。
    该月没有任何记录时，各项金额为 0，分类明细为空列表。
    """
    month = validators.validate_month(month)
    expense_stats = _category_stats(conn, month, EXPENSE)
    income_stats = _category_stats(conn, month, INCOME)

    income_cents = sum(stat.total_cents for stat in income_stats)
    expense_cents = sum(stat.total_cents for stat in expense_stats)
    tx_count = sum(stat.count for stat in expense_stats) + sum(stat.count for stat in income_stats)

    return MonthlyReport(
        month=month,
        income_cents=income_cents,
        expense_cents=expense_cents,
        balance_cents=income_cents - expense_cents,
        tx_count=tx_count,
        expense_by_category=expense_stats,
        income_by_category=income_stats,
    )


def budget_statuses(conn: sqlite3.Connection, month: str) -> list[BudgetStatus]:
    """计算某月所有预算的执行情况。

    - 总预算（category='*'）的已花费 = 当月全部支出之和；
    - 分类预算的已花费 = 当月该分类的支出之和（没有支出则为 0）；
    - 剩余为负数表示超支金额；恰好花完不算超支。
    返回顺序与 repository.list_budgets 一致：总预算在前。
    """
    month = validators.validate_month(month)
    budgets = repository.list_budgets(conn, month)
    if not budgets:
        return []

    spent_by_category = {
        category: total_cents
        for category, total_cents, _ in repository.category_totals(conn, month, EXPENSE)
    }
    total_spent = sum(spent_by_category.values())

    statuses: list[BudgetStatus] = []
    for budget in budgets:
        if budget.category == TOTAL_BUDGET_CATEGORY:
            spent_cents = total_spent
        else:
            spent_cents = spent_by_category.get(budget.category, 0)
        statuses.append(
            BudgetStatus(
                month=month,
                category=budget.category,
                budget_cents=budget.amount_cents,
                spent_cents=spent_cents,
                remaining_cents=budget.amount_cents - spent_cents,
                percent=round(spent_cents * 100.0 / budget.amount_cents, 1),
                over_budget=spent_cents > budget.amount_cents,
            )
        )
    return statuses


def over_budget_alerts(
    conn: sqlite3.Connection, month: str, expense_category: str | None = None
) -> list[BudgetStatus]:
    """返回某月已超支且与给定支出分类相关的预算。

    相关指：当月总预算，或分类正好等于 expense_category 的预算。
    expense_category 为 None 时返回全部已超支的预算。
    """
    alerts: list[BudgetStatus] = []
    for status in budget_statuses(conn, month):
        if not status.over_budget:
            continue
        if expense_category is None or status.category in (TOTAL_BUDGET_CATEGORY, expense_category):
            alerts.append(status)
    return alerts
