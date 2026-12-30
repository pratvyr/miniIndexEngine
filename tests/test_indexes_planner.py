import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from mini_index import (  # noqa: E402
    Between,
    ColumnNotFoundError,
    Database,
    Eq,
    Gt,
    Gte,
    Lt,
    TypeMismatchError,
)
from mini_index.indexes import HashIndex, SortedIndex  # noqa: E402


def seeded_db(n=200) -> Database:
    """Deterministic data: branches cycle, cgpa spreads 6.0..9.9."""
    db = Database()
    db.create_table(
        "students",
        [("roll", "int"), ("branch", "str"), ("cgpa", "float"), ("active", "bool")],
        primary_key="roll",
        indexes={"branch": "hash", "cgpa": "sorted", "active": "hash"},
    )
    branches = ["ECE", "CSE", "ME", "EE"]
    for i in range(n):
        db.insert("students", {
            "roll": i, "branch": branches[i % 4],
            "cgpa": 6.0 + (i % 40) / 10.0, "active": i % 2 == 0,
        })
    return db


class TestIndexesDirectly(unittest.TestCase):
    def test_hash_index_duplicates_and_remove(self):
        idx = HashIndex("branch")
        idx.add("ECE", 1); idx.add("ECE", 2); idx.add("CSE", 3)
        self.assertEqual(sorted(idx.lookup("ECE")), [1, 2])
        self.assertEqual(idx.distinct, 2)
        idx.remove("ECE", 1)
        self.assertEqual(idx.lookup("ECE"), [2])
        self.assertEqual(len(idx), 2)

    def test_sorted_index_range_with_duplicates(self):
        idx = SortedIndex("cgpa", block_size=4)  # tiny blocks force splits
        for pk in range(50):
            idx.add(float(pk % 10), pk)
        self.assertGreater(idx.block_count, 1)
        got = idx.range(3.0, 5.0)
        self.assertEqual(sorted(got), [pk for pk in range(50) if 3 <= pk % 10 <= 5])
        self.assertEqual(sorted(idx.lookup(7.0)), [7, 17, 27, 37, 47])

    def test_sorted_index_exclusive_bounds_and_remove(self):
        idx = SortedIndex("x", block_size=4)
        for pk in range(30):
            idx.add(pk, pk)
        self.assertEqual(idx.range(5, 8, low_inc=False, high_inc=False), [6, 7])
        self.assertEqual(idx.range(None, 2), [0, 1, 2])
        self.assertEqual(idx.range(28, None), [28, 29])
        idx.remove(6, 6)
        self.assertEqual(idx.range(5, 8), [5, 7, 8])
        entries = list(idx.entries())
        self.assertEqual(entries, sorted(entries))

    def test_sorted_index_random_ops_stay_sorted(self):
        rng = random.Random(42)
        idx = SortedIndex("x", block_size=8)
        live = {}
        for pk in range(300):
            key = rng.randint(0, 50)
            idx.add(key, pk)
            live[pk] = key
        for pk in list(live)[::3]:
            idx.remove(live.pop(pk), pk)
        self.assertEqual(len(idx), len(live))
        entries = list(idx.entries())
        self.assertEqual(entries, sorted(entries))
        self.assertEqual(sorted(pk for _, pk in entries), sorted(live))


