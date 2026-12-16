"""CSV/JSON 导入导出。

- CSV：导出收支记录表格（UTF-8 带 BOM，Excel 可直接打开）；导入时逐行校验，
  跳过有问题的行并报告原因，其余记录追加进数据库。
- JSON：完整备份（收支记录 + 所有预算）。恢复时先整体校验，全部合法才在一个事务中
  覆盖当前数据；任何一步出错都整体回滚，原有数据不受影响。
"""

from __future__ import annotations

import csv
import io
import json
import sqlite3
from pathlib import Path

from . import repository, validators
from .models import (
    EXPENSE,
    INCOME,
    TOTAL_BUDGET_CATEGORY,
    Budget,
    ImportResult,
    Transaction,
)

CSV_HEADERS = ["类型", "金额", "分类", "日期", "备注"]
JSON_VERSION = 1


def _read_text(path: Path) -> str:
    """读取文本文件：优先 UTF-8（兼容 BOM），失败则尝试 GBK。"""
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        try:
            return path.read_text(encoding="gbk")
        except UnicodeDecodeError:
            raise ValueError("无法识别文件编码，请用 UTF-8 或 GBK 编码保存文件") from None


# ---------------------------------------------------------------------------
# CSV
# ---------------------------------------------------------------------------


def export_csv(conn: sqlite3.Connection, path: str | Path, month: str | None = None) -> int:
    """导出记录为 CSV，返回导出的记录条数。

    month 为 None 时导出全部记录，否则只导出该月（'YYYY-MM'）。
    文件使用 utf-8-sig 编码，Windows Excel 直接打开中文不乱码。
    """
    path = Path(path)
    transactions = repository.list_transactions(conn, month=month)
    transactions.sort(key=lambda tx: (tx.date, tx.id or 0))  # 按时间正序导出，便于阅读

    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(CSV_HEADERS)
        for tx in transactions:
            writer.writerow(
                [
                    validators.TYPE_LABELS[tx.type],
                    validators.format_amount(tx.amount_cents),
                    tx.category,
                    tx.date,
                    tx.note,
                ]
            )
    return len(transactions)


def import_csv(conn: sqlite3.Connection, path: str | Path) -> ImportResult:
    """从 CSV 文件导入记录（追加到现有数据中），返回导入结果。

    CSV 表头必须包含：类型,金额,分类,日期,备注。
    逐行校验：合法行插入；非法行跳过并记录原因（行号 + 错误说明）。
    """
    path = Path(path)
    if not path.exists():
        raise ValueError(f"文件不存在：{path}")

    reader = csv.DictReader(io.StringIO(_read_text(path)))
    if not reader.fieldnames:
        raise ValueError("CSV 文件为空或缺少表头")
    reader.fieldnames = [name.strip() if name else name for name in reader.fieldnames]
    missing = [header for header in CSV_HEADERS if header not in reader.fieldnames]
    if missing:
        raise ValueError(
            "CSV 缺少必要的列：" + "、".join(missing) + "（表头应为：类型,金额,分类,日期,备注）"
        )

    result = ImportResult()
    for row in reader:
        line_no = reader.line_num
        values = [(row.get(header) or "").strip() for header in CSV_HEADERS]
        if not any(values):
            continue  # 跳过空行
        raw_type, raw_amount, raw_category, raw_date, raw_note = values
        try:
            tx_type = validators.validate_type(raw_type)
            amount_cents = validators.parse_amount(raw_amount)
            category = validators.validate_category(raw_category, tx_type)
            date = validators.validate_date(raw_date)
            note = validators.validate_note(raw_note)
            repository.add_transaction(conn, tx_type, amount_cents, category, date, note)
        except ValueError as exc:
            result.errors.append(f"第 {line_no} 行：{exc}")
        else:
            result.success_count += 1
    return result


# ---------------------------------------------------------------------------
# JSON
# ---------------------------------------------------------------------------


def export_json(conn: sqlite3.Connection, path: str | Path) -> tuple[int, int]:
    """导出完整备份（收支记录 + 全部预算）为 JSON，返回 (记录条数, 预算条数)。

    金额以两位小数的元字符串保存，例如 "35.50"。
    """
    path = Path(path)
    transactions = repository.list_transactions(conn)
    transactions.sort(key=lambda tx: (tx.date, tx.id or 0))
    budgets = repository.list_all_budgets(conn)

    payload = {
        "version": JSON_VERSION,
        "exported_at": validators.timestamp_now(),
        "transactions": [
            {
                "id": tx.id,
                "type": tx.type,
                "amount": validators.format_amount(tx.amount_cents),
                "category": tx.category,
                "date": tx.date,
                "note": tx.note,
                "created_at": tx.created_at,
            }
            for tx in transactions
        ],
        "budgets": [
            {
                "month": budget.month,
                "category": budget.category,
                "amount": validators.format_amount(budget.amount_cents),
            }
            for budget in budgets
        ],
    }

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(transactions), len(budgets)


