"""输入校验与格式化工具。

所有面向用户的输入（金额、日期、月份、类型、分类、备注）都在这里统一校验，
校验失败抛出 ValueError，由界面层捕获并向用户展示中文提示。
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from .models import EXPENSE, INCOME

# 金额上限：99,999,999.99 元
MAX_AMOUNT_CENTS = 9_999_999_999
MAX_CATEGORY_LEN = 20
MAX_NOTE_LEN = 200

# 默认分类
EXPENSE_CATEGORIES = ["餐饮", "交通", "购物", "居住", "娱乐", "医疗", "学习", "其他"]
INCOME_CATEGORIES = ["工资", "奖金", "理财", "兼职", "其他"]

TYPE_LABELS = {INCOME: "收入", EXPENSE: "支出"}
LABEL_TO_TYPE = {"收入": INCOME, "支出": EXPENSE, "income": INCOME, "expense": EXPENSE}

_AMOUNT_RE = re.compile(r"^\d{1,8}(\.\d{1,2})?$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MONTH_RE = re.compile(r"^\d{4}-\d{2}$")


def parse_amount(text: str) -> int:
    """把用户输入的金额（元）解析为整数分。

    例如 '35.5' -> 3550，'100' -> 10000。
    只接受正数，最多两位小数，上限 99999999.99 元。
    """
    raw = str(text).strip()
    if not raw:
        raise ValueError("金额不能为空")
    if raw.startswith("-"):
        raise ValueError("金额必须大于 0")
    if not _AMOUNT_RE.match(raw):
        raise ValueError("金额格式不正确，请输入正数且最多两位小数（如 35.50）")
    try:
        value = Decimal(raw)
    except InvalidOperation:
        raise ValueError("金额格式不正确，请输入数字") from None
    cents = int(value * 100)
    if cents <= 0:
        raise ValueError("金额必须大于 0")
    if cents > MAX_AMOUNT_CENTS:
        raise ValueError("金额超出上限（最大 99999999.99 元）")
    return cents


def format_amount(cents: int) -> str:
    """把整数分格式化为两位小数的元字符串，例如 3550 -> '35.50'，-500 -> '-5.00'。"""
    sign = "-" if cents < 0 else ""
    value = abs(int(cents))
    return f"{sign}{value // 100}.{value % 100:02d}"


def validate_date(text: str) -> str:
    """校验日期字符串 YYYY-MM-DD，返回规范形式。"""
    raw = str(text).strip()
    if not _DATE_RE.match(raw):
        raise ValueError("日期格式不正确，应为 YYYY-MM-DD（如 2026-12-16）")
    try:
        parsed = date.fromisoformat(raw)
    except ValueError:
        raise ValueError("日期无效，请检查年月日是否正确") from None
    return parsed.isoformat()


def validate_month(text: str) -> str:
    """校验月份字符串 YYYY-MM，返回规范形式。"""
    raw = str(text).strip()
    if not _MONTH_RE.match(raw):
        raise ValueError("月份格式不正确，应为 YYYY-MM（如 2026-12）")
    year, month = int(raw[:4]), int(raw[5:7])
    if not 1 <= month <= 12:
        raise ValueError("月份无效，应在 01 到 12 之间")
    if year < 1970 or year > 9999:
        raise ValueError("年份超出合理范围")
    return f"{year:04d}-{month:02d}"


def validate_type(text: str) -> str:
    """把输入（'1'/'2'/'收入'/'支出'/'income'/'expense'）规范化为交易类型常量。"""
    raw = str(text).strip()
    if raw in ("1", "支出", "expense"):
        return EXPENSE
    if raw in ("2", "收入", "income"):
        return INCOME
    raise ValueError("类型请选择 1（支出）或 2（收入）")


def validate_category(text: str, tx_type: str | None = None) -> str:
    """校验分类名称：非空、不含特殊字符、长度不超过 20。"""
    raw = str(text).strip()
    if not raw:
        raise ValueError("分类不能为空")
    if raw == "*":
        raise ValueError("分类名称不能为 *")
    if any(ch in raw for ch in "\r\n\t,"):
        raise ValueError("分类名称不能包含逗号、制表符或换行")
    if len(raw) > MAX_CATEGORY_LEN:
        raise ValueError(f"分类名称不能超过 {MAX_CATEGORY_LEN} 个字")
    return raw


def validate_note(text: str) -> str:
    """清理备注：去除首尾空白并限制长度不超过 200。"""
    raw = str(text).strip()
    if len(raw) > MAX_NOTE_LEN:
        raise ValueError(f"备注不能超过 {MAX_NOTE_LEN} 个字")
    return raw


def today_str() -> str:
    """今天的日期字符串 YYYY-MM-DD。"""
    return date.today().isoformat()


def current_month() -> str:
    """当前月份字符串 YYYY-MM。"""
    return date.today().strftime("%Y-%m")


def timestamp_now() -> str:
    """当前时间的 ISO 字符串，用于 created_at。"""
    return datetime.now().isoformat(timespec="seconds")


def categories_for(tx_type: str) -> list[str]:
    """返回指定交易类型的默认分类列表。"""
    return INCOME_CATEGORIES if tx_type == INCOME else EXPENSE_CATEGORIES
