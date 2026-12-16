"""SQLite 数据库连接与初始化。

数据库文件默认保存在项目根目录下的 data/ledger.db。
连接对象由调用方创建并传入各功能函数，方便测试时使用临时库或内存库。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

# 项目根目录：本文件位于 <项目根>/ledger/db.py，往上两级即项目根
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# 默认数据库文件路径
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "ledger.db"

# 建表语句：
# - transactions: 收支记录表，金额以「分」存储为整数
# - budgets: 预算表，(month, category) 为联合主键；category='*' 表示当月总预算
SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    type         TEXT    NOT NULL CHECK (type IN ('income', 'expense')),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    category     TEXT    NOT NULL,
    date         TEXT    NOT NULL,
    note         TEXT    NOT NULL DEFAULT '',
    created_at   TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_transactions_date ON transactions(date);

CREATE TABLE IF NOT EXISTS budgets (
    month        TEXT    NOT NULL,
    category     TEXT    NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    PRIMARY KEY (month, category)
);
"""


def connect(db_path: str | Path | None = None) -> sqlite3.Connection:
    """打开数据库连接。

    db_path 为 None 时使用默认路径 data/ledger.db；
    传入 ':memory:' 可创建只在内存中的临时数据库（测试常用）。
    如果数据库文件所在目录不存在，会自动创建。
    """
    path = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(path)
    # 让查询结果支持按列名访问，例如 row["category"]
    conn.row_factory = sqlite3.Row
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    """初始化数据库表结构（可重复调用，不会破坏已有数据）。"""
    conn.executescript(SCHEMA)
    conn.commit()
