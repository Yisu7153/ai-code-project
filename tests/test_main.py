"""main 模块的单元测试：异常退出处理与数据库连接关闭。"""

import io
import sqlite3
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import main as main_module
from ledger import db, ui


class MainTests(unittest.TestCase):
    def _run_main_with_error(self, error: BaseException) -> tuple[sqlite3.Connection, str]:
        conn = db.connect(":memory:")
        buf = io.StringIO()
        with (
            patch.object(db, "connect", return_value=conn),
            patch.object(ui.LedgerUI, "run", side_effect=error),
            redirect_stdout(buf),
        ):
            main_module.main()
        return conn, buf.getvalue()

    def _assert_closed(self, conn: sqlite3.Connection) -> None:
        with self.assertRaises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")

    def test_keyboard_interrupt_exits_gracefully(self):
        conn, out = self._run_main_with_error(KeyboardInterrupt())
        self.assertIn("已退出，再见", out)
        self._assert_closed(conn)

    def test_eof_exits_gracefully(self):
        conn, out = self._run_main_with_error(EOFError())
        self.assertIn("已退出，再见", out)
        self._assert_closed(conn)

    def test_normal_exit_closes_connection(self):
        conn = db.connect(":memory:")
        buf = io.StringIO()
        with (
            patch.object(db, "connect", return_value=conn),
            patch.object(ui.LedgerUI, "run", return_value=None),
            redirect_stdout(buf),
        ):
            main_module.main()
        self._assert_closed(conn)


if __name__ == "__main__":
    unittest.main()
