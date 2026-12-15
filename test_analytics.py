from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from agent import _verified_result, ask_agent
from analytics import run_read_only_query


class ReadOnlyQueryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_directory = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_directory.name) / "test.sqlite"
        with sqlite3.connect(self.database_path) as connection:
            connection.execute(
                "CREATE TABLE payments (payment_type TEXT, payment_value TEXT)"
            )
            connection.executemany(
                "INSERT INTO payments VALUES (?, ?)",
                [("credit_card", "12.50"), ("debit_card", "7.25")],
            )

    def tearDown(self) -> None:
        self.temp_directory.cleanup()

    def test_select_returns_verifiable_rows(self) -> None:
        result = run_read_only_query(
            self.database_path,
            "SELECT payment_type, SUM(payment_value) AS paid "
            "FROM payments GROUP BY payment_type ORDER BY paid DESC",
        )

        self.assertEqual(result.columns, ["payment_type", "paid"])
        self.assertEqual(result.rows[0], {"payment_type": "credit_card", "paid": 12.5})
        self.assertFalse(result.truncated)

    def test_rejects_mutations_and_non_allowlisted_tables(self) -> None:
        for sql in (
            "DELETE FROM payments",
            "PRAGMA table_info(payments)",
            "SELECT name FROM sqlite_master",
            "SELECT * FROM secrets",
        ):
            with self.subTest(sql=sql), self.assertRaises((ValueError, sqlite3.DatabaseError)):
                run_read_only_query(self.database_path, sql)

    def test_rejects_multiple_statements(self) -> None:
        with self.assertRaises((sqlite3.DatabaseError, sqlite3.ProgrammingError)):
            run_read_only_query(
                self.database_path,
                "SELECT payment_type FROM payments; DELETE FROM payments",
            )

    def test_segment_question_abstains_without_model_or_database(self) -> None:
        import asyncio

        result = asyncio.run(
            ask_agent(
                "Which customer segment generated the most revenue last quarter, and why?",
                self.database_path,
            )
        )

        self.assertIn("no customer-segment field", result.answer)
        self.assertIsNone(result.evidence)

    def test_agent_without_sql_evidence_must_withhold_answer(self) -> None:
        result = _verified_result("An unsupported guess", [])

        self.assertIn("no SQL evidence", result.answer)
        self.assertIsNone(result.evidence)


if __name__ == "__main__":
    unittest.main()