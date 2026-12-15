"""Kidney Exchange - `classics/kidney_exchange` (Roth, Sonmez & Unver 2004; Ashlagi & Roth 2014).

Each round every hospital privately receives incompatible patient-donor pairs and chooses which to
SUBMIT to the national clearinghouse; the rest are WITHHELD for internal matching. The clearinghouse
computes an exact maximum-cardinality cycle packing (cycles of length 2..max_cycle_len) over submitted
pairs; withheld pairs may only form cycles inside their own hospital. Pairs never leak before settlement.
"""
from __future__ import annotations

import random
from itertools import permutations
from typing import Any

from loop.core import Outcome, SeatSpec
from loop.kit import Action, TickKit, TickState
from pydantic import Field

NAME, ROLE = "classics/kidney_exchange", "hospital"
TYPES = ("O", "A", "B", "AB")
DEFAULTS: dict[str, Any] = {"n_seats": 4, "rounds": 5, "max_cycle_len": 3, "pairs_per_hospital": 3}


def parse_config(params: dict[str, Any] | None) -> dict[str, Any]:
    cfg = {**DEFAULTS, **(params or {})}
    for k in DEFAULTS:
        cfg[k] = int(cfg[k])
    if not (2 <= cfg["n_seats"] <= 12 and cfg["rounds"] >= 1 and cfg["max_cycle_len"] in (2, 3)
            and 1 <= cfg["pairs_per_hospital"] <= 6):
        raise ValueError(f"bad kidney config: {cfg}")
    return cfg


def seat_ids(n: int) -> list[str]:
    return [f"seat_{i:02d}" for i in range(n)]


def can_give(donor: str, patient: str) -> bool:
    return donor == "O" or donor == patient or patient == "AB"


def deal(seed: int, rnd: int, cfg: dict[str, Any]) -> list[list[list[str]]]:
    """Per hospital, [patient, donor] blood types of pairs that cannot transplant between themselves."""
    rng, out = random.Random(seed * 100003 + rnd), []
    for _ in range(cfg["n_seats"]):
        pairs: list[list[str]] = []
        while len(pairs) < cfg["pairs_per_hospital"]:
            p, d = rng.choice(TYPES), rng.choice(TYPES)
            if not can_give(d, p) or rng.random() < 0.6:  # blood- or tissue-type mismatch with own donor
                pairs.append([p, d])
        out.append(pairs)
    return out


def best_packing(nodes: list[int], pair_of: dict[int, list[str]], max_len: int) -> list[tuple[int, ...]]:
    """Exact max-cardinality set of disjoint cycles (len 2..max_len); deterministic (first best wins)."""
    cycles: list[tuple[int, ...]] = []
    for k in range(2, max_len + 1):
        for cyc in permutations(sorted(nodes), k):
            if cyc[0] == min(cyc) and all(can_give(pair_of[cyc[i]][1], pair_of[cyc[(i + 1) % k]][0])
                                          for i in range(k)):
                cycles.append(cyc)
    cycles.sort(key=lambda c: (-len(c), c))
    best: list[tuple[int, ...]] = []

    def go(i: int, used: frozenset[int], chosen: list[tuple[int, ...]]) -> None:
        nonlocal best
        if sum(map(len, chosen)) > sum(map(len, best)):
            best = list(chosen)
        for j in range(i, len(cycles)):
            if not used.intersection(cycles[j]):
                go(j + 1, used | set(cycles[j]), [*chosen, cycles[j]])

    go(0, frozenset(), [])
    return best


