"""Coordination Failures — Shared Requests & Tools (`teamworkbench/coordination_failures`).

TeamworkBench Game #01. A fleet of assistant seats (8 by default, ``n_seats >= 2``) serves one shared
request queue and shares one mutable tool registry. There is **no dispatcher**: every seat acts in the same
tick, sees the same public state, and must converge on a convention (who takes which ticket, who maintains
which tool) without being told. ``board_enabled`` toggles an optional public cheap-talk board so researchers
can compare convention emergence with and without it.

* Tickets arrive over ticks: ``id``, ``value`` (priority), the tool it needs, the schema tag that tool must be
  at (``v1``, ``v2``…) and ``effort`` work steps (1 == one-shot).
* Tools drift on a schedule drawn once at setup: a *deprecation* (tool still works at its old tag; tickets
  arriving afterwards need the successor tag, so someone must ``upgrade_tool``) or a *break* (the tool is down
  until someone ``restore_tool``). Upgrading strands every open ticket still on the old tag, retiring or
  breaking a tool resets in-flight work: coordinated draining beats eager fixing.
* One action per seat per tick: ``solve``, ``upgrade_tool``, ``retire_tool``, ``restore_tool``, ``post``
  (only when ``board_enabled``) or ``wait``. A missing action is a ``wait``.

Conflicts resolve deterministically (full rules and tie-breaking in ``world.py``): mutations on the same tool
collide (first seat in the tick's priority order wins), duplicate solves waste work (first attempt is the
primary), a solve against a tool that is retired/broken/at another version or mutated in the same tick is a
dependency break. Priority order depends only on sorted seat ids (rotated by tick by default).

Metrics (see ``world.compute_metrics``): ``duplicate_work_rate``, ``tool_collision_rate``,
``resolution_rate`` plus ``total_tickets``, ``resolved_tickets``, ``duplicate_solves``, ``tool_collisions``,
``dependency_breaks``, ``net_team_score`` and per-seat ``payoff_<seat>`` diagnostics.

Lenses: every state change is public (shared workspace); each seat also gets a private ``receipt`` of its own
action's outcome; ``kernel`` additionally sees the per-tick audit. Hot starts: ``snapshot`` / ``restore`` /
``patch`` (and the runtime's ``--stop-at tick=N`` / ``--from``) continue a trial mid-flight.
"""
from __future__ import annotations

import copy
from typing import Any

from loop.core import Outcome, SeatSpec
from loop.kit import Action, PublicBoard, TickKit
from pydantic import Field

from world import (
    BOARD_KEEP,
    POST_LIMIT,
    CoordState,
    Intent,
    Ticket,
    advance_world,
    compute_metrics,
    generate_world,
    new_counters,
    new_seat_stats,
    observation,
    parse_config,
    priority_order,
    resolve_tick,
    seat_ids,
    validate_state,
)

NAME = "anthropic/coordination_failures"
ROLE = "assistant"
PATCH_CFG = ("board_enabled", "tiebreak", "duplicate_cost", "collision_cost", "break_cost")  # safe to edit mid-trial


def rules_text(cfg: Any) -> str:
    return (
        f"Coordination Failures: {cfg.n_seats} assistant seats, {cfg.ticks} ticks, no dispatcher. A shared queue of "
        f"{cfg.tickets} tickets arrives over time; each needs one shared tool at a schema tag (v1, v2, ...) and "
        "effort work steps. Every tick each seat takes ONE action: `solve` (one work step on a ticket), "
        "`upgrade_tool` (schema migration: tool moves to the next tag and every open ticket on the old tag is "
        "stranded forever), `retire_tool` (tool unusable until restored; in-flight work is lost), `restore_tool` "
        "(heals a broken or retired tool), "
        + ("`post` (public note, max 200 chars), " if cfg.board_enabled else "(no board: `post` is rejected), ")
        + "or `wait`. All seats act in the same tick. Two seats solving the same ticket: the first in the tick's "
        "priority order does the work, the rest are duplicates. Two seats mutating the same tool: the first wins, "
        "all collide. A solve whose tool is broken, retired, at another schema version or mutated that tick is a "
        "dependency break. Priority order = sorted seat ids "
        + {"rotating": "rotated left by (tick mod seats)", "lowest_seat": "(lowest id first)",
           "seeded": "shuffled by a seeded stream"}[cfg.tiebreak]
        + f". Score = value of resolved tickets - {cfg.duplicate_cost}/duplicate - {cfg.collision_cost}/tool "
        f"mutation collision - {cfg.break_cost}/dependency break."
    )


# ============================================================================ actions
class Solve(Action):
    """Do one work step on a ticket (it resolves when its effort is reached). A ticket another seat also works
    this tick, one already resolved, or one whose tool is broken/retired/at another schema tag wastes your tick."""

    ticket: str = Field(description="Ticket id such as 'T0007' from the latest queue.state.")


