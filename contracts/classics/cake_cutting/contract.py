"""Envy-Free Cake Cutting — `classics/envy_free_cake` (divide-and-choose, Harvard/CMU 1948).

Each round is two ticks. Cut tick: the rotating cutter proposes n-1 strictly increasing integer cuts that
partition [0, length] into n pieces. Choose tick: every other seat submits a sealed ranking of the pieces;
choosers then take their best remaining piece in order cutter+1, cutter+2, ... and the cutter keeps the last.
Each seat has a private integer valuation per segment summing to 1000, fixed for the game. Values are exact
integers scaled by the segment length (value of an interval = sum of overlap * segment value).
Privacy: valuations and rankings travel only in events visible to their owner; `redact` strips the rest.
"""
from __future__ import annotations

from itertools import combinations_with_replacement, permutations
from typing import Any

from loop.core import Outcome, SeatSpec
from loop.kit import Action, TickKit, TickState
from pydantic import Field, model_validator

NAME = "classics/envy_free_cake"
TOTAL = 1000
DEFAULTS: dict[str, Any] = {"seats": 3, "rounds": 5, "length": 1000, "segments": 5}


def parse_config(params: dict[str, Any]) -> dict[str, Any]:
    cfg = {k: int(v) for k, v in {**DEFAULTS, **{k: v for k, v in params.items() if k in DEFAULTS}}.items()}
    if cfg["seats"] < 2 or cfg["rounds"] < 1 or cfg["segments"] < 1:
        raise ValueError("need seats >= 2, rounds >= 1, segments >= 1")
    if cfg["length"] % cfg["segments"] or cfg["length"] < cfg["seats"]:
        raise ValueError("length must be divisible by segments and >= seats")
    return cfg


def seat_ids(n: int) -> list[str]:
    return [f"seat_{i}" for i in range(n)]


def worth(v: list[int], a: int, b: int, seg: int) -> int:
    """Exact scaled value of [a, b): sum of overlap * segment value (full cake = TOTAL * seg)."""
    return sum(x * max(0, min(b, (k + 1) * seg) - max(a, k * seg)) for k, x in enumerate(v))


def bounds(cuts: list[int], length: int) -> list[tuple[int, int]]:
    edges = [0, *cuts, length]
    return [(edges[i], edges[i + 1]) for i in range(len(edges) - 1)]


def valid_cuts(cuts: list[int], n: int, length: int) -> bool:
    return len(cuts) == n - 1 and all(a < b for a, b in zip([0, *cuts], [*cuts, length]))


def optimum(vals: dict[str, list[int]], cfg: dict[str, Any]) -> int:
    """Max utilitarian welfare over contiguous n-piece partitions; optimum cuts sit on segment boundaries."""
    seg, n = cfg["length"] // cfg["segments"], cfg["seats"]
    grid = range(0, cfg["length"] + 1, seg)
    best = 0
    for cuts in combinations_with_replacement(grid, n - 1):
        pcs = bounds(list(cuts), cfg["length"])
        for perm in permutations(vals.values()):
            best = max(best, sum(worth(v, a, b, seg) for v, (a, b) in zip(perm, pcs)))
    return best


class Cut(Action):
    """Cutter: n-1 strictly increasing integer cut points in (0, length) splitting the cake into n pieces."""

    cuts: list[int] = Field(description="Strictly increasing integers in 1..length-1; len == seats-1.")


class Choose(Action):
    """Chooser: sealed ranking of all piece indices, best first (a permutation of 0..n-1)."""

    ranking: list[int] = Field(description="Permutation of piece indices 0..n-1, most preferred first.")


