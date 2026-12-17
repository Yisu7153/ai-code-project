"""数据访问层（repository）：对 transactions 和 budgets 两张表的增删改查。

约定：
- 只有这一层直接写 SQL，其他模块都通过这里的函数操作数据库；
- 所有 SQL 都用 ? 占位符传参（参数化查询），绝不拼接用户输入；
- 写操作用 with conn: 自动提交事务，出错自动回滚。
"""

from __future__ import annotations

import sqlite3

from . import validators
from .models import EXPENSE, INCOME, TOTAL_BUDGET_CATEGORY, Budget, Transaction


def _check_amount_cents(amount_cents: int) -> int:
    """金额（分）必须是正整数且不超过上限。"""
    if isinstance(amount_cents, bool) or not isinstance(amount_cents, int) or amount_cents <= 0:
        raise ValueError("金额必须为正整数（单位：分）")
    if amount_cents > validators.MAX_AMOUNT_CENTS:
        raise ValueError("金额超出上限")
    return amount_cents


def _check_transaction_fields(
    tx_type: str, amount_cents: int, category: str, date: str, note: str
) -> tuple[str, int, str, str, str]:
    """校验并规范化一条记录的各字段。"""
    if tx_type not in (INCOME, EXPENSE):
        raise ValueError("无效的交易类型")
    return (
        tx_type,
        _check_amount_cents(amount_cents),
        validators.validate_category(category, tx_type),
        validators.validate_date(date),
        validators.validate_note(note),
    )


def _row_to_transaction(row: sqlite3.Row) -> Transaction:
    """把数据库查询到的一行转换为 Transaction 对象。"""
    return Transaction(
        id=row["id"],
        type=row["type"],
        amount_cents=row["amount_cents"],
        category=row["category"],
        date=row["date"],
        note=row["note"],
        created_at=row["created_at"],
    )


# ---------------------------------------------------------------------------
# 收支记录
# ---------------------------------------------------------------------------


def add_transaction(
    conn: sqlite3.Connection,
    tx_type: str,
    amount_cents: int,
    category: str,
    date: str,
    note: str = "",
) -> int:
    """新增一条记录，返回新记录的 id。"""
    tx_type, amount_cents, category, date, note = _check_transaction_fields(
        tx_type, amount_cents, category, date, note
    )
    with conn:
        cur = conn.execute(
            "INSERT INTO transactions (type, amount_cents, category, date, note, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (tx_type, amount_cents, category, date, note, validators.timestamp_now()),
        )
    return int(cur.lastrowid)


def get_transaction(conn: sqlite3.Connection, tx_id: int) -> Transaction | None:
    """按 id 查询一条记录，不存在返回 None。"""
    row = conn.execute("SELECT * FROM transactions WHERE id = ?", (tx_id,)).fetchone()
    return _row_to_transaction(row) if row is not None else None


