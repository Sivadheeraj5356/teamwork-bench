"""Hanson's Logarithmic Market Scoring Rule (LMSR) for a binary market: pure stdlib math.

Money crossing `AtomicLedger` is expressed in exact micro-credits (1e-6 credit) derived from
a single quantized potential `cost_micros(q_yes, q_no, b)`. Because every trade charges the
exact potential difference `cost_micros(q_new) - cost_micros(q_old)`:
  * Every closed round trip (including split buys/sales) telescopes to exactly 0 micro-credits.
  * For any book (q_yes, q_no), `cost_micros(q_yes, q_no, b) >= max(q_yes, q_no) * MICROS`,
    so a vault seeded at `cost_micros(0, 0, b)` is provably solvent at settlement.
"""
from __future__ import annotations

import math

MICROS = 10**6
SIDES = ("YES", "NO")


def cost(q_yes: float, q_no: float, b: float) -> float:
    """Continuous LMSR potential C(q) = b * ln(exp(q_yes/b) + exp(q_no/b)), overflow-free."""
    return max(q_yes, q_no) + b * math.log1p(math.exp(-abs(q_yes - q_no) / b))


def cost_micros(q_yes: int, q_no: int, b: float) -> int:
    """Once-quantized LMSR potential in micro-credits; differences telescope across any path."""
    premium = b * math.log1p(math.exp(-abs(q_yes - q_no) / b))
    return max(q_yes, q_no) * MICROS + round(MICROS * premium)


def price_yes(q_yes: float, q_no: float, b: float) -> float:
    """Instantaneous YES price exp(q_yes/b) / (exp(q_yes/b) + exp(q_no/b)), overflow-free."""
    odds = math.exp(-abs(q_yes - q_no) / b)
    return (1.0 if q_yes >= q_no else odds) / (1.0 + odds)


def trade_micros(q_yes: int, q_no: int, b: float, side: str, shares: int) -> int:
    """Signed micro-credits the trader pays for `shares` of `side` (negative = refund on sale)."""
    if shares == 0:
        return 0
    new_yes, new_no = (q_yes + shares, q_no) if side == "YES" else (q_yes, q_no + shares)
    return cost_micros(new_yes, new_no, b) - cost_micros(q_yes, q_no, b)


def is_valid_fill(shares: int, paid_micros: int) -> bool:
    """Guard against float-underflow free shares (0 micro) and face-value fills (>= 1 credit/share)."""
    return shares == 0 or (0 < abs(paid_micros) < abs(shares) * MICROS)


def max_affordable(q_yes: int, q_no: int, b: float, side: str, want: int, cash_micros: int) -> int:
    """Largest whole buy in [0, want] within `cash_micros` that passes the precision guard."""
    low, high = 0, want
    while low < high:
        mid = (low + high + 1) // 2
        if trade_micros(q_yes, q_no, b, side, mid) <= cash_micros:
            low = mid
        else:
            high = mid - 1
    while low > 0 and not is_valid_fill(low, trade_micros(q_yes, q_no, b, side, low)):
        low -= 1
    return low


def max_loss_micros(b: float) -> int:
    """Initial vault funding C(0, 0) in micro-credits: exact bound on market-maker loss."""
    return cost_micros(0, 0, b)


def log_score(q_yes: int, q_no: int, b: float, truth: int) -> float:
    """Exact overflow-free log probability assigned to `truth` in {0, 1}."""
    margin = (2 * truth - 1) * (q_yes - q_no) / b
    return min(0.0, margin) - math.log1p(math.exp(-abs(margin)))
