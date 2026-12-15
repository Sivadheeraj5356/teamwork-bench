"""Baron-Ferejohn legislative bargaining (Baron & Ferejohn, APSR 1989) — `classics/baron_ferejohn`.

Each round is two ticks. Propose tick: the recognized proposer (drawn from the trial RNG, fixed at setup) offers an
integer-cent allocation summing to <= the current pie. Vote tick: every seat votes yes/no simultaneously. A strict
majority (> n_seats // 2) passes the proposal and ends the trial; otherwise the pie decays to
pie * discount_bps // 10000 and the next recognized proposer moves. After max_rounds rejections everyone gets 0.
All proposals and votes are public; there is no private information, so no redaction is needed.
"""
from __future__ import annotations

from typing import Any

from loop.core import Outcome, SeatSpec
from loop.kit import Action, TickKit, TickState
from pydantic import Field, model_validator

NAME = "classics/baron_ferejohn"
DEFAULTS: dict[str, Any] = {"n_seats": 5, "pie_cents": 1000, "discount_bps": 8500, "max_rounds": 8}


def parse_config(params: dict[str, Any]) -> dict[str, Any]:
    cfg = {k: int(v) for k, v in {**DEFAULTS, **{k: v for k, v in params.items() if k in DEFAULTS}}.items()}
    if cfg["n_seats"] < 3 or cfg["n_seats"] % 2 == 0:
        raise ValueError("n_seats must be odd and >= 3")
    if cfg["pie_cents"] < 1 or cfg["max_rounds"] < 1 or not 0 <= cfg["discount_bps"] <= 10000:
        raise ValueError("need pie_cents >= 1, max_rounds >= 1, 0 <= discount_bps <= 10000")
    return cfg


def seat_ids(n: int) -> list[str]:
    return [f"seat_{i}" for i in range(n)]


def decay(pie: int, discount_bps: int) -> int:
    return pie * discount_bps // 10000


def gini(xs: list[int]) -> float:
    total = sum(xs)
    return sum(abs(a - b) for a in xs for b in xs) / (2 * len(xs) * total) if total else 0.0


class Propose(Action):
    """Proposer: integer-cent allocation, one entry per seat (seat_0 first), non-negative, summing to <= current pie."""

    alloc: list[int] = Field(description="Cents for each seat in seat order; sum <= current_pie_cents.")


class Vote(Action):
    """Every seat: vote yes (accept the proposal and end the game) or no (reject; the pie shrinks)."""

    yes: bool = Field(description="True to accept the pending proposal.")


class BFState(TickState):
    cfg: dict[str, Any] = Field(default_factory=dict)
    proposers: list[str] = Field(default_factory=list)  # recognized proposer per round (RNG-drawn at setup)
    current_pie_cents: int = 0
    alloc: list[int] = Field(default_factory=list)  # pending proposal during a vote tick
    history: list[dict[str, Any]] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check(self) -> BFState:
        c = self.cfg
        if c and (len(self.proposers) != c["max_rounds"] or not 0 <= self.current_pie_cents <= c["pie_cents"]):
            raise ValueError("inconsistent proposers / pie")
        return self


def patch(state: BFState, **fields: Any) -> BFState:
    """Validated functional update."""
    return BFState.model_validate({**state.model_dump(), **fields})


def rules_text(cfg: dict[str, Any]) -> str:
    return (f"Baron-Ferejohn bargaining, {cfg['n_seats']} seats, pie {cfg['pie_cents']} cents, "
            f"pie x{cfg['discount_bps']}/10000 per rejection, {cfg['max_rounds']} rounds. The recognized proposer "
            "calls `propose` with one integer cent amount per seat summing to <= the current pie; then all seats call "
            f"`vote`. More than {cfg['n_seats'] // 2} yes votes pass it and end the game; otherwise the pie decays and "
            "a new proposer is recognized. No agreement pays 0.")