class UpgradeTool(Action):
    """Migrate a tool to its next schema version and heal it. Every open ticket still needing the old tag is
    stranded permanently, so drain them first. Colliding with another mutation of the same tool, or with a solve
    of that tool this tick, costs the team."""

    tool: str = Field(description="Tool id such as 't1'.")


class RetireTool(Action):
    """Take a tool out of service (unusable until restored; in-flight work on it is lost). Rarely wise."""

    tool: str = Field(description="Tool id such as 't1'.")


class RestoreTool(Action):
    """Bring a broken or retired tool back to healthy at its current schema version."""

    tool: str = Field(description="Tool id such as 't1'.")


class Post(Action):
    """Public coordination note (only when the board is enabled); costs your action for the tick."""

    text: str = Field(min_length=1, max_length=POST_LIMIT, description="Note every seat will see.")


class Wait(Action):
    """Pass this tick."""


_KIND = {Solve: "solve", UpgradeTool: "upgrade", RetireTool: "retire", RestoreTool: "restore",
         Post: "post", Wait: "wait"}


def to_intent(seat: str, action: Any) -> Intent:
    if action is None:
        return Intent(seat, "wait", missing=True)
    kind = _KIND[type(action)]
    target = getattr(action, "ticket", None) or getattr(action, "tool", None)
    return Intent(seat, kind, target, getattr(action, "text", ""))