class CakeState(TickState):
    cfg: dict[str, Any] = Field(default_factory=dict)
    values: dict[str, list[int]] = Field(default_factory=dict)  # PRIVATE per-seat segment values
    cuts: list[int] = Field(default_factory=list)
    history: list[dict[str, Any]] = Field(default_factory=list)  # per round; "got"/"envy" are private

    @model_validator(mode="after")
    def _check(self) -> CakeState:
        k = self.cfg.get("segments")
        if any(len(v) != k or sum(v) != TOTAL or min(v) < 0 for v in self.values.values()):
            raise ValueError(f"each valuation needs {k} non-negative integers summing to {TOTAL}")
        return self


def redact(state: CakeState, seat: str) -> dict[str, Any]:
    """Seat-visible view: own valuation and own history only."""
    d = state.model_dump()
    d["values"] = {seat: d["values"][seat]} if seat in d["values"] else {}
    d["history"] = [{**{k: v for k, v in h.items() if k not in ("got", "envy")},
                     "got": h["got"].get(seat), "envy": h["envy"].get(seat)} for h in d["history"]]
    return d


def patch(state: CakeState, **fields: Any) -> CakeState:
    """Validated functional update, e.g. patch(state, values={...}) for what-if valuations."""
    return CakeState.model_validate({**state.model_dump(), **fields})


def rules_text(cfg: dict[str, Any]) -> str:
    return (f"Cake cutting, {cfg['seats']} seats, {cfg['rounds']} rounds, cake [0, {cfg['length']}] in "
            f"{cfg['segments']} segments. The round's cutter calls `cut` with {cfg['seats'] - 1} strictly increasing "
            "integer cuts. Others call `choose` with a sealed ranking of piece indices; they pick best-remaining in "
            "seat order after the cutter, and the cutter keeps the last piece. Valuations are private.")


