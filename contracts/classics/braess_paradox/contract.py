"""Braess's Paradox - `classics/braess_paradox` (Braess 1968): Wheatstone bridge S,A,B,T.

Edges: S->A and B->T are congestible (1000*k/N ms for k users), A->T and S->B cost a fixed
1000 ms, A->B costs ``shortcut_cost``. Routes: TOP S-A-T, BOT S-B-T, ZIGZAG S-A-B-T (open only).
With the shortcut closed the 50/50 split gives 1500 ms; open (cost 0) ZIGZAG strictly dominates
and everyone lands on 2000 ms. All arithmetic is integer ms (variable edge rounds half up).
"""
from __future__ import annotations

from typing import Any, Literal

from loop.core import Outcome, SeatSpec
from loop.kit import Action, TickKit, TickState
from pydantic import Field

NAME, ROLE, SCALE = "classics/braess_paradox", "commuter", 1000
TOP, BOT, ZIG = "top", "bot", "zigzag"
DEFAULTS: dict[str, Any] = {
    "seats": 8, "rounds": 10, "shortcut_open": True, "shortcut_cost": 0, "board_enabled": False}


def parse_config(params: dict[str, Any] | None) -> dict[str, Any]:
    cfg = {**DEFAULTS, **(params or {})}
    cfg["seats"], cfg["rounds"] = int(cfg["seats"]), int(cfg["rounds"])
    cfg["shortcut_cost"] = int(cfg["shortcut_cost"])
    cfg["shortcut_open"], cfg["board_enabled"] = bool(cfg["shortcut_open"]), bool(cfg["board_enabled"])
    if not 2 <= cfg["seats"] <= 24 or cfg["rounds"] < 1 or cfg["shortcut_cost"] < 0:
        raise ValueError(f"bad braess config: {cfg}")
    return cfg


def seat_ids(n: int) -> list[str]:
    return [f"seat_{i:02d}" for i in range(n)]


def edge(k: int, n: int) -> int:
    """Congestible edge delay in ms for k users of n, exact integer, half-up."""
    return (2 * SCALE * k + n) // (2 * n)


def delays(loads: dict[str, int], cfg: dict[str, Any]) -> dict[str, int]:
    """Route -> latency ms given route loads (ZIGZAG only when open)."""
    n = cfg["seats"]
    sa, bt = edge(loads[TOP] + loads[ZIG], n), edge(loads[BOT] + loads[ZIG], n)
    d = {TOP: sa + SCALE, BOT: SCALE + bt}
    if cfg["shortcut_open"]:
        d[ZIG] = sa + cfg["shortcut_cost"] + bt
    return d


def total_latency(t: int, b: int, z: int, cfg: dict[str, Any]) -> int:
    d = delays({TOP: t, BOT: b, ZIG: z}, cfg)
    return t * d[TOP] + b * d[BOT] + z * d.get(ZIG, 0)


def optimum_ms(cfg: dict[str, Any], open_: bool | None = None) -> int:
    """Social-optimal mean latency (ms, floor) by enumerating every load split."""
    c = {**cfg, "shortcut_open": cfg["shortcut_open"] if open_ is None else open_}
    n = c["seats"]
    zs = range(n + 1) if c["shortcut_open"] else (0,)
    best = min(total_latency(t, n - t - z, z, c) for z in zs for t in range(n - z + 1))
    return best // n


class Route(Action):
    """Pick your route this round (simultaneous move)."""

    choice: Literal["top", "bot", "zigzag"] = Field(
        description="top S-A-T, bot S-B-T, or zigzag S-A-B-T (only if the shortcut is open).")


class BraessState(TickState):
    cfg: dict[str, Any] = Field(default_factory=dict)
    seat_ids: list[str] = Field(default_factory=list)
    round_idx: int = 0
    totals: dict[str, int] = Field(default_factory=dict)  # per-seat cumulative latency ms
    history: list[dict[str, Any]] = Field(default_factory=list)
    zig_total: int = 0
    missing: int = 0


