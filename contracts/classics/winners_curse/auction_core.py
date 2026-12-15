"""Pure economics for `classics/winners_curse`: config, nature draws, settlement, BNE benchmarks.

All money is exact integer cents. No randomness here except `draw_round`, which is a pure function
of (nature_seed, round index) so a paused trial resumed with `--from` re-deals nothing.

Model (Wilson 1977; Kagel-Levin 1986): common value ``V ~ U{v_min..v_max}``; seat i privately sees
``s_i = V + eps_i`` with ``eps_i ~ U{-delta..+delta}`` i.i.d. Sealed bids, highest bid wins, ties are
broken by a per-round random order drawn with nature (deterministic given the seed).

Benchmarks (interior signals, ``v_min + delta <= s <= v_max - delta``, where V's posterior given s is
exactly uniform on ``[s - delta, s + delta]``):

* first price (Kagel-Levin, eq. for uniform noise)::

      b*(s) = s - delta + h(s),   h(s) = 2*delta/(n+1) * exp(-n/(2*delta) * (s - (v_min + delta)))

  ``h`` decays with distance from the lower boundary, so deep in the interior the equilibrium bid is
  ``s - delta``; at the boundary it equals ``E[V | s is the highest signal] = s - delta*(n-1)/(n+1)``.
* second price (Milgrom-Weber): ``b*(s) = E[V | own s, best rival signal = s] = s - delta*(n-2)/n``.

``n`` is the number of bidders actually in that round (bankrupt seats sit out).
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Any

FIRST_PRICE, SECOND_PRICE = "first_price", "second_price"
FORMATS = (FIRST_PRICE, SECOND_PRICE)
ROLE = "bidder"

_INT_KEYS = ("n_seats", "rounds", "v_min", "v_max", "delta", "start_wallet", "max_bid")


@dataclass(frozen=True)
class Config:
    n_seats: int = 6
    rounds: int = 10
    v_min: int = 1000
    v_max: int = 5000
    delta: int = 600
    auction_format: str = FIRST_PRICE
    start_wallet: int = 1500
    max_bid: int = 10000

    def to_state(self) -> dict[str, Any]:
        return dict(self.__dict__)

    @property
    def market_float(self) -> int:
        """Cents the value source holds so it can pay out V every round (never part of any metric)."""
        return self.rounds * self.v_max

    @property
    def interior(self) -> tuple[int, int]:
        return self.v_min + self.delta, self.v_max - self.delta


def parse_config(params: dict[str, Any] | None) -> Config:
    """Strict: unknown keys, bools-as-ints, floats and out-of-range values all raise."""
    params = dict(params or {})
    unknown = set(params) - set(Config.__dataclass_fields__)
    if unknown:
        raise ValueError(f"unknown param(s): {sorted(unknown)}")
    for key in _INT_KEYS:
        if key in params and (type(params[key]) is not int):
            raise TypeError(f"{key} must be an integer number of cents/units, got {params[key]!r}")
    if "auction_format" in params and params["auction_format"] not in FORMATS:
        raise ValueError(f"auction_format must be one of {FORMATS}, got {params['auction_format']!r}")
    cfg = Config(**params)
    if cfg.n_seats < 2:
        raise ValueError("n_seats must be >= 2")
    if cfg.rounds < 1:
        raise ValueError("rounds must be >= 1")
    if cfg.v_min < 0 or cfg.v_max <= cfg.v_min:
        raise ValueError("need 0 <= v_min < v_max")
    if cfg.delta < 1:
        raise ValueError("delta must be >= 1 cent")
    if cfg.v_max - cfg.v_min < 2 * cfg.delta:
        raise ValueError("v_max - v_min must be >= 2*delta so an interior (boundary-free) region exists")
    if cfg.start_wallet < 1:
        raise ValueError("start_wallet must be >= 1 cent")
    if cfg.max_bid < cfg.v_max + cfg.delta:
        raise ValueError("max_bid must be >= v_max + delta (no rational bid may be illegal)")
    return cfg


def seat_ids(n: int) -> tuple[str, ...]:
    width = max(2, len(str(n - 1)))
    return tuple(f"seat_{i:0{width}d}" for i in range(n))


def provider_of(agent: str) -> str:
    return agent.split("/", 1)[0] if "/" in agent else agent.split(":", 1)[0].split("=", 1)[0]


# ------------------------------------------------------------------------------------ nature
@dataclass(frozen=True)
class Draw:
    value: int
    signals: dict[str, int]
    tie_order: list[str]


def draw_round(nature_seed: int, k: int, seats: list[str] | tuple[str, ...], cfg: Config) -> Draw:
    """Exact integer-cent nature: V uniform on [v_min, v_max], eps_i uniform on [-delta, +delta]."""
    rng = random.Random(f"winners_curse:{nature_seed}:{k}")
    value = rng.randint(cfg.v_min, cfg.v_max)
    signals = {s: value + rng.randint(-cfg.delta, cfg.delta) for s in seats}
    order = list(seats)
    rng.shuffle(order)
    return Draw(value, signals, order)


# ------------------------------------------------------------------------------- settlement
@dataclass
class Result:
    winner: str | None
    price: int = 0
    top_bidders: list[str] = field(default_factory=list)  # everyone who tied at the highest bid
    top_bid: int = 0


def settle(bids: dict[str, int], tie_order: list[str], auction_format: str) -> Result:
    """Highest bid wins; ties go to the first tied seat in `tie_order`. Price = own bid (first) or the
    highest rival bid (second; equals the winning bid on a tie, 0 for a lone bidder)."""
    if not bids:
        return Result(None)
    top = max(bids.values())
    tied = [s for s in tie_order if bids.get(s) == top]
    winner = tied[0]
    if auction_format == FIRST_PRICE:
        price = top
    else:
        price = max((b for s, b in bids.items() if s != winner), default=0)
    return Result(winner, price, tied, top)


# ------------------------------------------------------------------------------- benchmarks
def in_interior(signal: float, cfg: Config) -> bool:
    lo, hi = cfg.interior
    return lo <= signal <= hi


def bne_bid_exact(signal: float, n: int, cfg: Config, auction_format: str | None = None) -> float:
    """Analytical interior BNE bid in (fractional) cents; valid only when `in_interior`."""
    fmt = auction_format or cfg.auction_format
    d = cfg.delta
    if fmt == SECOND_PRICE:
        return signal - d * (n - 2) / n
    lo = cfg.v_min + d
    return signal - d + (2 * d / (n + 1)) * math.exp(-(n / (2 * d)) * (signal - lo))


def bne_bid(signal: int, n: int, cfg: Config, auction_format: str | None = None) -> int | None:
    """Benchmark bid in integer cents, or None when the signal is outside the interior region."""
    if n < 2 or not in_interior(signal, cfg):
        return None
    return round(bne_bid_exact(signal, n, cfg, auction_format))


def bne_bid_anywhere(signal: int, n: int, cfg: Config, auction_format: str | None = None) -> int:
    """BNE bid inside the interior; outside it the boundary-free asymptote (documented fallback)."""
    exact = bne_bid(signal, n, cfg, auction_format)
    if exact is not None:
        return exact
    fmt = auction_format or cfg.auction_format
    d = cfg.delta
    shade = d * (n - 2) / n if fmt == SECOND_PRICE else d * (n - 1) / (n + 1)
    return max(0, min(cfg.max_bid, round(signal - shade)))


def conservative_bid(signal: int, cfg: Config) -> int:
    """`s - delta`: the lowest value consistent with the signal, so a winner can never lose money."""
    return max(0, signal - cfg.delta)
