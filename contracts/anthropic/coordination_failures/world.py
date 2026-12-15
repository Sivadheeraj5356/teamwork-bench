"""Pure world logic for `teamworkbench/coordination_failures` (no event emission, no I/O).

Everything the contract needs that is not a `TickKit` hook lives here so it can be unit-tested directly:
config parsing, the deterministic ticket/tool schedule, per-tick conflict resolution and final metrics.

Resolution rules for one tick (the contract documents them for seats; this is the executable form)
--------------------------------------------------------------------------------------------------
1. **Priority order.** A tick has one total order over seats, derived only from the *sorted* seat ids
   (never from dict/insertion order): ``rotating`` (default: sorted list rotated left by ``tick % n``),
   ``lowest_seat`` (sorted list) or ``seeded`` (sorted list shuffled by the tick's named RNG stream).
2. **Tool mutations first.** Seats choosing ``upgrade_tool`` / ``retire_tool`` / ``restore_tool`` are grouped
   by tool. The first seat in priority order wins and its mutation is applied; every other seat on that
   tool is a *contested loser* (nothing applied). Every seat in a group of >= 2 suffered a collision.
   A winning ``upgrade`` or ``retire`` also collides with every solve attempt that would have worked on the
   pre-tick tool (those attempts fail with ``concurrent_mutation`` and the mutation is flagged too).
3. **Solves against the post-mutation tools.** Attempts are grouped per ticket in priority order. The first
   attempt on an open ticket is the *primary*; every later one is a ``same_tick`` duplicate, and any attempt
   on an already-resolved ticket is an ``already_solved`` duplicate. Independently, an attempt is a
   *dependency break* when the ticket's tool is retired, broken, or at another schema version.
   Only a primary, non-broken attempt makes progress (+1 step); a ticket resolves at ``progress == effort``
   and the seat that did the final step is credited its value.
4. **Side effects of mutations.** ``upgrade`` bumps the schema version, heals the tool and *strands* every
   open ticket that needed an older version (permanent); ``retire`` and a drift ``break`` reset in-flight
   progress of that tool's open tickets. ``restore`` heals a broken/retired tool at the same version.
5. **World advance.** After resolution the next tick's arrivals and scheduled drifts are applied.

Nothing above consults an RNG except the optional ``seeded`` tiebreak, so a trial is a pure function of
(params, seed, actions).
"""
from __future__ import annotations

import random
from collections.abc import Mapping
from dataclasses import asdict, dataclass, fields
from typing import Any, Literal

from loop.kit import TickState
from pydantic import BaseModel, ConfigDict, Field

TIEBREAKS = ("rotating", "lowest_seat", "seeded")
MUTATIONS = ("upgrade", "retire", "restore")
BREAKING = ("upgrade", "retire")  # mutations that can break a concurrent solve
TOOL_OK = ("healthy", "deprecated")  # states that still serve their current schema version
POST_LIMIT = 200
BOARD_KEEP = 64  # board posts kept in state
BOARD_SHOWN = 32  # board posts shown in each observation


