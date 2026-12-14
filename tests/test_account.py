from datetime import date
import unittest

from quantlab.account import Account, Costs

DAY = date(2020, 1, 2)
NEXT = date(2020, 1, 3)


class AccountTests(unittest.TestCase):
    def test_forward_sellable_and_cash(self):
        start = Account.open(DAY, 1_000, 200, 300_000)
        opened = start.fill(200, 1_000, Costs())
        self.assertEqual((opened.shares, opened.sellable, opened.cash), (1200, 200, 99296))
        with self.assertRaisesRegex(ValueError, 'sellable'):
            opened.fill(-300, 1_000, Costs())
        closed = opened.fill(-200, 1050, Costs())
        self.assertEqual((closed.shares, closed.cash, closed.sellable), (1000, 308372, 0))
        self.assertEqual(closed.mark(950).increment, 8372)
        self.assertEqual(closed.mark(950).gross, 10000)
        self.assertEqual(closed.mark(950).increment, closed.cash - start.cash)

    def test_short_inventory_survives_close_and_overnight_gap(self):
        start = Account.open(DAY, 1000, 800, 50000)
        sold = start.fill(-200, 1000, Costs())
        self.assertEqual(sold.mark(1100).increment, -20904)
        self.assertEqual(sold.residual, -200)
        next_day = sold.roll(NEXT)
        self.assertEqual((next_day.sellable, next_day.cash), (800, sold.cash))
        self.assertEqual(next_day.mark(1200).increment, -40904)
        closed = next_day.fill(200, 1200, Costs())
        self.assertEqual(closed.residual, 0)
        self.assertEqual(closed.mark(1200).increment, -41649)
        self.assertEqual(closed.mark(1200).hold, 1250000)
        self.assertEqual(closed.mark(1200).equity, closed.cash + 1200000)

    def test_bad_inputs(self):
        entry = Account.open(DAY, 1000, 0, 100000)
        for qty, price in ((100, 1000), (-100, 1000), (0, 5), (100, 0), (True, 10)):
            with self.assertRaises(ValueError):
                entry.fill(qty, price, Costs())
        with self.assertRaises(ValueError):
            entry.roll(DAY)
        with self.assertRaises(ValueError):
            entry.mark(None)
        with self.assertRaises(ValueError):
            Account.open(DAY, 10, 11, 0)
        with self.assertRaises(ValueError):
            Costs(stamp_ppm=-1)

    def test_round_half_up_on_aggregate_and_double_cost(self):
        self.assertEqual(Costs().fee(100, 1000), 602)
        self.assertEqual(Costs().fee(-100, 1000), 702)
        self.assertEqual(Costs(multiplier=2).fee(-100, 1000), 1404)
        self.assertEqual(Costs(multiplier=0).fee(100, 1000), 0)
        half = Costs(commission_ppm=0, minimum=0, transfer_ppm=0, slip_ppm=500)
        self.assertEqual(half.fee(1, 1000), 1)
