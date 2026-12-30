import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from mini_index import (  # noqa: E402
    Database,
    Eq,
    Gt,
    PersistenceError,
    TransactionError,
)


def make_db() -> Database:
    db = Database()
    db.create_table(
        "students",
        [("roll", "int"), ("name", "str"), ("branch", "str"),
         ("cgpa", "float"), ("city", "str", True)],
        primary_key="roll",
        indexes={"branch": "hash", "cgpa": "sorted"},
    )
    for i in range(10):
        db.insert("students", {"roll": i, "name": f"S{i}",
                               "branch": "ECE" if i % 2 else "CSE",
                               "cgpa": 7.0 + i / 10.0,
                               "city": "Delhi" if i % 3 else None})
    return db


class TestTransactions(unittest.TestCase):
    def setUp(self):
        self.db = make_db()

    def test_commit_keeps_changes(self):
        with self.db.transaction():
            self.db.insert("students", {"roll": 99, "name": "New", "branch": "ECE",
                                        "cgpa": 9.0, "city": "Delhi"})
        self.assertIsNotNone(self.db.get("students", 99))

    def test_rollback_on_exception_restores_rows_and_indexes(self):
        with self.assertRaises(RuntimeError):
            with self.db.transaction():
                self.db.insert("students", {"roll": 99, "name": "Ghost",
                                            "branch": "ECE", "cgpa": 10.0, "city": None})
                self.db.delete("students", 0)
                self.db.update("students", 1, {"branch": "ME"})
                raise RuntimeError("boom")
        self.assertIsNone(self.db.get("students", 99))
        self.assertIsNotNone(self.db.get("students", 0))
        self.assertEqual(self.db.get("students", 1)["branch"], "ECE")
        # Indexes rolled back too: no ghost in the ECE bucket.
        rolls = [r["roll"] for r in self.db.query("students", Eq("branch", "ECE"))]
        self.assertNotIn(99, rolls)
        self.assertEqual(len(rolls), 5)

    def test_manual_begin_rollback(self):
        self.db.begin()
        self.db.delete("students", 0)
        self.db.rollback()
        self.assertIsNotNone(self.db.get("students", 0))

    def test_nested_transaction_rejected(self):
        self.db.begin()
        with self.assertRaises(TransactionError):
            self.db.begin()
        self.db.rollback()

    def test_commit_without_transaction_rejected(self):
        with self.assertRaises(TransactionError):
            self.db.commit()
        with self.assertRaises(TransactionError):
            self.db.rollback()

    def test_rollback_restores_created_table_absence(self):
        with self.assertRaises(RuntimeError):
            with self.db.transaction():
                self.db.create_table("temp", [("id", "int")], primary_key="id")
                raise RuntimeError("boom")
        self.assertNotIn("temp", self.db.table_names())


class TestPersistence(unittest.TestCase):
    def setUp(self):
        self.db = make_db()
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "db.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_save_load_round_trip(self):
        self.db.save(self.path)
        loaded = Database.load(self.path)
        self.assertEqual(loaded.table_names(), ["students"])
        self.assertEqual(loaded.query("students"), self.db.query("students"))

    def test_indexes_rebuilt_on_load(self):
        self.db.save(self.path)
        loaded = Database.load(self.path)
        # 10 rows / 2 branches: planner rightly prefers a scan here, so
        # check the rebuilt index objects directly instead of the plan.
        indexes = loaded.table("students").indexes
        self.assertEqual(indexes["branch"].kind, "hash")
        self.assertEqual(indexes["cgpa"].kind, "sorted")
        self.assertEqual(len(indexes["branch"]), 10)
        self.assertEqual(loaded.count("students", Gt("cgpa", 7.5)), 4)
        # And they stay consistent for new writes after load.
        loaded.insert("students", {"roll": 50, "name": "Post", "branch": "ECE",
                                   "cgpa": 9.5, "city": "Noida"})
        self.assertIn(50, [r["roll"] for r in loaded.query("students", Eq("branch", "ECE"))])

    def test_nulls_survive_round_trip(self):
        self.db.save(self.path)
        loaded = Database.load(self.path)
        self.assertIsNone(loaded.get("students", 0)["city"])

    def test_load_missing_file(self):
        with self.assertRaises(PersistenceError):
            Database.load(os.path.join(self.tmp.name, "nope.json"))

    def test_load_corrupt_file(self):
        with open(self.path, "w") as fh:
            fh.write("{not json")
        with self.assertRaises(PersistenceError):
            Database.load(self.path)

    def test_load_wrong_version(self):
        with open(self.path, "w") as fh:
            json.dump({"format_version": 999, "tables": []}, fh)
        with self.assertRaises(PersistenceError):
            Database.load(self.path)


if __name__ == "__main__":
    unittest.main()
