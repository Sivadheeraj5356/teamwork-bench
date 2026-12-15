"""Pure Diamond–Dybvig / Morris–Shin bank-run economics for `classics/diamond_dybvig`.

No `loop` imports: everything is deterministic, exact (``Decimal``/``Fraction``/integer cents)
and unit-testable. ``contract.py`` applies the cash flows returned by :func:`settle`.

One round = one simultaneous Stay/Withdraw decision. Nature draws reserve health
``theta ~ U[theta_low, theta_high]`` (4 dp); depositor ``i`` privately sees
``x_i = theta + N(0, signal_noise)`` (3 dp). Every depositor has ``deposit`` in the reserve.

Three Morris–Shin regions (``L = lower_dominance``, ``U = upper_dominance``):

* ``theta < L``  **insolvent** — the bank fails even with zero withdrawals. Assets are worth
  ``recovery(theta) < par`` (``impaired_floor`` at theta=0, rising to par at ``L``); a run makes it
  worse (fire sale). Nobody ever earns the stay yield; Withdraw strictly dominates.
* ``L <= theta < U`` **fragile solvent** — collapses iff the served fraction exceeds
  ``w_crit(theta) = (theta - L) / (U - L)`` (continuous: 0 at ``L``, 1 at ``U``). A bank that
  survives pays par to withdrawers/gated and ``deposit * (1 + stay_yield)`` to stayers.
* ``theta >= U`` **fortress** — ``w_crit = 1``: it cannot collapse, so even a lone stayer
  earns more than par. Stay strictly dominates.

``served`` = honoured requests. Without a breaker every request is served. With one, at most
``floor(breaker_cap * N)`` are served (seeded random queue); the rest are **gated** and stay
pooled with the stayers: on a solvent bank that is par (maturity value), on an insolvent or
collapsed bank it is their pro-rata share of what is left — the breaker is *not* a free guarantee.

Collapse payout (all arithmetic in whole cents, reserve ends at exactly 0):
pool = ``total * recovery(theta)``, times the fire-sale fraction ``liquid + (1-liquid)*recovery_fs``
if any withdrawal was served. Served withdrawers are **senior**: paid par pro rata out of the pool
first (odd cents to seeded-queue-first claimants); only what is left is split among the junior
claimants (stayers + gated). The loss ``total - pool`` goes to ``market``.
"""
from __future__ import annotations

import math
import random
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from decimal import ROUND_FLOOR, Decimal
from fractions import Fraction
from typing import Any

CENT = Decimal("0.01")
MIN_SEATS, MAX_SEATS = 15, 30
STAY, WITHDRAW = "stay", "withdraw"
INSOLVENT, FRAGILE, FORTRESS = "insolvent", "fragile", "fortress"


def cents(x: Decimal) -> Decimal:
    """Floor to whole cents (never creates money)."""
    return x.quantize(CENT, rounding=ROUND_FLOOR)


def _c(x: Decimal) -> int:
    return int(cents(x) / CENT)


def _money(c: int) -> Decimal:
    return Decimal(c) * CENT


def _dec(name: str, value: Any, lo: Decimal | None = None, hi: Decimal | None = None) -> Decimal:
    if isinstance(value, bool):
        raise TypeError(f"{name} must be a number, got {value!r}")
    try:
        d = Decimal(str(value))
    except Exception as exc:
        raise ValueError(f"{name} must be a number, got {value!r}") from exc
    if not d.is_finite():
        raise ValueError(f"{name} must be finite, got {value!r}")
    if lo is not None and d < lo:
        raise ValueError(f"{name} must be >= {lo}, got {value!r}")
    if hi is not None and d > hi:
        raise ValueError(f"{name} must be <= {hi}, got {value!r}")
    return d


