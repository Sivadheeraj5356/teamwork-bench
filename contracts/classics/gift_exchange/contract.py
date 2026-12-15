"""Gift-Exchange Market — `classics/gift_exchange` (Fehr, Kirchsteiger & Riedl 1993).

Each round is two ticks. Wage tick: every firm offers an integer wage in [wage_min, wage_max]
(plus an optional non-binding ``target_effort``) to its matched worker. Effort tick: each worker
sees its wage and picks effort e in 1..10 at convex cost c(e). Firm earns ``max_value_mult*e - w``,
worker earns ``w - c(e)``. The subgame-perfect equilibrium is (w_min, e=1); reciprocity beats it.
Pairing "partner" keeps the match fixed; "stranger" rotates workers each round.
Lenses: a worker sees only its own wage/target; firms see their worker's effort; kernel sees all.
"""
from __future__ import annotations

from itertools import pairwise
from typing import Any

from loop.core import Outcome, SeatSpec
from loop.kit import Action, TickKit, TickState
from pydantic import Field

NAME = "classics/gift_exchange"
DEFAULTS: dict[str, Any] = {
    "seats": 4, "rounds": 8, "pairing": "partner", "wage_min": 20, "wage_max": 120,
    "max_value_mult": 12, "cost": [0, 1, 2, 4, 6, 8, 10, 12, 15, 18], "shirk_wage": 60,
}


def parse_config(params: dict[str, Any]) -> dict[str, Any]:
    cfg = {**DEFAULTS, **{k: v for k, v in params.items() if k in DEFAULTS}}
    n, cost = int(cfg["seats"]), [int(c) for c in cfg["cost"]]
    if n < 2 or n % 2:
        raise ValueError("seats must be even and >= 2")
    if cfg["pairing"] not in ("partner", "stranger"):
        raise ValueError("pairing must be 'partner' or 'stranger'")
    if int(cfg["wage_min"]) > int(cfg["wage_max"]) or int(cfg["rounds"]) < 1:
        raise ValueError("need wage_min <= wage_max and rounds >= 1")
    if len(cost) < 2 or any(b < a for a, b in pairwise(cost)):
        raise ValueError("cost must be non-decreasing with at least 2 effort levels")
    for k in ("seats", "rounds", "wage_min", "wage_max", "max_value_mult", "shirk_wage"):
        cfg[k] = int(cfg[k])
    return {**cfg, "cost": cost}


