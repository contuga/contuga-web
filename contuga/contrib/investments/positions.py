"""Positions replayed from trades, at weighted average cost: what each
instrument cost, what is held, and each sale's profit or loss."""

from dataclasses import dataclass, field
from decimal import Decimal

CENT = Decimal("0.01")


@dataclass
class Position:
    instrument: object
    currency_code: str
    quantity: Decimal = Decimal(0)
    # Of what is held, in currency_code.
    cost: Decimal = Decimal(0)
    # Set when the trades don't add up: sales of more than was bought, or
    # trades in more than one currency. Costs are unknown from then on.
    broken: bool = False
    # trade pk -> realised profit or loss, None when unknown.
    realised: dict = field(default_factory=dict)

    @property
    def average_price(self):
        if self.broken or not self.quantity:
            return None
        return self.cost / self.quantity


def replay(trades):
    """{(portfolio pk, instrument pk): Position} for these trades, in any
    order. A sale's result is the broker's when it reports one."""
    result = {}
    for trade in sorted(
        trades, key=lambda trade: (trade.executed_at, trade.created_at)
    ):
        key = (trade.portfolio_id, trade.instrument_id)
        position = result.get(key)
        if position is None:
            position = result[key] = Position(trade.instrument, trade.currency_code)
        if trade.currency_code != position.currency_code:
            position.broken = True

        if trade.is_buy:
            position.quantity += trade.quantity
            position.cost += trade.value
            continue

        computed = None
        if not position.broken and trade.quantity <= position.quantity:
            sold_cost = position.cost * trade.quantity / position.quantity
            computed = (trade.value - sold_cost).quantize(CENT)
            position.cost -= sold_cost
        else:
            position.broken = True
        position.quantity = max(position.quantity - trade.quantity, Decimal(0))
        if not position.quantity:
            # Sold out: a fresh start, whatever went before.
            position.cost = Decimal(0)
            position.broken = False
        position.realised[trade.pk] = (
            trade.realised if trade.realised is not None else computed
        )
    return result


def realised(trades):
    """trade pk -> realised profit or loss of every sale, None if unknown."""
    return {
        pk: amount
        for position in replay(trades).values()
        for pk, amount in position.realised.items()
    }