def _transaction_filters(
    month: str | None = None,
    tx_type: str | None = None,
    category: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> tuple[str, list[object]]:
    """根据筛选条件构造 WHERE 子句和参数列表。

    返回 (where_sql, params)；没有任何条件时 where_sql 为空字符串。
    月份与日期范围可以叠加；日期范围为闭区间（包含起止当天）。
    """
    clauses: list[str] = []
    params: list[object] = []

    if month is not None:
        month = validators.validate_month(month)
        clauses.append("date LIKE ?")
        params.append(f"{month}-%")
    if start_date is not None:
        start_date = validators.validate_date(start_date)
        clauses.append("date >= ?")
        params.append(start_date)
    if end_date is not None:
        end_date = validators.validate_date(end_date)
        clauses.append("date <= ?")
        params.append(end_date)
    if start_date is not None and end_date is not None and start_date > end_date:
        raise ValueError("开始日期不能晚于结束日期")
    if tx_type is not None:
        if tx_type not in (INCOME, EXPENSE):
            raise ValueError("无效的交易类型")
        clauses.append("type = ?")
        params.append(tx_type)
    if category is not None:
        clauses.append("category = ?")
        params.append(category)

    where_sql = " WHERE " + " AND ".join(clauses) if clauses else ""
    return where_sql, params


def list_transactions(
    conn: sqlite3.Connection,
    month: str | None = None,
    tx_type: str | None = None,
    category: str | None = None,
    limit: int | None = None,
    offset: int = 0,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[Transaction]:
    """查询记录列表，可按月份、日期范围、类型、分类筛选，按日期和 id 倒序排列。

    month 形如 '2026-12'；为 None 表示不限月份。
    start_date / end_date 形如 '2026-12-16'，为闭区间，可与 month 叠加使用。
    limit 为 None 表示不限制返回条数；offset 用于分页。
    """
    where_sql, params = _transaction_filters(month, tx_type, category, start_date, end_date)

    sql = "SELECT * FROM transactions" + where_sql + " ORDER BY date DESC, id DESC"
    if limit is not None:
        sql += " LIMIT ? OFFSET ?"
        params.extend([limit, offset])

    rows = conn.execute(sql, params).fetchall()
    return [_row_to_transaction(row) for row in rows]


def count_transactions(
    conn: sqlite3.Connection,
    month: str | None = None,
    tx_type: str | None = None,
    category: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> int:
    """统计符合条件的记录总数，筛选参数含义与 list_transactions 相同。"""
    where_sql, params = _transaction_filters(month, tx_type, category, start_date, end_date)
    row = conn.execute("SELECT COUNT(*) AS cnt FROM transactions" + where_sql, params).fetchone()
    return int(row["cnt"])


def transaction_totals(
    conn: sqlite3.Connection,
    month: str | None = None,
    tx_type: str | None = None,
    category: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> tuple[int, int]:
    """统计全部符合条件的记录的收入/支出合计（分），返回 (收入合计, 支出合计)。

    与 list_transactions 不同，不受 limit/offset 影响，分页时用于计算总合计。
    没有匹配记录时返回 (0, 0)。
    """
    where_sql, params = _transaction_filters(month, tx_type, category, start_date, end_date)
    row = conn.execute(
        "SELECT "
        "COALESCE(SUM(CASE WHEN type = ? THEN amount_cents ELSE 0 END), 0) AS income_cents, "
        "COALESCE(SUM(CASE WHEN type = ? THEN amount_cents ELSE 0 END), 0) AS expense_cents "
        "FROM transactions" + where_sql,
        [INCOME, EXPENSE, *params],
    ).fetchone()
    return int(row["income_cents"]), int(row["expense_cents"])


def update_transaction(
    conn: sqlite3.Connection,
    tx_id: int,
    tx_type: str,
    amount_cents: int,
    category: str,
    date: str,
    note: str = "",
) -> bool:
    """按 id 修改一条记录的全部字段；记录不存在返回 False。"""
    tx_type, amount_cents, category, date, note = _check_transaction_fields(
        tx_type, amount_cents, category, date, note
    )
    with conn:
        cur = conn.execute(
            "UPDATE transactions SET type = ?, amount_cents = ?, category = ?, date = ?, note = ? "
            "WHERE id = ?",
            (tx_type, amount_cents, category, date, note, tx_id),
        )
    return cur.rowcount > 0


def delete_transaction(conn: sqlite3.Connection, tx_id: int) -> bool:
    """按 id 删除一条记录；记录不存在返回 False。"""
    with conn:
        cur = conn.execute("DELETE FROM transactions WHERE id = ?", (tx_id,))
    return cur.rowcount > 0


def category_totals(
    conn: sqlite3.Connection, month: str, tx_type: str
) -> list[tuple[str, int, int]]:
    """按月、按类型汇总各分类，返回 [(分类, 合计金额分, 笔数), ...]，按合计降序。

    使用 SQL 聚合：GROUP BY 分组，SUM 求和，COUNT(*) 计数。
    """
    month = validators.validate_month(month)
    if tx_type not in (INCOME, EXPENSE):
        raise ValueError("无效的交易类型")
    rows = conn.execute(
        "SELECT category, SUM(amount_cents) AS total_cents, COUNT(*) AS cnt "
        "FROM transactions WHERE type = ? AND date LIKE ? "
        "GROUP BY category ORDER BY total_cents DESC, category",
        (tx_type, f"{month}-%"),
    ).fetchall()
    return [(row["category"], row["total_cents"], row["cnt"]) for row in rows]


# ---------------------------------------------------------------------------
# 预算
# ---------------------------------------------------------------------------


def _check_budget_fields(month: str, category: str, amount_cents: int) -> tuple[str, str, int]:
    month = validators.validate_month(month)
    if category != TOTAL_BUDGET_CATEGORY:
        category = validators.validate_category(category)
    return month, category, _check_amount_cents(amount_cents)


def set_budget(conn: sqlite3.Connection, month: str, category: str, amount_cents: int) -> None:
    """设置某月某分类的预算；已存在则更新金额（UPSERT）。"""
    month, category, amount_cents = _check_budget_fields(month, category, amount_cents)
    with conn:
        conn.execute(
            "INSERT INTO budgets (month, category, amount_cents) VALUES (?, ?, ?) "
            "ON CONFLICT(month, category) DO UPDATE SET amount_cents = excluded.amount_cents",
            (month, category, amount_cents),
        )


def get_budget(conn: sqlite3.Connection, month: str, category: str) -> Budget | None:
    """查询某月某分类的预算，不存在返回 None。"""
    row = conn.execute(
        "SELECT month, category, amount_cents FROM budgets WHERE month = ? AND category = ?",
        (month, category),
    ).fetchone()
    if row is None:
        return None
    return Budget(month=row["month"], category=row["category"], amount_cents=row["amount_cents"])


def list_budgets(conn: sqlite3.Connection, month: str) -> list[Budget]:
    """列出某月全部预算：总预算（'*'）排在最前面，其余按分类名排序。"""
    month = validators.validate_month(month)
    rows = conn.execute(
        "SELECT month, category, amount_cents FROM budgets WHERE month = ? "
        "ORDER BY CASE WHEN category = ? THEN 0 ELSE 1 END, category",
        (month, TOTAL_BUDGET_CATEGORY),
    ).fetchall()
    return [Budget(month=r["month"], category=r["category"], amount_cents=r["amount_cents"]) for r in rows]


def delete_budget(conn: sqlite3.Connection, month: str, category: str) -> bool:
    """删除某月某分类的预算；不存在返回 False。"""
    with conn:
        cur = conn.execute(
            "DELETE FROM budgets WHERE month = ? AND category = ?",
            (month, category),
        )
    return cur.rowcount > 0


def list_all_budgets(conn: sqlite3.Connection) -> list[Budget]:
    """列出所有月份的预算（导出完整备份时使用），按月份、分类排序。"""
    rows = conn.execute(
        "SELECT month, category, amount_cents FROM budgets "
        "ORDER BY month, CASE WHEN category = ? THEN 0 ELSE 1 END, category",
        (TOTAL_BUDGET_CATEGORY,),
    ).fetchall()
    return [Budget(month=r["month"], category=r["category"], amount_cents=r["amount_cents"]) for r in rows]


# ---------------------------------------------------------------------------
# 其他
# ---------------------------------------------------------------------------


def clear_all(conn: sqlite3.Connection) -> None:
    """清空全部记录和预算（导入 JSON 备份恢复时使用）。"""
    with conn:
        conn.execute("DELETE FROM transactions")
        conn.execute("DELETE FROM budgets")


def restore_all(
    conn: sqlite3.Connection, transactions: list[Transaction], budgets: list[Budget]
) -> None:
    """在一个事务中清空并写入全部记录与预算（JSON 备份恢复使用）。

    任何一步失败都会整体回滚，原有数据不受影响。
    Transaction.id 为 None 时自动分配新 id，否则保留备份中的原 id。
    """
    with conn:
        conn.execute("DELETE FROM transactions")
        conn.execute("DELETE FROM budgets")
        for tx in transactions:
            if tx.id is not None:
                conn.execute(
                    "INSERT INTO transactions (id, type, amount_cents, category, date, note, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (tx.id, tx.type, tx.amount_cents, tx.category, tx.date, tx.note, tx.created_at),
                )
            else:
                conn.execute(
                    "INSERT INTO transactions (type, amount_cents, category, date, note, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (tx.type, tx.amount_cents, tx.category, tx.date, tx.note, tx.created_at),
                )
        for budget in budgets:
            conn.execute(
                "INSERT INTO budgets (month, category, amount_cents) VALUES (?, ?, ?)",
                (budget.month, budget.category, budget.amount_cents),
            )