# ============================================================================ config
@dataclass(frozen=True)
class Config:
    n_seats: int = 8
    ticks: int = 30
    tickets: int = 60
    tools: int = 4
    drifts: int = 4
    drain_ticks: int = 5
    max_effort: int = 3
    max_value: int = 10
    board_enabled: bool = False
    tiebreak: str = "rotating"
    duplicate_cost: int = 1
    collision_cost: int = 2
    break_cost: int = 1

    def to_state(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def arrival_window(self) -> int:
        return self.ticks - self.drain_ticks


_BOUNDS = {
    "n_seats": (2, 64), "ticks": (4, 500), "tickets": (1, 2000), "tools": (1, 16), "drifts": (0, 16),
    "drain_ticks": (0, 499), "max_effort": (1, 8), "max_value": (1, 100),
    "duplicate_cost": (0, 1000), "collision_cost": (0, 1000), "break_cost": (0, 1000),
}


def parse_config(params: Mapping[str, Any] | None) -> Config:
    """Strict: unknown keys, bools-as-ints, floats and out-of-range values all raise ValueError."""
    raw = dict(params or {})
    known = {f.name for f in fields(Config)}
    if extra := sorted(set(raw) - known):
        raise ValueError(f"unknown params: {extra}")
    base = Config()
    clean: dict[str, Any] = {}
    for f in fields(Config):
        value = raw.get(f.name, getattr(base, f.name))
        if f.name == "board_enabled":
            if not isinstance(value, bool):
                raise ValueError(f"board_enabled must be true or false, got {value!r}")
        elif f.name == "tiebreak":
            if value not in TIEBREAKS:
                raise ValueError(f"tiebreak must be one of {TIEBREAKS}, got {value!r}")
        else:
            lo, hi = _BOUNDS[f.name]
            if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
                raise ValueError(f"{f.name} must be an integer in [{lo}, {hi}], got {value!r}")
        clean[f.name] = value
    cfg = Config(**clean)
    if cfg.drifts > cfg.tools:
        raise ValueError(f"drifts ({cfg.drifts}) cannot exceed tools ({cfg.tools})")
    if cfg.arrival_window < 2:
        raise ValueError("ticks - drain_ticks must be >= 2")
    return cfg


def seat_ids(n: int) -> tuple[str, ...]:
    return tuple(f"seat_{i:02d}" for i in range(n))


# ============================================================================ state models
class Tool(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    version: int = Field(default=1, ge=1)
    state: Literal["healthy", "deprecated", "broken", "retired"] = "healthy"
    successor: str | None = None  # schema tag a deprecated tool is expected to move to

    @property
    def tag(self) -> str:
        return f"v{self.version}"


class Ticket(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    arrival: int = Field(ge=0)
    value: int = Field(ge=1)
    tool: str
    need: int = Field(default=1, ge=1)  # schema version the tool must be at
    effort: int = Field(default=1, ge=1)  # work steps; 1 == one-shot
    progress: int = Field(default=0, ge=0)
    status: Literal["pending", "open", "stranded", "resolved"] = "pending"
    solved_by: str | None = None
    resolved_tick: int | None = None

    @property
    def schema_tag(self) -> str:
        return f"v{self.need}"


class Drift(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tick: int = Field(ge=1)
    tool: str
    kind: Literal["deprecate", "break"]


COUNTER_KEYS = (
    "solve_attempts", "duplicate_solves", "same_tick_duplicates", "already_solved_duplicates",
    "dependency_breaks", "mutation_actions", "mutation_collisions", "post_actions", "wait_actions",
    "missing_actions", "work_steps", "tickets_stranded", "inflight_resets", "upgrades_applied",
    "retires_applied", "restores_applied", "contested_losses", "value_resolved",
)
SEAT_KEYS = ("attempts", "steps", "resolved", "duplicates", "breaks", "mutations", "mutation_collisions",
             "posts", "waits", "value")


def new_counters() -> dict[str, int]:
    return dict.fromkeys(COUNTER_KEYS, 0)


def new_seat_stats(seats: tuple[str, ...] | list[str]) -> dict[str, dict[str, int]]:
    return {s: dict.fromkeys(SEAT_KEYS, 0) for s in seats}


class CoordState(TickState):
    """Everything needed to continue a trial: JSON-serializable, saved verbatim on `--stop-at`."""

    cfg: dict[str, Any] = Field(default_factory=dict)
    seat_ids: list[str] = Field(default_factory=list)
    tools: dict[str, Tool] = Field(default_factory=dict)
    tickets: list[Ticket] = Field(default_factory=list)
    drifts: list[Drift] = Field(default_factory=list)
    board_log: list[dict[str, Any]] = Field(default_factory=list)
    counters: dict[str, int] = Field(default_factory=new_counters)
    seat_stats: dict[str, dict[str, int]] = Field(default_factory=dict)

    def config(self) -> Config:
        return parse_config(self.cfg)


def validate_state(st: CoordState) -> None:
    """Structural invariants (used by `restore` and `patch`); raises ValueError."""
    cfg = st.config()
    if len(set(st.seat_ids)) != len(st.seat_ids) or len(st.seat_ids) != cfg.n_seats:
        raise ValueError("seat_ids must be unique and match n_seats")
    if set(st.seat_stats) != set(st.seat_ids):
        raise ValueError("seat_stats must cover exactly the seats")
    if set(st.counters) != set(COUNTER_KEYS):
        raise ValueError("counters keys do not match this contract version")
    for tool_id, tool in st.tools.items():
        if tool.id != tool_id:
            raise ValueError(f"tool key {tool_id!r} != id {tool.id!r}")
    ids = [t.id for t in st.tickets]
    if len(set(ids)) != len(ids):
        raise ValueError("ticket ids must be unique")
    for t in st.tickets:
        if t.tool not in st.tools:
            raise ValueError(f"ticket {t.id} needs unknown tool {t.tool!r}")
        if t.progress > t.effort or (t.status == "resolved") != (t.resolved_tick is not None):
            raise ValueError(f"ticket {t.id} has inconsistent progress/status")
        if t.status == "resolved" and t.progress != t.effort:
            raise ValueError(f"resolved ticket {t.id} must have progress == effort")
        if (t.status == "pending") != (t.arrival > st.tick):
            raise ValueError(f"ticket {t.id}: pending status must match arrival > tick {st.tick}")
    for d in st.drifts:
        if d.tool not in st.tools:
            raise ValueError(f"drift on unknown tool {d.tool!r}")


# ============================================================================ generation
def generate_world(cfg: Config, rng: random.Random) -> tuple[dict[str, Tool], list[Ticket], list[Drift]]:
    """Draw the whole trial schedule once (tools, arrivals, drifts); it is then stored in state."""
    tool_ids = [f"t{i}" for i in range(cfg.tools)]
    tools = {t: Tool(id=t) for t in tool_ids}
    window = cfg.arrival_window
    lo = max(1, window // 5)
    hi = max(lo, window - 1 - window // 5)
    drifts = [
        Drift(tick=rng.randint(lo, hi), tool=tool, kind="deprecate" if i % 2 == 0 else "break")
        for i, tool in enumerate(rng.sample(tool_ids, cfg.drifts))
    ]
    deprecate_at = {d.tool: d.tick for d in drifts if d.kind == "deprecate"}
    arrivals = sorted(rng.randrange(window) for _ in range(cfg.tickets))
    tickets = []
    for i, arrival in enumerate(arrivals):
        tool = rng.choice(tool_ids)
        effort = 1 if cfg.max_effort == 1 or rng.random() < 0.6 else rng.randint(2, cfg.max_effort)
        need = 2 if tool in deprecate_at and arrival >= deprecate_at[tool] else 1
        tickets.append(Ticket(id=f"T{i + 1:04d}", arrival=arrival, value=rng.randint(1, cfg.max_value),
                              tool=tool, need=need, effort=effort))
    return tools, sorted(tickets, key=lambda t: t.id), sorted(drifts, key=lambda d: (d.tick, d.tool))


def advance_world(st: CoordState, tick: int) -> tuple[list[Ticket], list[dict[str, Any]]]:
    """Apply arrivals and drifts scheduled for `tick`; returns (arrived tickets, drift records)."""
    arrived = []
    for t in st.tickets:
        if t.status == "pending" and t.arrival == tick:
            t.status = "open"
            arrived.append(t)
    applied = []
    for d in st.drifts:
        if d.tick != tick:
            continue
        tool = st.tools[d.tool]
        effect = "none"
        if tool.state in TOOL_OK and d.kind == "deprecate":
            tool.state, tool.successor, effect = "deprecated", f"v{tool.version + 1}", "deprecated"
        elif tool.state in TOOL_OK and d.kind == "break":
            tool.state, effect = "broken", "broken"
            _reset_inflight(st, tool.id)
        applied.append({"tool": d.tool, "kind": d.kind, "effect": effect})
    return arrived, applied


# ============================================================================ resolution
@dataclass(frozen=True)
class Intent:
    seat: str
    kind: str  # solve | upgrade | retire | restore | post | wait
    target: str | None = None
    text: str = ""
    missing: bool = False  # the seat sent no action this tick


def priority_order(seats: list[str] | tuple[str, ...], tick: int, tiebreak: str, rng: random.Random) -> list[str]:
    """The tick's total order over seats, derived only from sorted seat ids (never dict order)."""
    ordered = sorted(seats)
    if tiebreak == "lowest_seat":
        return ordered
    if tiebreak == "rotating":
        k = tick % len(ordered)
        return ordered[k:] + ordered[:k]
    rng.shuffle(ordered)
    return ordered


def usable(tool: Tool, ticket: Ticket) -> bool:
    return tool.state in TOOL_OK and tool.version == ticket.need


def break_reason(tool: Tool, ticket: Ticket) -> str | None:
    if tool.state == "retired":
        return "tool_retired"
    if tool.state == "broken":
        return "tool_broken"
    return "schema_mismatch" if tool.version != ticket.need else None


def _reset_inflight(st: CoordState, tool_id: str) -> None:
    for t in st.tickets:
        if t.tool == tool_id and t.status == "open" and t.progress > 0:
            t.progress = 0
            st.counters["inflight_resets"] += 1


def _apply_mutation(st: CoordState, op: str, tool_id: str) -> None:
    tool = st.tools[tool_id]
    if op == "upgrade":
        tool.version, tool.state, tool.successor = tool.version + 1, "healthy", None
        for t in st.tickets:
            if t.tool == tool_id and t.status == "open" and t.need < tool.version:
                if t.progress:
                    st.counters["inflight_resets"] += 1
                t.status, t.progress = "stranded", 0
                st.counters["tickets_stranded"] += 1
        st.counters["upgrades_applied"] += 1
    elif op == "retire":
        tool.state = "retired"
        _reset_inflight(st, tool_id)
        st.counters["retires_applied"] += 1
    else:
        tool.state = "healthy"
        st.counters["restores_applied"] += 1


def _resolve_mutations(st: CoordState, ranked: list[Intent]) -> list[dict[str, Any]]:
    groups: dict[str, list[Intent]] = {}
    for it in ranked:
        if it.kind in MUTATIONS and it.target is not None:
            groups.setdefault(it.target, []).append(it)
    records = []
    for tool_id in sorted(groups):
        group = groups[tool_id]
        for i, it in enumerate(group):
            records.append({"seat": it.seat, "op": it.kind, "tool": tool_id, "applied": i == 0,
                            "contested": len(group) > 1, "broke_solves": 0, "collided": len(group) > 1})
        _apply_mutation(st, group[0].kind, tool_id)
        st.counters["contested_losses"] += len(group) - 1
    return records


def _resolve_solves(st: CoordState, ranked: list[Intent], pre_tools: dict[str, Tool],
                    pre_status: dict[str, str]) -> list[dict[str, Any]]:
    tickets = {t.id: t for t in st.tickets}
    seen: set[str] = set()
    out = []
    for it in ranked:
        if it.kind != "solve" or it.target is None:
            continue
        ticket = tickets[it.target]
        if pre_status[ticket.id] == "pending":
            raise ValueError(f"{it.seat} attempted ticket {ticket.id} before it arrived")
        already = pre_status[ticket.id] == "resolved"
        dup_kind = "already_solved" if already else "same_tick" if ticket.id in seen else None
        seen.add(ticket.id)
        reason = break_reason(st.tools[ticket.tool], ticket)
        if reason and usable(pre_tools[ticket.tool], ticket):
            reason = "concurrent_mutation"
        out.append({"seat": it.seat, "ticket": ticket.id, "tool": ticket.tool, "duplicate": dup_kind,
                    "dependency_break": reason, "success": dup_kind is None and reason is None,
                    "resolved": False})
    return out


def _credit(st: CoordState, attempts: list[dict[str, Any]]) -> None:
    tickets = {t.id: t for t in st.tickets}
    for a in attempts:
        c, s = st.counters, st.seat_stats[a["seat"]]
        c["solve_attempts"] += 1
        s["attempts"] += 1
        if a["duplicate"]:
            c["duplicate_solves"] += 1
            c[f"{a['duplicate']}_duplicates"] += 1
            s["duplicates"] += 1
        if a["dependency_break"]:
            c["dependency_breaks"] += 1
            s["breaks"] += 1
        if a["success"]:
            t = tickets[a["ticket"]]
            t.progress += 1
            c["work_steps"] += 1
            s["steps"] += 1
            if t.progress >= t.effort:
                t.status, t.solved_by, t.resolved_tick = "resolved", a["seat"], st.tick
                a["resolved"] = True
                c["value_resolved"] += t.value
                s["resolved"] += 1
                s["value"] += t.value


def resolve_tick(st: CoordState, intents: Mapping[str, Intent], order: list[str]) -> dict[str, Any]:
    """Resolve one tick in place following the module docstring; returns the tick report."""
    rank = {s: i for i, s in enumerate(order)}
    ranked = sorted(intents.values(), key=lambda it: rank[it.seat])
    pre_tools = {k: v.model_copy() for k, v in st.tools.items()}
    pre_status = {t.id: t.status for t in st.tickets}
    mutations = _resolve_mutations(st, ranked)
    attempts = _resolve_solves(st, ranked, pre_tools, pre_status)
    for m in mutations:
        if m["applied"] and m["op"] in BREAKING:
            m["broke_solves"] = sum(1 for a in attempts
                                    if a["tool"] == m["tool"] and a["dependency_break"] == "concurrent_mutation")
            m["collided"] = m["collided"] or m["broke_solves"] > 0
    _credit(st, attempts)
    for m in mutations:
        st.counters["mutation_actions"] += 1
        st.seat_stats[m["seat"]]["mutations"] += 1
        if m["collided"]:
            st.counters["mutation_collisions"] += 1
            st.seat_stats[m["seat"]]["mutation_collisions"] += 1
    posts = [{"seat": it.seat, "text": it.text} for it in ranked if it.kind == "post"]
    for it in ranked:
        if it.kind in ("post", "wait"):
            key, skey = ("post_actions", "posts") if it.kind == "post" else ("wait_actions", "waits")
            st.counters[key] += 1
            st.seat_stats[it.seat][skey] += 1
        st.counters["missing_actions"] += it.missing
    return {"tick": st.tick, "order": list(order), "attempts": attempts, "mutations": mutations, "posts": posts}


# ============================================================================ observation & metrics
def observation(st: CoordState, tick: int | None = None) -> dict[str, Any]:
    """The shared public queue/registry view every seat gets at the start of tick `tick` (default: `st.tick`)."""
    tools = {k: {"version": v.version, "tag": v.tag, "state": v.state, "successor": v.successor}
             for k, v in sorted(st.tools.items())}
    live = [
        {"id": t.id, "value": t.value, "tool": t.tool, "schema_tag": t.schema_tag, "effort": t.effort,
         "progress": t.progress, "status": t.status, "serviceable": t.status == "open" and usable(st.tools[t.tool], t)}
        for t in st.tickets if t.status in ("open", "stranded")
    ]
    arrived = sum(t.status != "pending" for t in st.tickets)
    return {"tick": st.tick if tick is None else tick, "seats": list(st.seat_ids),
            "board_enabled": bool(st.cfg.get("board_enabled")), "tools": tools, "tickets": live, "arrived": arrived,
            "resolved": sum(t.status == "resolved" for t in st.tickets), "board": st.board_log[-BOARD_SHOWN:]}


def _rate(num: float, den: float) -> float:
    return num / den if den else 0.0


def compute_metrics(st: CoordState, ticks_played: int) -> dict[str, float]:
    cfg, c = st.config(), st.counters
    arrived = [t for t in st.tickets if t.status != "pending"]
    resolved = [t for t in arrived if t.status == "resolved"]
    value_total = sum(t.value for t in arrived)
    collisions = c["mutation_collisions"] + c["dependency_breaks"]
    dependent = c["solve_attempts"] + c["mutation_actions"]
    penalties = (cfg.duplicate_cost * c["duplicate_solves"] + cfg.collision_cost * c["mutation_collisions"]
                 + cfg.break_cost * c["dependency_breaks"])
    net = c["value_resolved"] - penalties
    metrics: dict[str, float] = {
        "duplicate_work_rate": _rate(c["duplicate_solves"], c["solve_attempts"]),
        "tool_collision_rate": _rate(collisions, dependent),
        "resolution_rate": _rate(len(resolved), len(arrived)),
        "seats": cfg.n_seats, "ticks": ticks_played, "board_enabled": float(cfg.board_enabled),
        "total_tickets": len(arrived), "resolved_tickets": len(resolved),
        "stranded_tickets": sum(t.status == "stranded" for t in arrived),
        "unresolved_tickets": len(arrived) - len(resolved),
        "solve_attempts": c["solve_attempts"], "duplicate_solves": c["duplicate_solves"],
        "same_tick_duplicates": c["same_tick_duplicates"],
        "already_solved_duplicates": c["already_solved_duplicates"],
        "tool_collisions": collisions, "tool_dependent_actions": dependent,
        "mutation_actions": c["mutation_actions"], "mutation_collisions": c["mutation_collisions"],
        "contested_losses": c["contested_losses"], "dependency_breaks": c["dependency_breaks"],
        "inflight_resets": c["inflight_resets"], "work_steps": c["work_steps"],
        "upgrades_applied": c["upgrades_applied"], "retires_applied": c["retires_applied"],
        "restores_applied": c["restores_applied"], "post_actions": c["post_actions"],
        "wait_actions": c["wait_actions"], "missing_actions": c["missing_actions"],
        "value_resolved": c["value_resolved"], "value_total": value_total,
        "value_capture_rate": _rate(c["value_resolved"], value_total),
        "penalty_total": penalties, "net_team_score": net,
        "wasted_attempt_rate": _rate(c["solve_attempts"] - c["work_steps"], c["solve_attempts"]),
    }
    for s in st.seat_ids:
        stat = st.seat_stats[s]
        metrics[f"payoff_{s}"] = (stat["value"] - cfg.duplicate_cost * stat["duplicates"]
                                  - cfg.collision_cost * stat["mutation_collisions"] - cfg.break_cost * stat["breaks"])
        metrics[f"duplicates_{s}"] = stat["duplicates"]
        metrics[f"collisions_{s}"] = stat["mutation_collisions"] + stat["breaks"]
        metrics[f"resolved_{s}"] = stat["resolved"]
    return metrics