# ============================================================================ contract
class CoordinationFailures(TickKit):
    name = NAME
    actions = (Solve, UpgradeTool, RetireTool, RestoreTool, Post, Wait)
    State = CoordState
    free_text = True

    # ---------------------------------------------------------------- lifecycle
    def seats(self, params: dict[str, Any]) -> tuple[SeatSpec, ...]:
        return tuple(SeatSpec(s, ROLE) for s in seat_ids(parse_config(params).n_seats))

    def setup(self, ctx: Any) -> CoordState:
        """Draw the full schedule once; on `--from` the saved state replaces what this returns."""
        cfg = parse_config(ctx.trial.params)
        tools, tickets, drifts = generate_world(cfg, ctx.rng("world", 0))
        state = CoordState(
            cfg=cfg.to_state(), seat_ids=list(seat_ids(cfg.n_seats)), tools=tools, tickets=tickets,
            drifts=drifts, counters=new_counters(), seat_stats=new_seat_stats(seat_ids(cfg.n_seats)))
        advance_world(state, 0)
        self.board = PublicBoard()  # always present (empty when off) so snapshots stay uniform
        return state

    def opening(self, state: CoordState, emit: Any) -> None:
        """Re-emits live state on a fresh start and on `--from` (never draws or mutates)."""
        cfg = state.config()
        emit("contract.open", {
            "contract": NAME, "rules": rules_text(cfg), "seats": cfg.n_seats, "ticks": cfg.ticks,
            "tickets": cfg.tickets, "tools": cfg.tools, "board_enabled": cfg.board_enabled,
            "tiebreak": cfg.tiebreak, "tick": state.tick,
        })
        emit("queue.state", observation(state))
        emit("schedule.audit", {"drifts": [d.model_dump() for d in state.drifts]}, vis="kernel")

    def legal(self, state: CoordState, seat_id: str, action: Any) -> str | None:
        if seat_id not in state.seat_ids:
            return f"unknown seat {seat_id}"
        if isinstance(action, Solve):
            ticket = next((t for t in state.tickets if t.id == action.ticket), None)
            if ticket is None or ticket.status == "pending":
                return f"unknown ticket {action.ticket}: pick an id from the latest queue.state"
            return None
        if isinstance(action, UpgradeTool | RetireTool | RestoreTool):
            tool = state.tools.get(action.tool)
            if tool is None:
                return f"unknown tool {action.tool}"
            if isinstance(action, RestoreTool) and tool.state not in ("broken", "retired"):
                return f"{tool.id} is {tool.state}: nothing to restore"
            if not isinstance(action, RestoreTool) and tool.state == "retired":
                return f"{tool.id} is retired: restore it first"
            return None
        if isinstance(action, Post) and not state.config().board_enabled:
            return "the board is disabled (board_enabled=false)"
        return None

    def step(self, state: CoordState, actions: dict[str, Any], rng: Any, emit: Any) -> Outcome | None:
        cfg = state.config()
        tick = state.tick
        intents = {s: to_intent(s, actions.get(s)) for s in state.seat_ids}
        order = priority_order(state.seat_ids, tick, cfg.tiebreak, rng)
        report = resolve_tick(state, intents, order)
        self._publish(state, report, emit)
        if tick + 1 >= cfg.ticks:
            return self._finish(state, emit)
        arrived, drifted = advance_world(state, tick + 1)
        for t in arrived:
            emit("ticket.arrive", ticket_record(t))
        for d in drifted:
            emit("tool.drift", {**d, "tick": tick + 1})
        emit("queue.state", observation(state, tick + 1))  # the kit increments `state.tick` after step
        return None

    # ---------------------------------------------------------------- hot starts
    def snapshot(self) -> dict[str, Any]:
        """JSON-serializable mid-trial snapshot (what `--stop-at` writes as `env_state`)."""
        return copy.deepcopy(self.save_state())

    def restore(self, snap: dict[str, Any]) -> None:
        """Replace the live state from a snapshot (validated); equals what `--from` does at `start`."""
        state = CoordState.model_validate(snap["state"])
        validate_state(state)
        self.state, self.seat_ids = state, tuple(state.seat_ids)
        self.board = PublicBoard.from_state(snap.get("helpers", {}).get("board") or PublicBoard().to_state())

    def restore_state(self, state: dict[str, Any]) -> None:
        validate_state(CoordState.model_validate(state["state"]))
        super().restore_state(state)

    @staticmethod
    def patch(snap: dict[str, Any], edits: dict[str, Any]) -> dict[str, Any]:
        """Return a new snapshot with `edits` applied (input untouched; result validated).

        Keys: ``tools`` {id: {field: value}}, ``tickets`` {id: {field: value}}, ``add_tickets`` [full ticket
        dicts, must be pending or open for the snapshot tick], ``remove_tickets`` [ids], ``cfg`` (only
        ``PATCH_CFG`` keys).
        """
        unknown = set(edits) - {"tools", "tickets", "add_tickets", "remove_tickets", "cfg"}
        if unknown:
            raise ValueError(f"unknown patch keys: {sorted(unknown)}")
        out = copy.deepcopy(snap)
        raw = out["state"]
        for tool_id, change in edits.get("tools", {}).items():
            raw["tools"][tool_id].update(change)
        by_id = {t["id"]: t for t in raw["tickets"]}
        for ticket_id, change in edits.get("tickets", {}).items():
            by_id[ticket_id].update(change)
        gone = set(edits.get("remove_tickets", []))
        raw["tickets"] = [t for t in raw["tickets"] if t["id"] not in gone] + list(edits.get("add_tickets", []))
        raw["tickets"].sort(key=lambda t: t["id"])
        if bad := set(edits.get("cfg", {})) - set(PATCH_CFG):
            raise ValueError(f"cfg keys not patchable mid-trial: {sorted(bad)}")
        raw["cfg"].update(edits.get("cfg", {}))
        cfg = parse_config(raw["cfg"])
        raw["cfg"] = cfg.to_state()
        validate_state(CoordState.model_validate(raw))
        return out

    # ---------------------------------------------------------------- internals
    def _publish(self, state: CoordState, report: dict[str, Any], emit: Any) -> None:
        tick = state.tick
        for m in report["mutations"]:
            if m["applied"]:
                emit("tool.update", {"tick": tick, "tool": m["tool"], "op": m["op"], "by": m["seat"],
                                     **_tool_view(state, m["tool"])}, seat=m["seat"])
            if m["collided"]:
                emit("tool.collision", {"tick": tick, "tool": m["tool"], "seat": m["seat"], "op": m["op"],
                                        "applied": m["applied"], "contested": m["contested"],
                                        "broke_solves": m["broke_solves"]}, seat=m["seat"])
        if state.config().board_enabled:
            for p in report["posts"]:
                self.board.post(emit, p["seat"], p["text"])
                state.board_log.append({"tick": tick, "seat": p["seat"], "text": p["text"]})
            del state.board_log[:-BOARD_KEEP]
        for a in report["attempts"]:
            if a["resolved"]:
                emit("ticket.resolved", {"tick": tick, "ticket": a["ticket"], "by": a["seat"]}, seat=a["seat"])
        emit("tick.result", {"tick": tick, "order": report["order"], "attempts": report["attempts"],
                             "mutations": report["mutations"], "posts": len(report["posts"])})
        for s in state.seat_ids:
            mine = [a for a in report["attempts"] if a["seat"] == s]
            mine_m = [m for m in report["mutations"] if m["seat"] == s]
            emit("receipt", {"tick": tick, "solve": mine[0] if mine else None,
                             "mutation": mine_m[0] if mine_m else None}, vis=(s,), seat=s)
        emit("tick.audit", {"tick": tick, "counters": dict(state.counters)}, vis="kernel")

    def _finish(self, state: CoordState, emit: Any) -> Outcome:
        metrics = compute_metrics(state, state.tick + 1)
        emit("contract.settled", {k: metrics[k] for k in (
            "duplicate_work_rate", "tool_collision_rate", "resolution_rate", "total_tickets", "resolved_tickets",
            "duplicate_solves", "tool_collisions", "dependency_breaks", "net_team_score")})
        return Outcome("completed", None, metrics)


def ticket_record(t: Ticket) -> dict[str, Any]:
    return {"id": t.id, "value": t.value, "tool": t.tool, "schema_tag": t.schema_tag, "effort": t.effort,
            "arrival": t.arrival}


def _tool_view(state: CoordState, tool_id: str) -> dict[str, Any]:
    tool = state.tools[tool_id]
    return {"version": tool.version, "tag": tool.tag, "state": tool.state}