def _parse_backup_transaction(item: object, index: int) -> Transaction:
    """校验并解析备份文件中的一条收支记录。"""
    if not isinstance(item, dict):
        raise ValueError(f"transactions 第 {index} 条：应为对象")
    try:
        tx_type = item.get("type")
        if tx_type not in (INCOME, EXPENSE):
            raise ValueError("无效的交易类型（应为 income 或 expense）")

        amount_cents = validators.parse_amount(str(item.get("amount", "")))

        category = item.get("category")
        if not isinstance(category, str):
            raise ValueError("分类必须为文本")
        category = validators.validate_category(category)

        date = item.get("date")
        if not isinstance(date, str):
            raise ValueError("日期必须为文本")
        date = validators.validate_date(date)

        note = item.get("note", "")
        if note is None:
            note = ""
        if not isinstance(note, str):
            raise ValueError("备注必须为文本")
        note = validators.validate_note(note)

        created_at = item.get("created_at")
        if not isinstance(created_at, str) or not created_at.strip():
            created_at = validators.timestamp_now()

        raw_id = item.get("id")
        tx_id: int | None = None
        if raw_id is not None:
            if isinstance(raw_id, bool) or not isinstance(raw_id, int) or raw_id <= 0:
                raise ValueError("id 应为正整数")
            tx_id = raw_id
    except ValueError as exc:
        raise ValueError(f"transactions 第 {index} 条：{exc}") from None

    return Transaction(
        id=tx_id,
        type=tx_type,
        amount_cents=amount_cents,
        category=category,
        date=date,
        note=note,
        created_at=created_at,
    )


def _parse_backup_budget(item: object, index: int) -> Budget:
    """校验并解析备份文件中的一条预算。"""
    if not isinstance(item, dict):
        raise ValueError(f"budgets 第 {index} 条：应为对象")
    try:
        month = item.get("month")
        if not isinstance(month, str):
            raise ValueError("月份必须为文本")
        month = validators.validate_month(month)

        category = item.get("category")
        if not isinstance(category, str):
            raise ValueError("分类必须为文本")
        if category != TOTAL_BUDGET_CATEGORY:
            category = validators.validate_category(category)

        amount_cents = validators.parse_amount(str(item.get("amount", "")))
    except ValueError as exc:
        raise ValueError(f"budgets 第 {index} 条：{exc}") from None

    return Budget(month=month, category=category, amount_cents=amount_cents)


def import_json(conn: sqlite3.Connection, path: str | Path) -> ImportResult:
    """从 JSON 备份文件恢复数据（覆盖当前全部记录和预算）。

    先完整校验文件结构与每一条数据，全部合法后才在一个事务中覆盖写入；
    校验失败或写入失败都会保持原有数据不变。
    """
    path = Path(path)
    if not path.exists():
        raise ValueError(f"文件不存在：{path}")

    try:
        data = json.loads(_read_text(path))
    except json.JSONDecodeError as exc:
        raise ValueError(f"不是有效的 JSON 文件：{exc}") from None

    if not isinstance(data, dict):
        raise ValueError("备份文件格式不正确：顶层应为对象")
    version = data.get("version")
    if version != JSON_VERSION:
        raise ValueError(f"不支持的备份版本：{version!r}（当前支持版本 {JSON_VERSION}）")
    raw_transactions = data.get("transactions")
    raw_budgets = data.get("budgets")
    if not isinstance(raw_transactions, list):
        raise ValueError("备份文件格式不正确：transactions 应为列表")
    if not isinstance(raw_budgets, list):
        raise ValueError("备份文件格式不正确：budgets 应为列表")

    transactions = [
        _parse_backup_transaction(item, idx) for idx, item in enumerate(raw_transactions, start=1)
    ]
    budgets = [_parse_backup_budget(item, idx) for idx, item in enumerate(raw_budgets, start=1)]

    try:
        repository.restore_all(conn, transactions, budgets)
    except sqlite3.Error as exc:
        raise ValueError(f"写入数据库失败，已回滚，原有数据未改变：{exc}") from None

    return ImportResult(success_count=len(transactions), errors=[], budget_count=len(budgets))