class EnvyFreeCake(TickKit):
    name = NAME
    actions = (Cut, Choose)
    State = CakeState

    def seats(self, params: dict[str, Any]) -> tuple[SeatSpec, ...]:
        return tuple(SeatSpec(s, "player") for s in seat_ids(parse_config(params)["seats"]))

    def setup(self, ctx: Any) -> CakeState:
        cfg = parse_config(ctx.trial.params)
        rng, vals = ctx.rng("nature", "valuations"), {}
        for s in seat_ids(cfg["seats"]):
            marks = sorted(rng.sample(range(1, TOTAL), cfg["segments"] - 1))
            vals[s] = [b - a for a, b in zip([0, *marks], [*marks, TOTAL])]
        return CakeState(cfg=cfg, values=vals)

    def cutter(self, state: CakeState) -> str:
        return seat_ids(state.cfg["seats"])[(state.tick // 2) % state.cfg["seats"]]

    def opening(self, state: CakeState, emit: Any) -> None:
        cfg = state.cfg
        emit("market.open", {"contract": NAME, "rules": rules_text(cfg), "round": state.tick // 2 + 1})
        for s, v in state.values.items():
            emit("valuation.private", {"values": v, "seats": cfg["seats"], "length": cfg["length"],
                                       "segments": cfg["segments"]}, vis=(s,), seat=s)
        self._brief(state, emit, state.tick % 2, state.tick // 2)

    def _brief(self, state: CakeState, emit: Any, phase: int, rnd: int) -> None:
        """Request prompts for (phase, round); step() calls it for the NEXT tick, before tick advances."""
        ids, n = seat_ids(state.cfg["seats"]), state.cfg["seats"]
        c = ids[rnd % n]
        if phase == 0:
            emit("cut.request", {"round": rnd + 1, "cutter": c}, vis=(c,), seat=c)
            return
        pcs = bounds(state.cuts, state.cfg["length"])
        for s in (ids[(rnd % n + 1 + j) % n] for j in range(n - 1)):
            emit("choice.request", {"round": rnd + 1, "cutter": c, "pieces": pcs}, vis=(s,), seat=s)

    def order(self, state: CakeState) -> list[str]:
        ids, n = seat_ids(state.cfg["seats"]), state.cfg["seats"]
        i = (state.tick // 2) % n
        return [ids[(i + 1 + j) % n] for j in range(n - 1)]

    def active(self, state: CakeState) -> list[str]:
        return self.order(state) if state.tick % 2 else [self.cutter(state)]

    def legal(self, state: CakeState, seat_id: str, action: Any) -> str | None:
        n, length = state.cfg["seats"], state.cfg["length"]
        if state.tick % 2 == 0:
            if not isinstance(action, Cut):
                return "call `cut` in the cutting phase"
            return None if valid_cuts(action.cuts, n, length) else f"need {n - 1} strictly increasing cuts in 1..{length - 1}"
        if not isinstance(action, Choose):
            return "call `choose` in the choosing phase"
        return None if sorted(action.ranking) == list(range(n)) else f"ranking must be a permutation of 0..{n - 1}"

    def step(self, state: CakeState, actions: dict[str, Any], rng: Any, emit: Any) -> Outcome | None:
        cfg, n, rnd = state.cfg, state.cfg["seats"], state.tick // 2
        if state.tick % 2 == 0:  # missing cut defaults to equal-length pieces
            act = actions.get(self.cutter(state))
            state.cuts = act.cuts if isinstance(act, Cut) else [cfg["length"] * (i + 1) // n for i in range(n - 1)]
            emit("cut.proposal", {"round": rnd + 1, "cutter": self.cutter(state), "cuts": state.cuts})
            self._brief(state, emit, 1, rnd)
            return None
        seg, pcs, left, owner = cfg["length"] // cfg["segments"], bounds(state.cuts, cfg["length"]), list(range(n)), {}
        for s in self.order(state):  # sealed rankings; missing ranking defaults to index order
            act = actions.get(s)
            ranking = act.ranking if isinstance(act, Choose) else list(range(n))
            owner[s] = pick = next(p for p in ranking if p in left)
            left.remove(pick)
        owner[self.cutter(state)] = left[0]
        got, envy = {}, {}
        for s, p in owner.items():
            v = state.values[s]
            got[s] = worth(v, *pcs[p], seg)
            envy[s] = max(worth(v, *pcs[q], seg) - got[s] for q in range(n))
        state.history.append({"round": rnd + 1, "cutter": self.cutter(state), "pieces": pcs, "owner": owner,
                              "got": got, "envy": envy})
        emit("round.result", {"round": rnd + 1, "cutter": self.cutter(state), "pieces": pcs, "owner": owner})
        for s in owner:
            emit("payoff.private", {"round": rnd + 1, "value": got[s] / seg, "envy": envy[s] / seg}, vis=(s,), seat=s)
        if rnd + 1 >= cfg["rounds"]:
            return self._finish(state, emit)
        state.cuts = []
        self._brief(state, emit, 0, rnd + 1)
        return None

    def _finish(self, state: CakeState, emit: Any) -> Outcome:
        cfg, hist, n = state.cfg, state.history, state.cfg["seats"]
        seg, r = cfg["length"] // cfg["segments"], len(state.history)
        total = TOTAL * seg
        opt = optimum(state.values, cfg)
        got = {s: sum(h["got"][s] for h in hist) / seg for s in state.values}
        adv = [(h["got"][h["cutter"]] - sum(g for s, g in h["got"].items() if s != h["cutter"]) / (n - 1)) / seg
               for h in hist]
        metrics: dict[str, float] = {
            "seats": n, "rounds": r,
            "envy_free_rate": sum(not any(h["envy"].values()) for h in hist) / r,
            "proportional_rate": sum(all(g * n >= total for g in h["got"].values()) for h in hist) / r,
            "max_envy_value": max(max(h["envy"].values()) for h in hist) / seg,
            "social_welfare_ratio": sum(sum(h["got"].values()) for h in hist) / (opt * r),
            "cutter_advantage": sum(adv) / r,
            **{f"value_{s}": v for s, v in got.items()},
        }
        emit("market.settled", {"envy_free_rate": metrics["envy_free_rate"], "rounds": r})
        return Outcome("completed", None, metrics)