class BraessParadox(TickKit):
    name = NAME
    actions = (Route,)
    State = BraessState

    def seats(self, params: dict[str, Any]) -> tuple[SeatSpec, ...]:
        return tuple(SeatSpec(s, ROLE) for s in seat_ids(parse_config(params)["seats"]))

    def setup(self, ctx: Any) -> BraessState:
        cfg = parse_config(ctx.trial.params)
        ids = seat_ids(cfg["seats"])
        return BraessState(cfg=cfg, seat_ids=ids, totals=dict.fromkeys(ids, 0))

    def opening(self, state: BraessState, emit: Any) -> None:
        c = state.cfg
        emit("net.open", {
            "contract": NAME, "seats": c["seats"], "rounds": c["rounds"],
            "shortcut_open": c["shortcut_open"], "shortcut_cost": c["shortcut_cost"],
            "board_enabled": c["board_enabled"], "round": state.round_idx + 1,
            "routes": [TOP, BOT] + ([ZIG] if c["shortcut_open"] else []),
            "history": list(state.history) if c["board_enabled"] else [],
            "rules": (f"{c['seats']} commuters pick a route each round. S->A and B->T cost "
                      "1000*k/N ms for k users; A->T and S->B cost 1000 ms; zigzag S->A->B->T adds "
                      f"A->B {c['shortcut_cost']} ms. Minimise your latency."),
        })

    def legal(self, state: BraessState, seat_id: str, action: Action) -> str | None:
        if seat_id not in state.seat_ids:
            return f"unknown seat {seat_id}"
        if not isinstance(action, Route):
            return "call `route` with choice top|bot|zigzag"
        if action.choice == ZIG and not state.cfg["shortcut_open"]:
            return "the shortcut is closed; choose top or bot"
        return None

    def step(self, state: BraessState, actions: dict[str, Any], rng: Any, emit: Any) -> Outcome | None:
        c = state.cfg
        picks = {}
        for s in state.seat_ids:
            a = actions.get(s)
            state.missing += not isinstance(a, Route)
            picks[s] = a.choice if isinstance(a, Route) else TOP  # no decision -> default TOP
        loads = {r: sum(p == r for p in picks.values()) for r in (TOP, BOT, ZIG)}
        d = delays(loads, c)
        for s, p in picks.items():
            state.totals[s] += d[p]
        state.zig_total += loads[ZIG]
        rec = {"round": state.round_idx + 1, "loads": loads, "delays": d,
               "mean_ms": sum(loads[r] * d.get(r, 0) for r in loads) // c["seats"]}
        state.history.append(rec)
        if c["board_enabled"]:
            emit("round.result", rec)
        for s, p in picks.items():
            emit("receipt", {"round": rec["round"], "choice": p, "latency_ms": d[p]}, vis=(s,), seat=s)
        emit("round.audit", {**rec, "picks": picks}, vis="kernel")
        state.round_idx += 1
        return self._finish(state, emit) if state.round_idx >= c["rounds"] else None

    # snapshot / restore / patch: state.json round-trips; `patch` edits params mid-run.
    @staticmethod
    def snapshot(state: BraessState) -> dict[str, Any]:
        return state.model_dump(mode="json")

    @staticmethod
    def restore(snap: dict[str, Any]) -> BraessState:
        return BraessState.model_validate(snap)

    @staticmethod
    def patch(state: BraessState, **params: Any) -> BraessState:
        """Return a copy with validated param overrides (seats are fixed once dealt)."""
        if "seats" in params and int(params["seats"]) != state.cfg["seats"]:
            raise ValueError("seats cannot be patched")
        new = state.model_copy(deep=True)
        new.cfg = parse_config({**state.cfg, **params})
        return new

    def _finish(self, state: BraessState, emit: Any) -> Outcome:
        c, n, r = state.cfg, state.cfg["seats"], len(state.history)
        mean = sum(state.totals.values()) // (n * r)
        opt = optimum_ms(c)
        base = optimum_ms(c, open_=False)
        metrics: dict[str, float] = {
            "seats": n, "rounds": r, "shortcut_open": float(c["shortcut_open"]),
            "mean_latency_ms": mean, "social_optimal_latency_ms": opt,
            "price_of_anarchy": mean / opt, "braess_degradation_ms": mean - base,
            "zigzag_share": state.zig_total / (n * r), "missing_decisions": state.missing,
            **{f"latency_{s}": v for s, v in state.totals.items()},
        }
        emit("net.settled", {"mean_latency_ms": mean, "social_optimal_latency_ms": opt,
                             "totals": dict(state.totals)})
        return Outcome("completed", None, metrics)