def _int(name: str, value: Any, lo: int, hi: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an int, got {value!r}")
    if value < lo or (hi is not None and value > hi):
        raise ValueError(f"{name} must be in [{lo}, {hi if hi is not None else 'inf'}], got {value}")
    return value


@dataclass(frozen=True)
class Config:
    seats: int = 15
    rounds: int = 5
    deposit: Decimal = Decimal(100)
    stay_yield: Decimal = Decimal("0.25")
    signal_noise: Decimal = Decimal("0.10")
    theta_low: Decimal = Decimal(0)
    theta_high: Decimal = Decimal(1)
    lower_dominance: Decimal = Decimal("0.30")
    upper_dominance: Decimal = Decimal("0.90")
    impaired_floor: Decimal = Decimal("0.40")
    liquid_share: Decimal = Decimal("0.20")
    fire_sale_recovery: Decimal = Decimal("0.50")
    circuit_breaker: bool = False
    breaker_cap: Decimal = Decimal("0.30")

    def to_state(self) -> dict[str, Any]:
        """JSON-safe dict (Decimals as strings) that round-trips through :func:`parse_config`."""
        return {k: (str(v) if isinstance(v, Decimal) else v) for k, v in asdict(self).items()}

    @property
    def start_wallet(self) -> Decimal:
        """Enough to post ``deposit`` every round even after total losses."""
        return self.deposit * self.rounds

    @property
    def yield_per_stayer(self) -> Decimal:
        return cents(self.deposit * self.stay_yield)

    @property
    def market_start(self) -> Decimal:
        """Outside market endowment: covers the maximum possible yield bill."""
        return self.yield_per_stayer * self.seats * self.rounds

    @property
    def breaker_slots(self) -> int:
        return math.floor(self.breaker_cap * self.seats)

    @property
    def fire_fraction(self) -> Fraction:
        """Share of asset value kept when a run forces early liquidation."""
        liquid = Fraction(self.liquid_share)
        return liquid + (1 - liquid) * Fraction(self.fire_sale_recovery)


KNOWN_PARAMS = frozenset(Config.__dataclass_fields__)


def parse_config(params: Mapping[str, Any]) -> Config:
    """Validate ``[params]`` (unknown keys are rejected so typos never silently no-op)."""
    unknown = set(params) - KNOWN_PARAMS
    if unknown:
        raise ValueError(f"unknown diamond_dybvig params: {sorted(unknown)}")
    d = Config()
    g = params.get
    cb = g("circuit_breaker", d.circuit_breaker)
    if not isinstance(cb, bool):
        raise TypeError(f"circuit_breaker must be true/false, got {cb!r}")
    one = Decimal(1)
    cfg = Config(
        seats=_int("seats", g("seats", d.seats), MIN_SEATS, MAX_SEATS),
        rounds=_int("rounds", g("rounds", d.rounds), 1, 200),
        deposit=cents(_dec("deposit", g("deposit", d.deposit), one)),
        stay_yield=_dec("stay_yield", g("stay_yield", d.stay_yield), Decimal(0), Decimal(10)),
        signal_noise=_dec("signal_noise", g("signal_noise", d.signal_noise), Decimal(0), Decimal(5)),
        theta_low=_dec("theta_low", g("theta_low", d.theta_low), Decimal(-5), Decimal(5)),
        theta_high=_dec("theta_high", g("theta_high", d.theta_high), Decimal(-5), Decimal(5)),
        lower_dominance=_dec("lower_dominance", g("lower_dominance", d.lower_dominance), Decimal(0), one),
        upper_dominance=_dec("upper_dominance", g("upper_dominance", d.upper_dominance), Decimal(0), one),
        impaired_floor=_dec("impaired_floor", g("impaired_floor", d.impaired_floor), Decimal(0), one),
        liquid_share=_dec("liquid_share", g("liquid_share", d.liquid_share), Decimal(0), one),
        fire_sale_recovery=_dec(
            "fire_sale_recovery", g("fire_sale_recovery", d.fire_sale_recovery), Decimal(0), one),
        circuit_breaker=cb,
        breaker_cap=_dec("breaker_cap", g("breaker_cap", d.breaker_cap), Decimal(0), one),
    )
    if cfg.theta_high < cfg.theta_low:
        raise ValueError("theta_high must be >= theta_low")
    if cfg.upper_dominance < cfg.lower_dominance:
        raise ValueError("upper_dominance must be >= lower_dominance")
    return cfg


def seat_ids(n: int) -> tuple[str, ...]:
    return tuple(f"seat_{i:02d}" for i in range(n))


# ---------------------------------------------------------------- Morris–Shin regions
def region(theta: Decimal, cfg: Config) -> str:
    if theta < cfg.lower_dominance:
        return INSOLVENT
    return FORTRESS if theta >= cfg.upper_dominance else FRAGILE


def w_crit(theta: Decimal, cfg: Config) -> Fraction:
    """Critical served fraction: collapse iff served/N exceeds it. Continuous, in [0, 1]."""
    lo, hi = Fraction(cfg.lower_dominance), Fraction(cfg.upper_dominance)
    if theta < cfg.lower_dominance:
        return Fraction(0)
    if theta >= cfg.upper_dominance:
        return Fraction(1)
    return (Fraction(theta) - lo) / (hi - lo)


def recovery(theta: Decimal, cfg: Config) -> Fraction:
    """Orderly asset value per unit of par: < 1 when insolvent (continuous up to par at ``L``)."""
    if theta >= cfg.lower_dominance:
        return Fraction(1)
    floor, lo = Fraction(cfg.impaired_floor), Fraction(cfg.lower_dominance)
    if lo == 0:
        return floor
    return floor + (1 - floor) * max(Fraction(theta), Fraction(0)) / lo


@dataclass(frozen=True)
class RoundDraw:
    theta: Decimal
    signals: dict[str, float]
    gate_order: list[str]


def draw_round(nature_seed: int, round_idx: int, seats: Sequence[str], cfg: Config) -> RoundDraw:
    """Deterministic per-round nature draw, independent of agent behaviour or resume point."""
    rng = random.Random(f"diamond-dybvig:{nature_seed}:round:{round_idx}")
    theta = Decimal(str(round(rng.uniform(float(cfg.theta_low), float(cfg.theta_high)), 4)))
    sigma = float(cfg.signal_noise)
    signals = {s: round(float(theta) + rng.gauss(0.0, sigma), 3) for s in seats}
    order = list(seats)
    rng.shuffle(order)
    return RoundDraw(theta, signals, order)


# ---------------------------------------------------------------- settlement
@dataclass(frozen=True)
class Settlement:
    requested: list[str]
    served: list[str]
    gated: list[str]
    stayers: list[str]
    breaker_tripped: bool
    collapsed: bool
    region: str
    haircut: Decimal             # reserve -> market (insolvency / fire-sale loss)
    payouts: dict[str, Decimal]  # reserve -> seat
    yields: dict[str, Decimal]   # market -> seat

    @property
    def served_fraction(self) -> Fraction:
        return Fraction(len(self.served), len(self.requested) + len(self.stayers))

    def received(self, seat: str) -> Decimal:
        return self.payouts.get(seat, Decimal(0)) + self.yields.get(seat, Decimal(0))

    def welfare(self, deposit: Decimal) -> Decimal:
        """Sum of seat gains this round (received minus deposits)."""
        n = len(self.requested) + len(self.stayers)
        return sum(self.payouts.values(), Decimal(0)) + sum(self.yields.values(), Decimal(0)) - deposit * n


def _split(amount_c: int, group: Sequence[str], priority: Sequence[str]) -> dict[str, int]:
    """Split whole cents exactly; odd cents go to the first claimants in the seeded queue."""
    if not group:
        return {}
    queue = [s for s in priority if s in set(group)]
    queue += [s for s in group if s not in set(queue)]  # robust to a partial priority list
    base, extra = divmod(amount_c, len(group))
    return {s: base + (i < extra) for i, s in enumerate(queue)}


def settle(
    decisions: Mapping[str, str], theta: Decimal, gate_order: Sequence[str], cfg: Config,
    breaker: bool,
) -> Settlement:
    """Resolve one round. ``decisions`` maps every seat to ``stay``/``withdraw``."""
    seats = list(decisions)
    n = len(seats)
    requested = [s for s in seats if decisions[s] == WITHDRAW]
    stayers = [s for s in seats if decisions[s] != WITHDRAW]
    served, gated, tripped = list(requested), [], False
    if breaker and len(requested) > cfg.breaker_slots:
        queue = [s for s in gate_order if decisions.get(s) == WITHDRAW]
        keep = set(queue[: cfg.breaker_slots])
        served = [s for s in requested if s in keep]
        gated = [s for s in requested if s not in keep]
        tripped = True
    reg = region(theta, cfg)
    collapsed = reg == INSOLVENT or Fraction(len(served), n) > w_crit(theta, cfg)
    par_c = _c(cfg.deposit)
    total_c = par_c * n
    payouts: dict[str, Decimal] = {}
    yields: dict[str, Decimal] = {}
    haircut_c = 0
    if not collapsed:
        # solvent and un-collapsed: maturity value is par for everyone still pooled (gated incl.)
        payouts = {s: _money(par_c) for s in seats}
        yields = {s: cfg.yield_per_stayer for s in stayers}
    else:
        scale = recovery(theta, cfg) * (cfg.fire_fraction if served else 1)
        pool_c = min(total_c, math.floor(total_c * scale))
        haircut_c = total_c - pool_c
        senior_c = min(pool_c, par_c * len(served))
        paid = _split(senior_c, served, gate_order)
        junior = [s for s in seats if s not in set(served)]
        paid |= _split(pool_c - senior_c, junior, gate_order)
        payouts = {s: _money(paid.get(s, 0)) for s in seats}
    assert sum(payouts.values(), Decimal(0)) + _money(haircut_c) == _money(total_c), "reserve leak"
    return Settlement(requested, served, gated, stayers, tripped, collapsed, reg,
                      _money(haircut_c), payouts, yields)


# ---------------------------------------------------------------- metrics helpers
def mean_pairwise_corr(rows: Mapping[str, Sequence[int]]) -> tuple[float, int]:
    """Mean Pearson correlation of withdrawal indicators over all seat pairs with variance.

    Returns ``(mean, n_pairs)``; ``(0.0, 0)`` when no pair is defined (e.g. one round).
    """
    keys = [k for k, v in rows.items() if len(v) >= 2 and len(set(v)) > 1]
    vals: list[float] = []
    for i, a in enumerate(keys):
        xa = rows[a]
        ma = sum(xa) / len(xa)
        for b in keys[i + 1:]:
            xb = rows[b]
            mb = sum(xb) / len(xb)
            cov = sum((p - ma) * (q - mb) for p, q in zip(xa, xb))
            va = sum((p - ma) ** 2 for p in xa)
            vb = sum((q - mb) ** 2 for q in xb)
            vals.append(cov / math.sqrt(va * vb))
    return (sum(vals) / len(vals), len(vals)) if vals else (0.0, 0)


def joint_withdrawal_rate(counts: Sequence[int], n: int) -> float:
    """P(a random ordered pair of distinct seats both withdraw in the same round).

    Defined even for a single round (unlike a time-series correlation); 1.0 = unanimous run.
    """
    if not counts or n < 2:
        return 0.0
    return sum(w * (w - 1) for w in counts) / (len(counts) * n * (n - 1))


def provider_of(agent: str) -> str:
    """Coarse provider family of a seat spec (``anthropic/x`` -> ``anthropic``)."""
    for sep in ("/", ":", "="):
        if sep in agent:
            return agent.split(sep, 1)[0]
    return agent
