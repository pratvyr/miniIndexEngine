import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from mini_index import (  # noqa: E402
    ColumnNotFoundError,
    Database,
    DuplicatePrimaryKeyError,
    EngineError,
    Eq,
    RowNotFoundError,
    SchemaError,
    TableExistsError,
    TableNotFoundError,
    TypeMismatchError,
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
    return db


def add(db, roll, name="A", branch="ECE", cgpa=8.0, city="Delhi"):
    return db.insert("students", {"roll": roll, "name": name, "branch": branch,
                                  "cgpa": cgpa, "city": city})


class TestCrud(unittest.TestCase):
    def setUp(self):
        self.db = make_db()

    def test_insert_and_get(self):
        add(self.db, 1, name="Aarav")
        row = self.db.get("students", 1)
        self.assertEqual(row["name"], "Aarav")
        self.assertEqual(row["cgpa"], 8.0)

    def test_get_missing_returns_none(self):
        self.assertIsNone(self.db.get("students", 404))

    def test_duplicate_pk_rejected(self):
        add(self.db, 1)
        with self.assertRaises(DuplicatePrimaryKeyError):
            add(self.db, 1, name="Other")

    def test_type_mismatch_rejected(self):
        with self.assertRaises(TypeMismatchError):
            add(self.db, 1, cgpa="high")

    def test_bool_is_not_an_int(self):
        with self.assertRaises(TypeMismatchError):
            add(self.db, True)

    def test_int_accepted_for_float_and_coerced(self):
        add(self.db, 1, cgpa=9)
        self.assertEqual(self.db.get("students", 1)["cgpa"], 9.0)
        self.assertIsInstance(self.db.get("students", 1)["cgpa"], float)

    def test_missing_non_nullable_rejected(self):
        with self.assertRaises(TypeMismatchError):
            self.db.insert("students", {"roll": 1, "name": "A"})

    def test_nullable_column_defaults_to_none(self):
        self.db.insert("students", {"roll": 1, "name": "A", "branch": "ECE", "cgpa": 8.0})
        self.assertIsNone(self.db.get("students", 1)["city"])

    def test_unknown_column_rejected(self):
        with self.assertRaises(ColumnNotFoundError):
            self.db.insert("students", {"roll": 1, "name": "A", "branch": "ECE",
                                        "cgpa": 8.0, "hostel": "H1"})

    def test_update_row(self):
        add(self.db, 1)
        updated = self.db.update("students", 1, {"cgpa": 9.2})
        self.assertEqual(updated["cgpa"], 9.2)
        self.assertEqual(self.db.get("students", 1)["cgpa"], 9.2)

    def test_update_missing_row(self):
        with self.assertRaises(RowNotFoundError):
            self.db.update("students", 99, {"cgpa": 9.0})

    def test_update_pk_change_rejected(self):
        add(self.db, 1)
        with self.assertRaises(EngineError):
            self.db.update("students", 1, {"roll": 2})

    def test_delete_row(self):
        add(self.db, 1)
        removed = self.db.delete("students", 1)
        self.assertEqual(removed["roll"], 1)
        self.assertIsNone(self.db.get("students", 1))

    def test_delete_missing_row(self):
        with self.assertRaises(RowNotFoundError):
            self.db.delete("students", 99)

    def test_missing_table_errors(self):
        with self.assertRaises(TableNotFoundError):
            self.db.insert("ghosts", {"roll": 1})
        with self.assertRaises(TableNotFoundError):
            self.db.query("ghosts")

    def test_duplicate_table_rejected(self):
        with self.assertRaises(TableExistsError):
            make_db_table_again(self.db)

    def test_bad_schema_rejected(self):
        db = Database()
        with self.assertRaises(SchemaError):
            db.create_table("t", [("id", "int")], primary_key="nope")
        with self.assertRaises(SchemaError):
            db.create_table("t", [("id", "uuid")], primary_key="id")

    def test_returned_rows_are_copies(self):
        add(self.db, 1)
        row = self.db.get("students", 1)
        row["name"] = "Hacked"
        self.assertEqual(self.db.get("students", 1)["name"], "A")
        rows = self.db.query("students", Eq("roll", 1))
        rows[0]["name"] = "Hacked"
        self.assertEqual(self.db.get("students", 1)["name"], "A")


def make_db_table_again(db):
    db.create_table("students", [("roll", "int")], primary_key="roll")


if __name__ == "__main__":
    unittest.main()
