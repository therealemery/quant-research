import json
import unittest

from quantlab.smart_money import audit_truncation, compare, evaluate, fixture

D1, D2, D3, D4, D5 = "2020-01-02", "2020-01-03", "2020-01-06", "2020-01-07", "2020-01-08"


def compute(rows, **options):
    return evaluate(rows, window=2, **options)["values"]


def table(rows=None, **options):
    return {(v["day"], v["code"]): v for v in compute(fixture() if rows is None else rows, **options)}


class SmartMoneyTests(unittest.TestCase):
    def test_hand_calculated_q(self):
        got = table()
        # A: the two highest S minutes trade 3000 of 20000 shares for 30600 of 202650 yuan.
        self.assertAlmostEqual(got[D2, "A"]["q"], (30600 / 3000) / (202650 / 20000), places=12)
        # B: the second minute lands exactly on the 20% boundary and is kept.
        self.assertAlmostEqual(got[D2, "B"]["q"], (100550 / 5000) / (504800 / 25000), places=12)
        # A across the 2:1 split: post-split shares are restated to 4000, 2000, 4000.
        self.assertAlmostEqual(got[D4, "A"]["q"], (30350 / 3000) / (202650 / 20000), places=12)
        # With S = |R| * sqrt(V) only the 2000-share minute fits under the cutoff.
        self.assertAlmostEqual(table(beta=-0.5)[D2, "A"]["q"], (20500 / 2000) / (202650 / 20000),
                               places=12)
        json.dumps(evaluate(fixture(), window=2), allow_nan=False)

    def test_point_in_time_keys_and_missing_reasons(self):
        got = table()
        self.assertEqual(sorted(got), sorted(
            [(D1, "A"), (D1, "B"), (D2, "A"), (D2, "B"), (D3, "A"), (D3, "B"), (D3, "C"),
             (D4, "A"), (D4, "B"), (D4, "C"), (D5, "A"), (D5, "C")]))
        self.assertEqual({k: v["reason"] for k, v in got.items() if v["q"] is None}, {
            (D1, "A"): "insufficient_days", (D1, "B"): "insufficient_days",
            (D3, "B"): "insufficient_days", (D4, "B"): "insufficient_days",
            (D3, "C"): "empty_smart_set"})
        self.assertTrue(all(v["reason"] is None for v in got.values() if v["q"] is not None))

    def test_zero_volume_is_counted_and_never_ranked(self):
        report = evaluate(fixture(), window=2)
        self.assertEqual(report["zero_volume_minutes"], 2)
        rows = fixture()
        idle = next(r for r in rows if r.get("volume") == 0 and r["day"] == D2)
        idle["open"] = 19.0  # A ranked idle minute would divide by zero volume.
        self.assertEqual(compute(rows), report["values"])
        for change in ({"amount": 0.0}, {"open": 0.0}, {"close": -1.0}, {"volume": -100},
                       {"volume": 100.5}, {"volume": True}, {"amount": float("inf")}):
            rows = fixture()
            rows[0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                compute(rows)
        rows = fixture()
        next(r for r in rows if r.get("volume") == 0)["amount"] = 1.0
        with self.assertRaisesRegex(ValueError, "volume"):
            compute(rows)

    def test_adjustment_break_is_exposed(self):
        rows = fixture()
        for row in rows:
            if row["code"] == "A" and "factor" in row:
                row["factor"] = 1.0  # The split is forgotten.
        with self.assertRaisesRegex(ValueError, "Adjustment mismatch: A " + D4):
            compute(rows)
        rows = fixture()
        next(r for r in rows if r["code"] == "A" and r["day"] == D4)["factor"] = 2.5
        with self.assertRaisesRegex(ValueError, "factor"):
            compute(rows)

    def test_unadjusted_implementation_fails_parity(self):
        rows = fixture()
        for row in rows:
            if row["code"] == "A" and "factor" in row:
                row["factor"] = 1.0
                row["pre_close"] = {D4: 10.0}.get(row["day"], row["pre_close"])  # Break hidden.
        with self.assertRaisesRegex(ValueError, "Value mismatch.*" + D4) as caught:
            compare(compute(fixture()), compute(rows))
        self.assertNotIn(D2, str(caught.exception))

    def test_future_constituents_are_exposed(self):
        bars = [r for r in fixture() if "minute" in r]
        final = [{"day": D1, "code": code, "member": True} for code in ("A", "C")]
        with self.assertRaisesRegex(ValueError, "Key mismatch") as caught:
            compare(compute(fixture()), compute(bars + final))
        message = str(caught.exception)
        self.assertRegex(message, f"unexpected.*{D1}.*C")  # Joined on 01-06.
        self.assertRegex(message, f"absent.*{D1}.*B")  # Removed on 01-08, survivorship.

    def test_history_is_stable_when_future_rows_change(self):
        audit_truncation(fixture(), compute)

        def peek(rows):
            values = compute(rows)
            later = {(v["day"], v["code"]): v["q"] for v in values}
            days = sorted({v["day"] for v in values})
            ahead = dict(zip(days, days[1:]))
            return [dict(v, q=later.get((ahead.get(v["day"]), v["code"]))) for v in values]

        with self.assertRaisesRegex(ValueError, "later rows"):
            audit_truncation(fixture(), peek)

    def test_compare_requires_keys_mask_and_values(self):
        base = [{"day": D1, "code": "A", "q": 1.0}, {"day": D1, "code": "B", "q": None}]
        report = compare(base, [dict(base[0], q=1.0 + 5e-9), base[1]])
        self.assertEqual((report["keys"], report["missing"]), (2, 1))
        self.assertLess(report["max_abs_error"], 1e-8)
        for other, message in (
            ([dict(base[0], q=1.0 + 2e-8), base[1]], "Value mismatch"),
            ([base[0], dict(base[1], q=1.0)], "mask"),
            ([dict(base[0], q=None), base[1]], "mask"),
            ([base[0]], "Key mismatch"),
            ([base[0], base[0]], "Duplicate"),
            ([dict(base[0], q=float("nan")), base[1]], "finite"),
            ([dict(base[0], q="1.0"), base[1]], "finite"),
            ([{"day": D1, "code": "A"}, base[1]], "day, code and q"),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                compare(base, other)

    def test_rejects_unknown_fields_duplicates_and_bad_parameters(self):
        rows = fixture()
        bar = next(r for r in rows if "minute" in r)
        event = next(r for r in rows if "member" in r)
        for extra in ({"day": D1, "path": "/data"}, dict(bar, extra=1), dict(bar),
                      dict(bar, minute=1200), dict(bar, minute=1160), dict(bar, day="20200102"),
                      dict(bar, code=""), dict(event), dict(event, member=1), None):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                compute(rows + [extra])
        for options in ({"beta": float("nan")}, {"beta": "0.1"}, {"cutoff_pct": 0},
                        {"cutoff_pct": 20.0}, {"cutoff_pct": 101}, {"window": 0}, {"window": True}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                evaluate(rows, **options)
        for empty in ([], [event]):
            with self.assertRaises(ValueError):
                compute(empty)