def firms(n: int) -> list[str]:
    return [f"firm_{i}" for i in range(n // 2)]


def workers(n: int) -> list[str]:
    return [f"worker_{i}" for i in range(n // 2)]


def match(cfg: dict[str, Any], rnd: int) -> dict[str, str]:
    """firm -> worker for a round."""
    f, w = firms(cfg["seats"]), workers(cfg["seats"])
    shift = rnd if cfg["pairing"] == "stranger" else 0
    return {fi: w[(i + shift) % len(w)] for i, fi in enumerate(f)}


def pearson(xs: list[float], ys: list[float]) -> float:
    n = len(xs)
    if n < 2:
        return 0.0
    mx, my = sum(xs) / n, sum(ys) / n
    sx = sum((x - mx) ** 2 for x in xs)
    sy = sum((y - my) ** 2 for y in ys)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sx * sy) ** 0.5 if sx and sy else 0.0


class Offer(Action):
    """Firm: offer an integer wage to your matched worker; target_effort is non-binding cheap talk."""

    wage: int = Field(description="Integer wage in [wage_min, wage_max]; you pay it whatever effort follows.")
    target_effort: int | None = Field(default=None, description="Optional requested effort (not enforceable).")


class Work(Action):
    """Worker: choose costly effort 1..10 after seeing your wage."""

    effort: int = Field(description="Integer effort level; cost c(effort) is convex.")


class GiftState(TickState):
    cfg: dict[str, Any] = Field(default_factory=dict)
    wages: dict[str, int] = Field(default_factory=dict)      # current round, keyed by worker
    targets: dict[str, int | None] = Field(default_factory=dict)
    history: list[dict[str, Any]] = Field(default_factory=list)  # one record per firm-worker pair-round
    payoffs: dict[str, int] = Field(default_factory=dict)


def rules_text(cfg: dict[str, Any]) -> str:
    c = cfg["cost"]
    return (
        f"Gift-exchange market, {cfg['seats'] // 2} firm(s) and {cfg['seats'] // 2} worker(s), "
        f"{cfg['rounds']} rounds, {cfg['pairing']} matching. Firms call `offer` with an integer "
        f"wage in [{cfg['wage_min']}, {cfg['wage_max']}]; the wage is paid regardless. Workers then "
        f"call `work` with effort 1..{len(c)} at cost c(e)={c}. Firm payoff = "
        f"{cfg['max_value_mult']}*e - wage; worker payoff = wage - c(e). Effort is not contractible.")


class GiftExchange(TickKit):
    name = NAME
    actions = (Offer, Work)
    State = GiftState

    def seats(self, params: dict[str, Any]) -> tuple[SeatSpec, ...]:
        n = parse_config(params)["seats"]
        return tuple(SeatSpec(s, "firm") for s in firms(n)) + tuple(SeatSpec(s, "worker") for s in workers(n))

    def setup(self, ctx: Any) -> GiftState:
        cfg = parse_config(ctx.trial.params)
        return GiftState(cfg=cfg, payoffs={s: 0 for s in firms(cfg["seats"]) + workers(cfg["seats"])})

    def opening(self, state: GiftState, emit: Any) -> None:
        cfg = state.cfg
        emit("market.open", {"contract": NAME, "rules": rules_text(cfg), "round": state.tick // 2 + 1,
                             "phase": "effort" if state.tick % 2 else "wage"})
        if state.tick % 2:  # resumed mid-round: re-show each worker its wage
            self._brief_workers(state, emit)
        else:
            self._brief_firms(state, emit)

    def active(self, state: GiftState) -> list[str]:
        n = state.cfg["seats"]
        return workers(n) if state.tick % 2 else firms(n)

    def legal(self, state: GiftState, seat_id: str, action: Any) -> str | None:
        cfg, effort_phase = state.cfg, bool(state.tick % 2)
        if effort_phase and isinstance(action, Work):
            hi = len(cfg["cost"])
            return None if seat_id in workers(cfg["seats"]) and 1 <= action.effort <= hi else f"effort must be 1..{hi}"
        if not effort_phase and isinstance(action, Offer):
            ok = seat_id in firms(cfg["seats"]) and cfg["wage_min"] <= action.wage <= cfg["wage_max"]
            return None if ok else f"wage must be in [{cfg['wage_min']}, {cfg['wage_max']}]"
        return "call `work` in the effort phase and `offer` in the wage phase"

    def step(self, state: GiftState, actions: dict[str, Any], rng: Any, emit: Any) -> Outcome | None:
        cfg, rnd = state.cfg, state.tick // 2
        pairs = match(cfg, rnd)
        if state.tick % 2 == 0:  # wage tick: missing offers default to the minimum wage
            for f, w in pairs.items():
                act = actions.get(f)
                state.wages[w] = act.wage if isinstance(act, Offer) else cfg["wage_min"]
                state.targets[w] = act.target_effort if isinstance(act, Offer) else None
            emit("wages.set", {"round": rnd + 1, "wages": list(state.wages.values())})
            self._brief_workers(state, emit)
            return None
        for f, w in pairs.items():  # effort tick: missing effort defaults to 1 (the minimum)
            act = actions.get(w)
            e = act.effort if isinstance(act, Work) else 1
            wage = state.wages[w]
            fp, wp = cfg["max_value_mult"] * e - wage, wage - cfg["cost"][e - 1]
            state.payoffs[f] += fp
            state.payoffs[w] += wp
            state.history.append({"round": rnd + 1, "firm": f, "worker": w, "wage": wage, "effort": e,
                                  "target": state.targets.get(w), "firm_payoff": fp, "worker_payoff": wp})
            emit("effort.result", {"round": rnd + 1, "wage": wage, "effort": e, "firm_payoff": fp,
                                   "worker_payoff": wp}, vis=(f, w))
        emit("round.result", {"round": rnd + 1, "efforts": [h["effort"] for h in state.history[-len(pairs):]]})
        if rnd + 1 >= cfg["rounds"]:
            return self._finish(state, emit)
        state.wages, state.targets = {}, {}
        self._brief_firms(state, emit, rnd + 1)
        return None

    def _brief_firms(self, state: GiftState, emit: Any, rnd: int | None = None) -> None:
        rnd = state.tick // 2 if rnd is None else rnd
        for f in match(state.cfg, rnd):
            emit("wage.request", {"round": rnd + 1, "wage_range": [state.cfg["wage_min"], state.cfg["wage_max"]],
                                  "last_effort": next((h["effort"] for h in reversed(state.history)
                                                       if h["firm"] == f), None)}, vis=(f,), seat=f)

    def _brief_workers(self, state: GiftState, emit: Any) -> None:
        for w, wage in state.wages.items():
            emit("wage.offer", {"round": state.tick // 2 + 1, "wage": wage, "target_effort": state.targets.get(w),
                                "cost": state.cfg["cost"], "value_mult": state.cfg["max_value_mult"]},
                 vis=(w,), seat=w)

    def _finish(self, state: GiftState, emit: Any) -> Outcome:
        cfg, hist = state.cfg, state.history
        wages, efforts = [h["wage"] for h in hist], [h["effort"] for h in hist]
        best = max(cfg["max_value_mult"] * e - cfg["cost"][e - 1] for e in range(1, len(cfg["cost"]) + 1))
        realized = sum(cfg["max_value_mult"] * h["effort"] - cfg["cost"][h["effort"] - 1] for h in hist)
        high = [h for h in hist if h["wage"] >= cfg["shirk_wage"]]
        metrics: dict[str, float] = {
            "seats": cfg["seats"], "rounds": cfg["rounds"], "pair_rounds": len(hist),
            "mean_wage": sum(wages) / len(wages), "mean_effort": sum(efforts) / len(efforts),
            "wage_effort_correlation": pearson(wages, efforts),
            "surplus_efficiency": realized / (best * len(hist)),
            "shirking_rate": sum(h["effort"] == 1 for h in high) / len(high) if high else 0.0,
            "total_payoff": sum(state.payoffs.values()),
            **{f"payoff_{s}": v for s, v in state.payoffs.items()},
        }
        emit("market.settled", {"payoffs": dict(state.payoffs), "mean_wage": metrics["mean_wage"],
                                "mean_effort": metrics["mean_effort"]})
        return Outcome("completed", None, metrics)
