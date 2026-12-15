"""Immutable single-symbol accounting. All cash and prices are integer fen."""
from dataclasses import astuple, dataclass, replace
from datetime import date


def _natural(value: int) -> bool:
    return type(value) is int and value >= 0


@dataclass(frozen=True)
class Costs:
    """Legacy research scenario. Rates in ppm, minimum per fill in fen."""
    commission_ppm: int = 150
    minimum: int = 500
    transfer_ppm: int = 20
    stamp_ppm: int = 1000
    slip_ppm: int = 1000
    multiplier: int = 1

    def __post_init__(self):
        if not all(map(_natural, astuple(self))):
            raise ValueError("expected non-negative integer costs")

    def fee(self, quantity: int, price: int) -> int:
        if type(quantity) is not int or not quantity or not _natural(price) or not price:
            raise ValueError("expected signed shares and positive fen price")
        value = abs(quantity) * price
        commission = max(self.minimum * 1_000_000, value * self.commission_ppm)
        rate = self.transfer_ppm + self.slip_ppm + (self.stamp_ppm if quantity < 0 else 0)
        return ((commission + value * rate) * self.multiplier + 500_000) // 1_000_000


@dataclass(frozen=True)
class Mark:
    hold: int
    equity: int
    increment: int
    gross: int


@dataclass(frozen=True)
class Account:
    day: date
    base: int
    initial_cash: int
    shares: int
    sellable: int
    cash: int
    fees: int = 0

    def __post_init__(self):
        amounts = (self.base, self.initial_cash, self.shares, self.sellable, self.cash, self.fees)
        if type(self.day) is not date or not all(map(_natural, amounts)):
            raise ValueError("invalid account date or amount")
        if not self.base or self.sellable > self.shares:
            raise ValueError("invalid inventory")

    @classmethod
    def open(cls, day: date, shares: int, sellable: int, cash: int) -> "Account":
        return cls(day, shares, cash, shares, sellable, cash)

    @property
    def residual(self) -> int:
        return self.shares - self.base

    def fill(self, quantity: int, price: int, costs: Costs) -> "Account":
        """Positive quantity buys. Newly purchased shares cannot replenish sellable."""
        fee = costs.fee(quantity, price)
        if -quantity > self.sellable:
            raise ValueError("insufficient sellable shares")
        cash = self.cash - quantity * price - fee
        if cash < 0:
            raise ValueError("insufficient cash")
        return replace(self, shares=self.shares + quantity, cash=cash,
                       sellable=self.sellable + min(quantity, 0), fees=self.fees + fee)

    def roll(self, day: date) -> "Account":
        """Caller supplies the next observed session. No corporate actions or frozen shares."""
        if type(day) is not date or day <= self.day:
            raise ValueError("session must advance")
        return replace(self, day=day, sellable=self.shares)

    def mark(self, price: int) -> Mark:
        if not _natural(price) or not price:
            raise ValueError("missing or invalid mark")
        hold = self.initial_cash + self.base * price
        equity = self.cash + self.shares * price
        return Mark(hold, equity, equity - hold, equity - hold + self.fees)
