"""个人记账本 — 程序入口。

运行方式：在项目根目录执行  python main.py
"""

from __future__ import annotations

from ledger import db, ui


def main() -> None:
    conn = db.connect()
    db.init_db(conn)
    try:
        ui.LedgerUI(conn).run()
    except (KeyboardInterrupt, EOFError):
        print("\n已退出，再见！")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
