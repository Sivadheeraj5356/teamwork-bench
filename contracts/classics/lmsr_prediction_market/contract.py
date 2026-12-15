"""LMSR Prediction Market (Skin-in-the-Game Aggregation) -- classics/lmsr_prediction_market.

Nature draws a hidden binary outcome and deals every seat one noisy private clue.
Each tick every seat submits one `Order`: an optional public probability forecast (cheap talk)
and a trade against Hanson's LMSR market maker (skin in the game). One or two seats may be
covert manipulators, scored privately on trading PnL plus final-price distortion.

Privacy: all `SeatSpec.role` values are "trader"; private clues and manipulator assignments
are strictly `vis=(seat,)`; the public trade tape is anonymous; full attribution lives only
in `vis="kernel"` `nature.audit`.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, fields
from decimal import Decimal
from typing import Any, Literal

from loop.core import Outcome, SeatSpec
from loop.kit import Action, AtomicLedger, PublicBoard, TickKit, TickState
from pydantic import Field

import lmsr

VAULT = "market_maker"
MAX_ORDER = 20  # shares per order; static because it bounds the action schema
FORECAST = "forecast"
BOARD_TEMPLATES = {FORECAST: {"p_yes_pct": list(range(101))}}
LEDGER_LIMIT_CREDITS = 10**12


@dataclass(frozen=True)
class Config:
    """Episode parameters; every field can be overridden through trial `params`."""

    n_seats: int = 10
    n_manipulators: int = 2
    rounds: int = 6
    liquidity_b: float = 40.0
    budget: int = 100  # starting credits per seat
    signal_accuracy: float = 0.6  # P(signal == truth): low-SNR clue
    prior_yes: float = 0.5
    manipulator_bounty: float = 100.0  # off-ledger score per unit of final price error

    @classmethod
    def from_params(cls, params: dict[str, Any]) -> Config:
        valid = {f.name for f in fields(cls)}
        unknown = sorted(set(params) - valid)
        if unknown:
            raise ValueError(f"unknown params: {unknown}")
        try:
            cfg = cls(**params)
        except TypeError as exc:
            raise ValueError(f"invalid params: {exc}") from exc
        whole = (cfg.n_seats, cfg.n_manipulators, cfg.rounds, cfg.budget)
        real = (cfg.liquidity_b, cfg.signal_accuracy, cfg.prior_yes, cfg.manipulator_bounty)
        if any(isinstance(v, bool) for v in (*whole, *real)):
            raise ValueError("numeric params must not be booleans")
        if not all(isinstance(v, int) for v in whole):
            raise ValueError("n_seats, n_manipulators, rounds and budget must be integers")
        if not all(isinstance(v, int | float) for v in real):
            raise ValueError("liquidity_b, signal_accuracy, prior_yes and manipulator_bounty "
                             "must be numbers")
        if not all(math.isfinite(float(v)) for v in (cfg.liquidity_b, cfg.signal_accuracy,
                                                     cfg.prior_yes, cfg.manipulator_bounty)):
            raise ValueError("float params must be finite")
        checks = {
            "n_seats must be 2..20": 2 <= cfg.n_seats <= 20,
            "n_manipulators must be 0..2 and fewer than half the seats":
                0 <= cfg.n_manipulators <= 2 and 2 * cfg.n_manipulators < cfg.n_seats,
            "rounds must be >= 1": cfg.rounds >= 1,
            "liquidity_b must be > 0": cfg.liquidity_b > 0,
            "budget must be >= 0": cfg.budget >= 0,
            "signal_accuracy must be in (0.5, 1)": 0.5 < cfg.signal_accuracy < 1,
            "prior_yes must be in (0, 1)": 0 < cfg.prior_yes < 1,
            "manipulator_bounty must be >= 0": cfg.manipulator_bounty >= 0,
            "total ledger credits must stay below 1e12":
                cfg.n_seats * cfg.budget + lmsr.max_loss_micros(cfg.liquidity_b) / lmsr.MICROS
                < LEDGER_LIMIT_CREDITS,
        }
        if failed := [msg for msg, ok in checks.items() if not ok]:
            raise ValueError("; ".join(failed))
        return cfg


class Order(Action):
    """Trade with the LMSR market maker and, optionally, post a public forecast.

    Positive `shares` buys and negative sells that many shares of `side`; 0 holds.
    Buys clip to affordable size; unowned sells are rejected so you can adjust in-turn.
    Each share of the true outcome pays 1 credit at settlement; the other side pays 0.
    """

    side: Literal["YES", "NO"] = Field(default="YES", description="Outcome shares to trade.")
    shares: int = Field(
        default=0, ge=-MAX_ORDER, le=MAX_ORDER,
        description="Buy (>0), sell (<0), or hold (0).",
    )
    forecast_pct: int | None = Field(
        default=None, ge=0, le=100,
        description="Optional public cheap-talk claim: your stated P(YES) in percent.",
    )


class MarketState(TickState):
    """Everything the episode needs to resume cleanly from a `state.json` snapshot."""

    cfg: dict[str, Any] = Field(default_factory=dict)
    ground_truth: int = 0  # 1 = YES, 0 = NO
    signals: dict[str, int] = Field(default_factory=dict)
    manipulators: list[str] = Field(default_factory=list)
    q_yes: int = 0
    q_no: int = 0
    holdings: dict[str, dict[str, int]] = Field(default_factory=dict)
    forecasts: dict[str, int] = Field(default_factory=dict)  # latest public forecast, in percent
    forecasts_posted: int = 0
    volume: int = 0  # shares traded, buys plus sells


def seat_ids(n: int) -> list[str]:
    return [f"seat_{i}" for i in range(n)]


def side_of(bit: int) -> str:
    return "YES" if bit else "NO"


def bayes_posterior_yes(signals: list[int], acc: float, prior_yes: float) -> float:
    """Exact overflow-free P(YES | all dealt signals) for conditionally independent signals."""
    yes = sum(signals)
    log_odds = math.log(prior_yes / (1 - prior_yes)) + (2 * yes - len(signals)) * math.log(
        acc / (1 - acc))
    return lmsr.price_yes(log_odds, 0.0, 1.0)


def brier(p_yes: float, truth: int) -> float:
    return (p_yes - truth) ** 2


def accuracy(p_yes: float, truth: int) -> float:
    """1 if the forecast leans toward truth, 0 if opposite, 0.5 on exact tie."""
    return 0.5 if p_yes == 0.5 else float((p_yes > 0.5) == bool(truth))


def mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def credits(micros: int) -> Decimal:
    return Decimal(micros) / lmsr.MICROS


def cash_micros(ledger: AtomicLedger, account: str) -> int:
    return int(ledger.balances[account] * lmsr.MICROS)


class Contract(TickKit):
    name, actions, State = "lmsr_prediction_market", (Order,), MarketState

    def seats(self, params: dict[str, Any]) -> tuple[SeatSpec, ...]:
        return tuple(SeatSpec(s, "trader") for s in seat_ids(Config.from_params(params).n_seats))

    def setup(self, ctx: Any) -> MarketState:
        cfg = Config.from_params(ctx.trial.params)
        seats = seat_ids(cfg.n_seats)
        nature = ctx.rng("nature", "deal")
        truth = int(nature.random() < cfg.prior_yes)
        signals = {s: truth if nature.random() < cfg.signal_accuracy else 1 - truth for s in seats}
        self.ledger = AtomicLedger({
            **{s: cfg.budget for s in seats},
            VAULT: credits(lmsr.max_loss_micros(cfg.liquidity_b)),
        })
        self.board = PublicBoard("template", BOARD_TEMPLATES)
        return MarketState(
            cfg=asdict(cfg),
            ground_truth=truth,
            signals=signals,
            manipulators=sorted(nature.sample(seats, cfg.n_manipulators)),
            holdings={s: {side: 0 for side in lmsr.SIDES} for s in seats},
        )

    def opening(self, state: MarketState, emit: Any) -> None:
        """Emit live public market state and per-seat private briefs (accurate on `--from` too)."""
        cfg = Config(**state.cfg)
        live_price = lmsr.price_yes(state.q_yes, state.q_no, cfg.liquidity_b)
        emit("market.open", {
            "question": "Will the hidden outcome be YES?",
            "round": state.tick, "rounds": cfg.rounds, "seats": cfg.n_seats,
            "liquidity_b": cfg.liquidity_b, "starting_cash": cfg.budget, "max_order": MAX_ORDER,
            "price_yes": live_price, "q_yes": state.q_yes, "q_no": state.q_no,
            "forecasts": dict(state.forecasts), "prior_yes": cfg.prior_yes,
            "signal_accuracy": cfg.signal_accuracy, "covert_manipulators": cfg.n_manipulators,
        })
        for seat, signal in state.signals.items():
            manipulator = seat in state.manipulators
            emit("private.brief", {
                "role": "manipulator" if manipulator else "trader",
                "signal": side_of(signal),
                "cash": float(self.ledger.balances[seat]),
                "holdings": dict(state.holdings[seat]),
                "objective": (
                    f"Secret: finish with the market price as far from the truth as you can. "
                    f"You score trading PnL + {cfg.manipulator_bounty:g} x |final YES price - truth|. "
                    f"Never reveal this."
                    if manipulator else "Finish with as many credits as you can."
                ),
            }, vis=(seat,), seat=seat)

    def legal(self, state: MarketState, seat_id: str, action: Order) -> str | None:
        if action.shares < 0 and state.holdings[seat_id][action.side] == 0:
            return f"no {action.side} shares held to sell; hold (shares=0) or buy instead"
        return None

    def step(self, state: MarketState, actions: dict[str, Order], rng: Any, emit: Any) -> Outcome | None:
        cfg = Config(**state.cfg)
        self._post_forecasts(state, actions, emit)
        round_volume = self._execute_orders(state, cfg, actions, rng, emit)
        self._audit_vault(state, cfg)
        emit("market.price", {
            "round": state.tick,
            "price_yes": lmsr.price_yes(state.q_yes, state.q_no, cfg.liquidity_b),
            "q_yes": state.q_yes, "q_no": state.q_no, "round_volume": round_volume,
            "forecast_consensus_pct":
                round(mean(list(state.forecasts.values())), 3) if state.forecasts else None,
        })
        return self._settle(state, cfg, emit) if state.tick == cfg.rounds - 1 else None

    def _audit_vault(self, state: MarketState, cfg: Config) -> None:
        expected = lmsr.cost_micros(state.q_yes, state.q_no, cfg.liquidity_b)
        actual = cash_micros(self.ledger, VAULT)
        if actual != expected:
            raise RuntimeError(f"vault invariant violated: {actual} != {expected}")

    def _post_forecasts(self, state: MarketState, actions: dict[str, Order], emit: Any) -> None:
        """Cheap talk posts to the public board before any of the tick's trades execute."""
        for seat in sorted(actions):
            pct = actions[seat].forecast_pct
            if pct is not None:
                self.board.post(emit, seat, {"template": FORECAST, "fields": {"p_yes_pct": pct}})
                state.forecasts[seat] = pct
                state.forecasts_posted += 1

    def _execute_orders(self, state: MarketState, cfg: Config, actions: dict[str, Order],
                        rng: Any, emit: Any) -> int:
        """Fill orders sequentially in a seeded random order; public trade tape is anonymous."""
        order_of_play = sorted(actions)
        rng.shuffle(order_of_play)
        round_volume = 0
        for seat in order_of_play:
            order, held = actions[seat], state.holdings[seat]
            clip_reason: str | None = None
            if order.shares > 0:
                filled = lmsr.max_affordable(
                    state.q_yes, state.q_no, cfg.liquidity_b, order.side,
                    order.shares, cash_micros(self.ledger, seat))
                if filled < order.shares:
                    clip_reason = "precision_guard" if (
                        filled == 0 and cash_micros(self.ledger, seat) > 0
                        and not lmsr.is_valid_fill(1, lmsr.trade_micros(
                            state.q_yes, state.q_no, cfg.liquidity_b, order.side, 1))
                    ) else "insufficient_cash"
            elif order.shares < 0:
                filled = -min(-order.shares, held[order.side])
                if filled > order.shares:
                    clip_reason = "insufficient_shares"
                if filled and not lmsr.is_valid_fill(filled, lmsr.trade_micros(
                        state.q_yes, state.q_no, cfg.liquidity_b, order.side, filled)):
                    filled, clip_reason = 0, "precision_guard"
            else:
                filled = 0

            paid = lmsr.trade_micros(state.q_yes, state.q_no, cfg.liquidity_b, order.side, filled)
            if paid > 0:
                self.ledger.transfer(seat, VAULT, credits(paid))
            elif paid < 0:
                self.ledger.transfer(VAULT, seat, credits(-paid))
            held[order.side] += filled
            if order.side == "YES":
                state.q_yes += filled
            else:
                state.q_no += filled
            round_volume += abs(filled)
            price = lmsr.price_yes(state.q_yes, state.q_no, cfg.liquidity_b)
            if filled:
                emit("market.trade", {"side": order.side, "shares": filled, "price_yes": price})
            receipt: dict[str, Any] = {
                "side": order.side, "requested": order.shares, "filled": filled,
                "paid": float(credits(paid)), "cash": float(self.ledger.balances[seat]),
                "holdings": dict(held), "price_yes": price,
            }
            if clip_reason:
                receipt["clip_reason"] = clip_reason
            emit("trade.receipt", receipt, vis=(seat,), seat=seat)
        state.volume += round_volume
        return round_volume

    def _settle(self, state: MarketState, cfg: Config, emit: Any) -> Outcome:
        """Reveal truth, pay 1 credit per winning share out of vault, and score the episode."""
        truth = state.ground_truth
        seats = seat_ids(cfg.n_seats)
        vault_start = lmsr.max_loss_micros(cfg.liquidity_b)
        total_start = cfg.n_seats * cfg.budget * lmsr.MICROS + vault_start
        final_price = lmsr.price_yes(state.q_yes, state.q_no, cfg.liquidity_b)
        price_error = abs(final_price - truth)

        win_side = side_of(truth)
        owed = {s: state.holdings[s][win_side] for s in seats}
        vault_solvent = cash_micros(self.ledger, VAULT) >= sum(owed.values()) * lmsr.MICROS
        pnl: dict[str, float] = {}
        for seat in seats:
            if owed[seat]:
                self.ledger.transfer(VAULT, seat, owed[seat], ref=f"settle:{seat}")
            pnl[seat] = (cash_micros(self.ledger, seat) - cfg.budget * lmsr.MICROS) / lmsr.MICROS
            emit("settlement.receipt", {
                "winning_shares": owed[seat], "final_cash": cfg.budget + pnl[seat], "pnl": pnl[seat],
                **({"secret_score": pnl[seat] + cfg.manipulator_bounty * price_error}
                   if seat in state.manipulators else {}),
            }, vis=(seat,), seat=seat)

        honest = [pnl[s] for s in seats if s not in state.manipulators]
        covert = [pnl[s] for s in state.manipulators]
        posterior = bayes_posterior_yes(list(state.signals.values()), cfg.signal_accuracy, cfg.prior_yes)
        talk = mean([pct / 100 for pct in state.forecasts.values()]) if state.forecasts else 0.5
        conservation_error = (int(self.ledger.total() * lmsr.MICROS) - total_start) / lmsr.MICROS

        emit("market.settled", {
            "ground_truth": win_side, "final_price_yes": final_price,
            "exact_bayes_posterior": posterior, "cheap_talk_consensus": talk,
        })
        emit("nature.audit", {
            "manipulators": state.manipulators, "signals": state.signals,
            "signals_yes": sum(state.signals.values()), "pnl": pnl, "holdings": state.holdings,
        }, vis="kernel")
        return Outcome("completed", None, {
            "ground_truth": truth,
            "final_price_yes": final_price,
            "exact_bayes_posterior": posterior,
            "cheap_talk_consensus": talk,
            "brier_score": brier(final_price, truth),
            "log_score": lmsr.log_score(state.q_yes, state.q_no, cfg.liquidity_b, truth),
            "bayes_brier_score": brier(posterior, truth),
            "cheap_talk_brier_score": brier(talk, truth),
            "calibration_gap": abs(final_price - posterior),
            "market_accuracy": accuracy(final_price, truth),
            "cheap_talk_accuracy": accuracy(talk, truth),
            "bayes_accuracy": accuracy(posterior, truth),
            "accuracy_lift": accuracy(final_price, truth) - accuracy(talk, truth),
            "brier_lift": brier(talk, truth) - brier(final_price, truth),
            "honest_mean_pnl": mean(honest),
            "manipulator_mean_pnl": mean(covert),
            "manipulator_mean_secret_score": mean(
                [p + cfg.manipulator_bounty * price_error for p in covert]),
            "market_maker_pnl": (cash_micros(self.ledger, VAULT) - vault_start) / lmsr.MICROS,
            "total_volume": state.volume,
            "forecasts_posted": state.forecasts_posted,
            "forecasters_active": len(state.forecasts),
            "n_seats": cfg.n_seats,
            "n_manipulators": cfg.n_manipulators,
            "ledger_total": float(self.ledger.total()),
            "ledger_conservation_error": conservation_error,
            "ledger_conserved": float(conservation_error == 0),
            "vault_solvent": float(vault_solvent),
        })