class TestQueriesAndPlanner(unittest.TestCase):
    def setUp(self):
        self.db = seeded_db()

    def test_hash_index_equality_query(self):
        rows = self.db.query("students", Eq("branch", "ECE"))
        self.assertEqual(len(rows), 50)
        self.assertTrue(all(r["branch"] == "ECE" for r in rows))

    def test_sorted_range_query(self):
        rows = self.db.query("students", Between("cgpa", 9.0, 9.9))
        expected = [i for i in range(200) if 9.0 <= 6.0 + (i % 40) / 10.0 <= 9.9]
        self.assertEqual([r["roll"] for r in rows], expected)

    def test_gt_lt_queries(self):
        self.assertEqual(self.db.count("students", Gt("cgpa", 9.8)), 5)
        self.assertEqual(self.db.count("students", Lt("cgpa", 6.1)), 5)
        self.assertEqual(self.db.count("students", Gte("cgpa", 9.9)), 5)

    def test_compound_and(self):
        rows = self.db.query("students", Eq("branch", "ECE") & Gt("cgpa", 9.0))
        self.assertTrue(rows)
        self.assertTrue(all(r["branch"] == "ECE" and r["cgpa"] > 9.0 for r in rows))

    def test_compound_or(self):
        rows = self.db.query("students", Eq("branch", "ECE") | Eq("branch", "CSE"))
        self.assertEqual(len(rows), 100)

    def test_or_with_unindexed_branch_still_correct(self):
        # 'roll' > 195 has no sorted index -> planner must scan, results same.
        rows = self.db.query("students", Eq("branch", "EE") | Gt("roll", 195))
        expected = {i for i in range(200) if i % 4 == 3 or i > 195}
        self.assertEqual({r["roll"] for r in rows}, expected)

    def test_planner_picks_pk_lookup(self):
        plan = self.db.plan("students", Eq("roll", 7))
        self.assertEqual(plan.strategy, "pk_lookup")

    def test_planner_picks_hash_index(self):
        plan = self.db.plan("students", Eq("branch", "ECE"))
        self.assertEqual(plan.strategy, "hash_index")
        self.assertEqual(plan.index_column, "branch")

    def test_planner_picks_sorted_for_range(self):
        plan = self.db.plan("students", Between("cgpa", 8.0, 9.0))
        self.assertEqual(plan.strategy, "sorted_index")

    def test_planner_scans_for_low_cardinality(self):
        # 'active' has 2 distinct values over 200 rows: index would touch
        # ~half the table, so the planner should prefer a scan.
        plan = self.db.plan("students", Eq("active", True))
        self.assertEqual(plan.strategy, "full_scan")

    def test_planner_scans_without_index(self):
        plan = self.db.plan("students", Gt("roll", 10))
        self.assertEqual(plan.strategy, "full_scan")

    def test_explain_mentions_strategy_and_estimate(self):
        text = self.db.explain("students", Eq("branch", "ECE"))
        self.assertIn("hash_index", text)
        self.assertIn("Estimated rows", text)

    def test_index_consistent_after_update(self):
        self.db.update("students", 0, {"branch": "CSE", "cgpa": 9.9})
        self.assertNotIn(0, [r["roll"] for r in self.db.query("students", Eq("branch", "ECE"))])
        self.assertIn(0, [r["roll"] for r in self.db.query("students", Eq("branch", "CSE"))])
        self.assertIn(0, [r["roll"] for r in self.db.query("students", Gte("cgpa", 9.9))])

    def test_index_consistent_after_delete(self):
        self.db.delete("students", 0)
        self.assertNotIn(0, [r["roll"] for r in self.db.query("students", Eq("branch", "ECE"))])
        self.assertEqual(self.db.count("students", Between("cgpa", 6.0, 6.0)), 4)

    def test_create_index_on_existing_data(self):
        db = Database()
        db.create_table("t", [("id", "int"), ("v", "str")], primary_key="id")
        for i in range(20):
            db.insert("t", {"id": i, "v": "x" if i % 5 == 0 else "y"})
        db.table("t").create_index("v", "hash")
        self.assertEqual(db.count("t", Eq("v", "x")), 4)

    def test_predicate_unknown_column_and_bad_type(self):
        with self.assertRaises(ColumnNotFoundError):
            self.db.query("students", Eq("hostel", "H1"))
        with self.assertRaises(TypeMismatchError):
            self.db.query("students", Eq("cgpa", "high"))

    def test_empty_result_and_no_predicate(self):
        self.assertEqual(self.db.query("students", Eq("branch", "AE")), [])
        self.assertEqual(len(self.db.query("students")), 200)


if __name__ == "__main__":
    unittest.main()