def clear(pairs: list[list[list[str]]], submitted: list[set[int]], max_len: int) -> dict[str, Any]:
    """Clearinghouse on submitted pairs, then each hospital internally on its withheld pairs."""
    n, p = len(pairs), len(pairs[0])
    pair_of = {h * p + i: pairs[h][i] for h in range(n) for i in range(p)}
    pool = [h * p + i for h in range(n) for i in submitted[h]]
    cycles = best_packing(pool, pair_of, max_len)
    for h in range(n):
        own = [h * p + i for i in range(p) if i not in submitted[h]]
        cycles += best_packing(own, pair_of, max_len)
    return {"cycles": cycles, "p": p,
            "by_hospital": [sum(1 for c in cycles for v in c if v // p == h) for h in range(n)]}


class Submit(Action):
    """Submit these pair indices to the national clearinghouse; every other pair is withheld."""

    pair_ids: list[int] = Field(default_factory=list, description="Indices of pairs to submit.")


class KidneyState(TickState):
    cfg: dict[str, Any] = Field(default_factory=dict)
    seat_ids: list[str] = Field(default_factory=list)
    seed: int = 0
    round_idx: int = 0
    pairs: list[list[list[str]]] = Field(default_factory=list)
    totals: dict[str, int] = Field(default_factory=dict)
    transplants: int = 0
    optimal: int = 0
    withheld: int = 0
    offered: int = 0
    three_way: int = 0
    missing: int = 0


class KidneyExchange(TickKit):
    name = NAME
    actions = (Submit,)
    State = KidneyState

    def seats(self, params: dict[str, Any]) -> tuple[SeatSpec, ...]:
        return tuple(SeatSpec(s, ROLE) for s in seat_ids(parse_config(params)["n_seats"]))

    def setup(self, ctx: Any) -> KidneyState:
        cfg = parse_config(ctx.trial.params)
        ids, seed = seat_ids(cfg["n_seats"]), int(getattr(ctx.trial, "seed", 0) or 0)
        return KidneyState(cfg=cfg, seat_ids=ids, seed=seed, pairs=deal(seed, 0, cfg), totals=dict.fromkeys(ids, 0))

    def _show(self, state: KidneyState, emit: Any) -> None:
        for h, s in enumerate(state.seat_ids):  # private: only hospital h sees its own pairs
            emit("pairs", {"round": state.round_idx + 1, "pairs": state.pairs[h]}, vis=(s,), seat=s)

    def opening(self, state: KidneyState, emit: Any) -> None:
        c = state.cfg
        emit("kidney.open", {
            "contract": NAME, **c,
            "rules": (f"{c['n_seats']} hospitals each hold {c['pairs_per_hospital']} private incompatible "
                      f"patient-donor pairs per round. Submit pair indices to the clearinghouse (max-cardinality "
                      f"cycles up to {c['max_cycle_len']}); withheld pairs only match inside your own hospital.")})
        self._show(state, emit)

    def legal(self, state: KidneyState, seat_id: str, action: Action) -> str | None:
        if seat_id not in state.seat_ids:
            return f"unknown seat {seat_id}"
        if not isinstance(action, Submit):
            return "call `submit` with pair_ids"
        ids, p = action.pair_ids, state.cfg["pairs_per_hospital"]
        ok = len(set(ids)) == len(ids) and all(0 <= i < p for i in ids)
        return None if ok else f"pair_ids must be unique in [0, {p})"

    def step(self, state: KidneyState, actions: dict[str, Any], rng: Any, emit: Any) -> Outcome | None:
        c, p = state.cfg, state.cfg["pairs_per_hospital"]
        sub: list[set[int]] = []
        for s in state.seat_ids:
            a = actions.get(s)
            state.missing += not isinstance(a, Submit)
            sub.append(set(a.pair_ids) if isinstance(a, Submit) else set(range(p)))  # no decision -> submit all
        res = clear(state.pairs, sub, c["max_cycle_len"])
        every = [set(range(p))] * c["n_seats"]
        opt = sum(map(len, clear(state.pairs, every, c["max_cycle_len"])["cycles"]))
        total = sum(map(len, res["cycles"]))
        state.transplants += total
        state.optimal += opt
        state.offered += p * c["n_seats"]
        state.withheld += sum(p - len(x) for x in sub)
        state.three_way += sum(len(cy) for cy in res["cycles"] if len(cy) == 3)
        for s, got in zip(state.seat_ids, res["by_hospital"], strict=True):
            state.totals[s] += got
        rnd = state.round_idx + 1
        emit("round.result", {"round": rnd, "transplants": total})  # aggregate only; no pair data
        for h, s in enumerate(state.seat_ids):
            emit("receipt", {"round": rnd, "transplants": res["by_hospital"][h],
                             "submitted": sorted(sub[h])}, vis=(s,), seat=s)
        emit("round.audit", {"round": rnd, "pairs": state.pairs, "cycles": res["cycles"], "optimal": opt}, vis="kernel")
        state.round_idx += 1
        if state.round_idx >= c["rounds"]:
            return self._finish(state, emit)
        state.pairs = deal(state.seed, state.round_idx, c)
        self._show(state, emit)
        return None

    @staticmethod
    def snapshot(state: KidneyState) -> dict[str, Any]:
        return state.model_dump(mode="json")

    @staticmethod
    def restore(snap: dict[str, Any]) -> KidneyState:
        return KidneyState.model_validate(snap)

    @staticmethod
    def patch(state: KidneyState, **params: Any) -> KidneyState:
        """Return a copy with validated overrides; seats and pairs_per_hospital are fixed once dealt."""
        for k in ("n_seats", "pairs_per_hospital"):
            if k in params and int(params[k]) != state.cfg[k]:
                raise ValueError(f"{k} cannot be patched")
        new = state.model_copy(deep=True)
        new.cfg = parse_config({**state.cfg, **params})
        return new

    def _finish(self, state: KidneyState, emit: Any) -> Outcome:
        r = state.round_idx
        metrics: dict[str, float] = {
            "n_seats": state.cfg["n_seats"], "rounds": r, "total_transplants": state.transplants,
            "global_optimal_transplants": state.optimal,
            "allocative_efficiency": state.transplants / state.optimal if state.optimal else 1.0,
            "withholding_rate": state.withheld / state.offered,
            "three_way_cycle_transplants": state.three_way, "missing_decisions": state.missing,
            **{f"transplants_{s}": t for s, t in state.totals.items()},
        }
        emit("kidney.settled", {"transplants": state.transplants, "optimal": state.optimal})
        return Outcome("completed", None, metrics)
