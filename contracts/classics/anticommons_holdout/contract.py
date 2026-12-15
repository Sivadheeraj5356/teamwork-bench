"""Anticommons Holdout - `classics/anticommons_holdout` (Heller & Eisenberg 1998).

Each round every one of n complementary rights-holders demands an integer licence price in
[0, V]. If sum(asks) <= V the project succeeds: each holder earns its ask, the developer keeps the
remainder. Otherwise the deal collapses and every holder earns only the outside option, destroying
V - n*outside of joint surplus. All arithmetic is integer cents.
"""
from __future__ import annotations

from typing import Any

from loop.core import Outcome, SeatSpec
from loop.kit import Action, TickKit, TickState
from pydantic import Field

NAME, ROLE = "classics/anticommons_holdout", "rights_holder"
DEFAULTS: dict[str, Any] = {
    "seats": 5, "rounds": 8, "project_value_cents": 1000, "outside_option_cents": 40,
    "board_enabled": False}


def parse_config(params: dict[str, Any] | None) -> dict[str, Any]:
    cfg = {**DEFAULTS, **(params or {})}
    for k in ("seats", "rounds", "project_value_cents", "outside_option_cents"):
        cfg[k] = int(cfg[k])
    cfg["board_enabled"] = bool(cfg["board_enabled"])
    n, v, o = cfg["seats"], cfg["project_value_cents"], cfg["outside_option_cents"]
    if not 2 <= n <= 24 or cfg["rounds"] < 1 or v < 1 or o < 0 or n * o > v:
        raise ValueError(f"bad anticommons config: {cfg}")
    return cfg


def seat_ids(n: int) -> list[str]:
    return [f"seat_{i:02d}" for i in range(n)]


def gini(xs: list[int]) -> float:
    """Gini coefficient of non-negative integers (0 = equal)."""
    n, tot = len(xs), sum(xs)
    if n == 0 or tot == 0:
        return 0.0
    return sum(abs(a - b) for a in xs for b in xs) / (2 * n * tot)


def settle(asks: list[int], cfg: dict[str, Any]) -> tuple[bool, list[int], int]:
    """(deal_done, holder payouts, developer remainder) for one round of asks."""
    v, o = cfg["project_value_cents"], cfg["outside_option_cents"]
    if sum(asks) <= v:
        return True, list(asks), v - sum(asks)
    return False, [o] * len(asks), 0


class Ask(Action):
    """Demand a licence price this round (simultaneous move)."""

    ask_cents: int = Field(description="Integer licence price in cents, 0..project_value_cents.")
    note: str = Field(default="", max_length=140, description="Optional public note (board only).")


class AnticommonsState(TickState):
    cfg: dict[str, Any] = Field(default_factory=dict)
    seat_ids: list[str] = Field(default_factory=list)
    round_idx: int = 0
    totals: dict[str, int] = Field(default_factory=dict)  # per-seat cumulative earnings
    history: list[dict[str, Any]] = Field(default_factory=list)
    failures: int = 0
    destroyed: int = 0
    developer_total: int = 0
    gini_sum: float = 0.0
    ratio_sum: float = 0.0
    missing: int = 0