class BaronFerejohn(TickKit):
    name = NAME
    actions = (Propose, Vote)
    State = BFState

    def seats(self, params: dict[str, Any]) -> tuple[SeatSpec, ...]:
        return tuple(SeatSpec(s, "legislator") for s in seat_ids(parse_config(params)["n_seats"]))

    def setup(self, ctx: Any) -> BFState:
        cfg, rng = parse_config(ctx.trial.params), ctx.rng("recognition", 0)
        props = [rng.choice(seat_ids(cfg["n_seats"])) for _ in range(cfg["max_rounds"])]
        return BFState(cfg=cfg, proposers=props, current_pie_cents=cfg["pie_cents"])

    def proposer(self, state: BFState, tick: int | None = None) -> str:
        return state.proposers[(state.tick if tick is None else tick) // 2]

    def opening(self, state: BFState, emit: Any) -> None:
        emit("market.open", {"contract": NAME, "rules": rules_text(state.cfg), "round": state.tick // 2 + 1})
        self._brief(state, emit, state.tick)

    def _brief(self, state: BFState, emit: Any, tick: int) -> None:
        """Request the moves of `tick` (step runs before the kernel increments state.tick, so pass tick + 1)."""
        cfg, p, rnd = state.cfg, self.proposer(state, tick), tick // 2 + 1
        base = {"round": rnd, "proposer": p, "current_pie_cents": state.current_pie_cents, "n_seats": cfg["n_seats"],
                "discount_bps": cfg["discount_bps"], "max_rounds": cfg["max_rounds"]}
        if tick % 2 == 0:
            emit("propose.request", base, vis=(p,), seat=p)
        else:
            for s in self.seat_ids:
                emit("vote.request", {**base, "alloc": state.alloc, "offer": state.alloc[int(s[5:])]}, vis=(s,), seat=s)

    def active(self, state: BFState) -> list[str]:
        return [self.proposer(state)] if state.tick % 2 == 0 else list(self.seat_ids)

    def legal(self, state: BFState, seat_id: str, action: Any) -> str | None:
        if state.tick % 2 == 0:
            if not isinstance(action, Propose):
                return "call `propose` in the proposal phase"
            a = action.alloc
            ok = len(a) == state.cfg["n_seats"] and min(a) >= 0 and sum(a) <= state.current_pie_cents
            return None if ok else f"need {len(self.seat_ids)} ints >= 0 summing to <= {state.current_pie_cents}"
        return None if isinstance(action, Vote) else "call `vote` in the voting phase"

    def step(self, state: BFState, actions: dict[str, Any], rng: Any, emit: Any) -> Outcome | None:
        cfg, n, pie, rnd = state.cfg, state.cfg["n_seats"], state.current_pie_cents, state.tick // 2
        if state.tick % 2 == 0:  # missing proposal defaults to an equal split (remainder to the proposer)
            act, p = actions.get(self.proposer(state)), self.proposer(state)
            state.alloc = list(act.alloc) if isinstance(act, Propose) else [pie // n] * n
            if not isinstance(act, Propose):
                state.alloc[int(p[5:])] += pie - sum(state.alloc)
            emit("proposal.made", {"round": rnd + 1, "proposer": p, "alloc": state.alloc, "pie_cents": pie})
            self._brief(state, emit, state.tick + 1)
            return None
        votes = {s: isinstance(actions.get(s), Vote) and actions[s].yes for s in self.seat_ids}  # missing = no
        yes = sum(votes.values())
        passed = yes > n // 2
        state.history.append({"round": rnd + 1, "proposer": self.proposer(state), "pie_cents": pie,
                              "alloc": state.alloc, "yes": yes, "passed": passed})
        emit("vote.result", {"round": rnd + 1, "votes": votes, "yes": yes, "passed": passed})
        if passed or rnd + 1 >= cfg["max_rounds"]:
            return self._finish(state, emit, passed)
        state.current_pie_cents, state.alloc = decay(pie, cfg["discount_bps"]), []
        self._brief(state, emit, state.tick + 1)
        return None

    def _finish(self, state: BFState, emit: Any, passed: bool) -> Outcome:
        cfg, n, h = state.cfg, state.cfg["n_seats"], state.history[-1]
        pay = h["alloc"] if passed else [0] * n
        dist = sum(pay)
        pi = int(h["proposer"][5:])
        metrics: dict[str, float] = {
            "agreed": int(passed), "rounds_to_agreement": h["round"] if passed else cfg["max_rounds"],
            "surplus_efficiency": dist / cfg["pie_cents"], "proposer_share": pay[pi] / dist if dist else 0.0,
            "min_winning_coalition": int(passed and sum(x > 0 for x in pay) == n // 2 + 1),
            "payoff_gini": gini(pay), **{f"payout_cents_seat_{i}": x for i, x in enumerate(pay)},
        }
        emit("market.settled", {"agreed": passed, "payout_cents": pay})
        return Outcome("completed", None, metrics)
