"""Replay precomputed 10:00 directions on ordered, synthetic single-stock sessions."""
from dataclasses import asdict, dataclass
from datetime import date

from .account import Account, Costs


@dataclass(frozen=True)
class Bar:
    hhmm: int
    price: int  # open, fen
    volume: int  # shares, only used to simulate fills


@dataclass(frozen=True)
class Session:
    day: date
    lower: int
    upper: int
    close: int
    direction: int
    entry: Bar | None
    exits: tuple[Bar, ...]

    def check(self) -> None:
        if type(self.direction) is not int or self.direction not in (-1, 0, 1):
            raise ValueError("invalid signal")
        if (not all(type(v) is int for v in (self.lower, self.upper, self.close))
                or not 0 < self.lower <= self.close <= self.upper or self.lower == self.upper):
            raise ValueError("invalid trading range or mark")
        previous = 1440
        if self.entry is not None:
            if self.entry.hhmm != 1002:
                raise ValueError("entry must be at 10:02")
            self._validate_bar(self.entry)
        for bar in self.exits:
            self._validate_bar(bar)
            if not previous < bar.hhmm < 1450:
                raise ValueError("exit slots must be unique, ascending and within 14:41–14:49")
            previous = bar.hhmm

    def _validate_bar(self, bar: Bar) -> None:
        if (not all(type(v) is int for v in (bar.price, bar.volume, bar.hhmm))
                or not self.lower <= bar.price <= self.upper or bar.volume < 0):
            raise ValueError("invalid price or volume")


def _attempt(account: Account, session: Session, bar: Bar | None, requested: int,
             costs: Costs, minimum: int, restoring: bool, blocked: list, fills: list) -> Account:
    if bar is None:
        blocked.append("missing")
        return account
    limit = session.upper if requested > 0 else session.lower
    if bar.price == limit:
        blocked.append("limit")
        return account
    cap = (bar.volume // 20) // 100 * 100
    size = abs(requested)
    if restoring and cap < size:
        # Avoid leaving an odd residual smaller than the minimum order.
        size = min(cap, size - minimum)
    if size < minimum or size > cap:
        blocked.append("volume")
        return account
    qty = size if requested > 0 else -size
    if qty > 0 and qty * bar.price + costs.fee(qty, bar.price) > account.cash:
        blocked.append("cash")
        return account
    new = account.fill(qty, bar.price, costs)
    fills.append(dict(day=session.day.isoformat(), hhmm=bar.hhmm, restoring=restoring,
                      quantity=qty, price=bar.price, fee=new.fees-account.fees,
                      cash=new.cash, shares=new.shares, sellable=new.sellable))
    return new


def replay(account: Account, sessions: list[Session], *, costs: Costs = Costs(),
           minimum: int = 100) -> dict:
    """Limit opening to 20% of inventory and 5% of each bar. No new trades on carry days."""
    if (not sessions or account.day != sessions[0].day or account.residual or account.fees
            or account.cash != account.initial_cash or minimum not in (100, 200)):
        raise ValueError("expected clean opening snapshot and matching session")
    days, fills = [], []
    sides = {s: dict(opened=0, restored=0, net_fen=0) for s in ("buy_first", "sell_first")}
    previous = peak = drawdown = 0
    for i, session in enumerate(sessions):
        session.check()
        if i:
            account = account.roll(session.day)
        carry = account.residual
        blocked = []
        if carry:
            blocked.append("carry")
        elif session.direction:
            size = min(account.base // 5, account.sellable) // 100 * 100
            # Legacy reserve: upper-limit notional plus 0.6% and ten yuan.
            reserve = (size * session.upper * 1006 + 999) // 1000 + 1000
            if size < minimum:
                blocked.append("inventory")
            elif account.cash < reserve:
                blocked.append("cash")
            else:
                account = _attempt(account, session, session.entry, session.direction * size,
                                   costs, minimum, False, blocked, fills)
        direction = account.residual
        if direction and not session.exits:
            blocked.append("missing")
        for bar in session.exits:
            if not account.residual:
                break
            account = _attempt(account, session, bar, -account.residual,
                               costs, minimum, True, blocked, fills)
        mark = account.mark(session.close)
        if direction:
            side = sides["buy_first" if direction > 0 else "sell_first"]
            side["net_fen"] += mark.increment - previous
            if not carry:
                side["opened"] += 1
                side["restored"] += int(account.residual == 0)
        peak = max(peak, mark.increment)
        drawdown = min(drawdown, mark.increment - peak)
        previous = mark.increment
        days.append(dict(day=session.day.isoformat(), residual=account.residual,
                         cash=account.cash, shares=account.shares, blocked=blocked, **asdict(mark)))
    count = sum(s["opened"] for s in sides.values())
    restored = sum(s["restored"] for s in sides.values())
    return dict(days=days, fills=fills, sides=sides, net_fen=previous,
                restoration_rate=restored / count if count else None,
                overnight_days=sum(d["residual"] != 0 for d in days), drawdown_fen=drawdown)


def demo() -> dict:
    start = Account.open(date(2020, 1, 2), 1000, 1000, 300000)
    sessions = [
        Session(start.day, 900, 1100, 1090, -1, Bar(1002, 1000, 4000),
                (Bar(1441, 1100, 4000), Bar(1442, 1040, 2000))),
        Session(date(2020, 1, 3), 990, 1190, 1090, 0, None, (Bar(1441, 1090, 2000),)),
    ]
    return replay(start, sessions)