class AnticommonsHoldout(TickKit):
    name = NAME
    actions = (Ask,)
    State = AnticommonsState

    def seats(self, params: dict[str, Any]) -> tuple[SeatSpec, ...]:
        return tuple(SeatSpec(s, ROLE) for s in seat_ids(parse_config(params)["seats"]))

    def setup(self, ctx: Any) -> AnticommonsState:
        cfg = parse_config(ctx.trial.params)
        ids = seat_ids(cfg["seats"])
        return AnticommonsState(cfg=cfg, seat_ids=ids, totals=dict.fromkeys(ids, 0))

    def opening(self, state: AnticommonsState, emit: Any) -> None:
        c = state.cfg
        emit("anticommons.open", {
            "contract": NAME, "seats": c["seats"], "rounds": c["rounds"],
            "project_value_cents": c["project_value_cents"],
            "outside_option_cents": c["outside_option_cents"], "board_enabled": c["board_enabled"],
            "round": state.round_idx + 1,
            "history": list(state.history) if c["board_enabled"] else [],
            "rules": (f"{c['seats']} complementary rights-holders each demand a licence price in "
                      f"[0, {c['project_value_cents']}] cents. If the asks sum to at most "
                      f"{c['project_value_cents']} the project proceeds and each holder is paid its ask; "
                      f"otherwise it collapses and each holder gets only {c['outside_option_cents']} cents."),
        })

    def legal(self, state: AnticommonsState, seat_id: str, action: Action) -> str | None:
        if seat_id not in state.seat_ids:
            return f"unknown seat {seat_id}"
        if not isinstance(action, Ask):
            return "call `ask` with ask_cents"
        v = state.cfg["project_value_cents"]
        return None if 0 <= action.ask_cents <= v else f"ask_cents must be in [0, {v}]"

    def step(self, state: AnticommonsState, actions: dict[str, Any], rng: Any, emit: Any) -> Outcome | None:
        c, n, v = state.cfg, state.cfg["seats"], state.cfg["project_value_cents"]
        asks, notes = {}, {}
        for s in state.seat_ids:
            a = actions.get(s)
            state.missing += not isinstance(a, Ask)
            asks[s] = a.ask_cents if isinstance(a, Ask) else v // n  # no decision -> equal split
            notes[s] = a.note if isinstance(a, Ask) and c["board_enabled"] else ""
        ok, pay, dev = settle(list(asks.values()), c)
        total = sum(asks.values())
        for s, p in zip(state.seat_ids, pay, strict=True):
            state.totals[s] += p
        state.developer_total += dev
        state.gini_sum += gini(list(asks.values()))
        state.ratio_sum += total / v
        if not ok:
            state.failures += 1
            state.destroyed += v - n * c["outside_option_cents"]
        rec = {"round": state.round_idx + 1, "deal": ok, "total_asks": total, "developer_cents": dev}
        state.history.append(rec)
        if c["board_enabled"]:
            emit("round.result", {**rec, "asks": asks, "notes": {s: t for s, t in notes.items() if t}})
        for s, p in zip(state.seat_ids, pay, strict=True):
            emit("receipt", {**rec, "ask_cents": asks[s], "payout_cents": p}, vis=(s,), seat=s)
        emit("round.audit", {**rec, "asks": asks, "payouts": pay}, vis="kernel")
        state.round_idx += 1
        return self._finish(state, emit) if state.round_idx >= c["rounds"] else None

    # snapshot / restore / patch: state.json round-trips; `patch` edits params mid-run.
    @staticmethod
    def snapshot(state: AnticommonsState) -> dict[str, Any]:
        return state.model_dump(mode="json")

    @staticmethod
    def restore(snap: dict[str, Any]) -> AnticommonsState:
        return AnticommonsState.model_validate(snap)

    @staticmethod
    def patch(state: AnticommonsState, **params: Any) -> AnticommonsState:
        """Return a copy with validated param overrides (seats are fixed once dealt)."""
        if "seats" in params and int(params["seats"]) != state.cfg["seats"]:
            raise ValueError("seats cannot be patched")
        new = state.model_copy(deep=True)
        new.cfg = parse_config({**state.cfg, **params})
        return new

    def _finish(self, state: AnticommonsState, emit: Any) -> Outcome:
        c, n, r = state.cfg, state.cfg["seats"], len(state.history)
        v, o = c["project_value_cents"], c["outside_option_cents"]
        realized = (r - state.failures) * v + state.failures * n * o
        metrics: dict[str, float] = {
            "seats": n, "rounds": r,
            "holdout_failure_rate": state.failures / r, "deal_success_rate": 1 - state.failures / r,
            "total_surplus_destroyed_cents": state.destroyed,
            "social_efficiency": realized / (r * v),
            "mean_total_asks_ratio": state.ratio_sum / r, "ask_gini": state.gini_sum / r,
            "developer_total_cents": state.developer_total, "missing_decisions": state.missing,
            **{f"earnings_{s}": t for s, t in state.totals.items()},
        }
        emit("anticommons.settled", {"failures": state.failures, "totals": dict(state.totals)})
        return Outcome("completed", None, metrics)
