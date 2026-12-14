from datetime import date
import unittest

from quantlab.account import Account, Costs
from quantlab.t0 import Bar, Session, replay

D = date(2020, 1, 2)
E = date(2020, 1, 3)


def day(direction=1, entry=Bar(1002, 1000, 4000), exits=(Bar(1441, 1050, 4000),),
        close=1050, date_=D):
    return Session(date_, 900, 1100, close, direction, entry, exits)


def account(cash=300000, sellable=1000):
    return Account.open(D, 1000, sellable, cash)


class T0Tests(unittest.TestCase):
    def test_old_entry_size_and_net(self):
        out = replay(account(), [day()])
        self.assertEqual([f["quantity"] for f in out["fills"]], [200, -200])
        self.assertEqual(out["net_fen"], 8372)
        self.assertEqual(out["restoration_rate"], 1)
        self.assertEqual(out["days"][0]["gross"], 10000)
        self.assertEqual(out["sides"]["buy_first"]["net_fen"], 8372)

    def test_forbidden_entries(self):
        for acc, session, reason in [
            (account(sellable=0), day(), "inventory"), (account(cash=0), day(-1), "cash"),
            (account(), day(entry=None), "missing"),
            (account(), day(entry=Bar(1002, 1100, 4000)), "limit"),
            (account(), day(-1, Bar(1002, 900, 4000)), "limit"),
            (account(), day(entry=Bar(1002, 1010, 3999)), "volume"),
        ]:
            result = replay(acc, [session])
            self.assertEqual(result["fills"], [])
            self.assertIn(reason, result["days"][0]["blocked"])
            self.assertIsNone(result["restoration_rate"])

    def test_partial_and_overnight(self):
        blocked = day(-1, exits=(Bar(1441, 1100, 4000), Bar(1442, 1040, 2000),
                                 Bar(1443, 1090, 1999)), close=1090)
        next_day = day(1, exits=(Bar(1441, 1090, 2000),), date_=E)
        out = replay(account(), [blocked, next_day], costs=Costs(multiplier=0))
        self.assertEqual([f["quantity"] for f in out["fills"]], [-200, 100, 100])
        self.assertEqual([d["residual"] for d in out["days"]], [-100, 0])
        self.assertEqual(out["net_fen"], -13000)
        self.assertEqual(out["sides"]["sell_first"]["net_fen"], -13000)
        self.assertEqual(out["restoration_rate"], 0)
        self.assertEqual(out["overnight_days"], 1)
        self.assertIn("carry", out["days"][1]["blocked"])

    def test_missing_exit_and_cash_shortfall(self):
        failed = day(1, exits=())
        out = replay(account(), [failed])
        self.assertIn("missing", out["days"][0]["blocked"])
        self.assertEqual(out["days"][0]["residual"], 200)
        self.assertEqual(len(out["fills"]), 1)
        self.assertEqual(out["net_fen"], 9296)
        self.assertEqual(out["restoration_rate"], 0)
        self.assertEqual(replay(account(cash=220000), [day()])["fills"], [])

    def test_invalid_session_or_order(self):
        for sessions in ([day(), day()], [day(entry=Bar(1000, 1000, 4000))],
                         [day(exits=(Bar(1450, 1000, 4000),))],
                         [day(exits=(Bar(1441, 1000, 3000),) * 2)],
                         [day(close=None)], [day(date_=E)], []):
            with self.assertRaises(ValueError):
                replay(account(), sessions)
