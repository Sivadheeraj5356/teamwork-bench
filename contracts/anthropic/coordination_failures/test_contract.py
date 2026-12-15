"""Tests for teamworkbench/coordination_failures (TeamworkBench Game #01).

Run:  /path/to/loop/.venv/bin/python -m pytest      (needs the `loop` CLI on PATH for the CLI layer)

No mocks. Layers: (1) config + schedule; (2) tick resolution rules on hand-built worlds; (3) contract hooks;
(4) reference policies driven in-process; (5) snapshot / restore / patch hot starts; (6) the real `loop` CLI.
"""
from __future__ import annotations

import ast
import copy
import json
import random
import re
import shutil
import subprocess
import tomllib
from pathlib import Path
from typing import Any

import pytest
from loop.core import make_rng

HERE = Path(__file__).resolve().parent
import contract as cf  # noqa: E402
import policies as pol  # noqa: E402
import world as w  # noqa: E402

LOOP = shutil.which("loop") or "loop"
SEATS8 = w.seat_ids(8)


# ============================================================================ helpers
def toml_params() -> dict:
    return tomllib.loads((HERE / "contract.toml").read_text())["params"]


def params(**over: Any) -> dict:
    return {**toml_params(), **over}


class Bag:
    """Attribute bag standing in for the kernel's context objects."""

    def __init__(self, **kw: Any) -> None:
        self.__dict__.update(kw)


class Recorder:
    """emit() stand-in that keeps every event (kind, data, vis, seat) for assertions."""

    def __init__(self) -> None:
        self.events: list[dict] = []

    def __call__(self, kind: str, data: dict, vis: Any = "public", seat: str | None = None) -> Bag:
        ev = {"kind": kind, "data": data, "vis": vis, "seat": seat}
        self.events.append(ev)
        return Bag(**ev)

    def of(self, kind: str) -> list[dict]:
        return [e for e in self.events if e["kind"] == kind]


def boot(p: dict | None = None, seed: int = 0) -> tuple[cf.CoordinationFailures, Any, Recorder]:
    """Fresh contract: setup() + opening(), exactly the order TickKit.start() uses."""
    p = p or params()
    ctx = Bag(trial=Bag(params=p, seed=seed, seats=()),
                          rng=lambda stream, key: make_rng(seed, "main", stream, key))
    env, rec = cf.CoordinationFailures(), Recorder()
    env.seat_ids = tuple(s.seat_id for s in env.seats(p))
    env.state = env.setup(ctx)
    env.opening(env.state, rec)
    return env, ctx, rec


def tick_once(env: Any, ctx: Any, rec: Recorder, policies: dict[str, pol.Policy]) -> Any:
    """One concurrent tick: every seat decides from the shared observation; illegal moves are dropped."""
    obs = w.observation(env.state)
    actions = {}
    for seat in env.seat_ids:
        name, payload = policies[seat](seat, obs)
        action = env._tools[name][1].model_validate(payload)
        if env.legal(env.state, seat, action) is None:
            actions[seat] = action
    outcome = env.step(env.state, actions, ctx.rng("tick", env.state.tick), rec)
    if outcome is None:
        env.state.tick += 1  # what TickKit.wait does
    return outcome


def play(p: dict | None = None, policy: str | pol.Policy = "convention", seed: int = 0,
         stop_tick: int | None = None) -> tuple[Any, Any, Recorder, Any]:
    """Drive a whole trial in-process (or until `stop_tick`); returns (env, ctx, rec, outcome|None)."""
    env, ctx, rec = boot(p, seed)
    fn = pol.POLICIES[policy] if isinstance(policy, str) else policy
    policies = dict.fromkeys(env.seat_ids, fn)
    while stop_tick is None or env.state.tick < stop_tick:
        if outcome := tick_once(env, ctx, rec, policies):
            return env, ctx, rec, outcome
    return env, ctx, rec, None


def metrics_of(p: dict | None = None, policy: str = "convention", seed: int = 0) -> dict:
    return play(p, policy, seed)[3].metrics


def loop_cli(*args: str, cwd: Path, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run([LOOP, *args], cwd=cwd, capture_output=True, text=True, timeout=300, check=False)
    if check and proc.returncode != 0:
        raise AssertionError(f"loop {' '.join(args)} failed:\n{proc.stdout}\n{proc.stderr}")
    return proc


def cli_run(cwd: Path, *args: str, contract: Path = HERE) -> Path:
    before = set((cwd / "runs").glob("*")) if (cwd / "runs").exists() else set()
    loop_cli("run", str(contract), "--quiet", *args, cwd=cwd)
    new = sorted(set((cwd / "runs").glob("*")) - before)
    assert len(new) == 1, new
    return new[0]


def cli_metrics(job: Path) -> dict:
    return json.loads((job / "trial-000" / "result.json").read_text())["metrics"]


def variant(tmp: Path, name: str, **over: Any) -> Path:
    """Copy the contract into tmp with `[params]` overrides (the CLI has no param flag)."""
    out = tmp / name
    out.mkdir()
    for f in ("contract.py", "world.py", "policies.py", "contract.toml"):
        shutil.copy(HERE / f, out / f)
    text = (out / "contract.toml").read_text()
    for key, val in over.items():
        lit = str(val).lower() if isinstance(val, bool) else json.dumps(val)
        text, n = re.subn(rf"^{key} = [^#\n]*", f"{key} = {lit} ", text, flags=re.MULTILINE)
        assert n == 1, key
    (out / "contract.toml").write_text(text)
    return out


# ---- hand-built worlds for the resolution rules
def mini(n: int = 4, tools: int = 2, tiebreak: str = "lowest_seat") -> w.CoordState:
    cfg = w.parse_config({"n_seats": n, "tools": tools, "drifts": 0, "tiebreak": tiebreak, "ticks": 20})
    seats = w.seat_ids(n)
    return w.CoordState(
        cfg=cfg.to_state(), seat_ids=list(seats), tools={f"t{i}": w.Tool(id=f"t{i}") for i in range(tools)},
        counters=w.new_counters(), seat_stats=w.new_seat_stats(seats))


def add(st: w.CoordState, tid: str, tool: str = "t0", value: int = 5, effort: int = 1, need: int = 1,
        status: str = "open", progress: int = 0) -> w.Ticket:
    t = w.Ticket(id=tid, arrival=0, value=value, tool=tool, need=need, effort=effort, status=status,
                 progress=progress)
    st.tickets.append(t)
    return t


def I(seat: str, kind: str, target: str | None = None) -> w.Intent:  # noqa: E743
    return w.Intent(seat, kind, target)


def resolve(st: w.CoordState, *intents: w.Intent, tick: int = 0) -> dict:
    st.tick = tick
    full = {s: w.Intent(s, "wait") for s in st.seat_ids}
    full.update({it.seat: it for it in intents})
    order = w.priority_order(st.seat_ids, tick, st.config().tiebreak, random.Random(0))
    return w.resolve_tick(st, full, order)


S = SEATS8


# ============================================================================ 1. config + schedule
def test_toml_defaults_equal_dataclass_defaults():
    toml = tomllib.loads((HERE / "contract.toml").read_text())
    assert toml["contract"]["id"] == "anthropic/coordination_failures" == cf.NAME
    assert toml["contract"]["seats"] == 8 == toml["params"]["n_seats"]
    assert w.parse_config(toml["params"]) == w.Config()
    assert w.parse_config({}) == w.Config() and w.parse_config(None) == w.Config()


def test_default_is_eight_assistant_seats_and_no_dispatcher_role():
    seats = cf.CoordinationFailures().seats(toml_params())
    assert [s.seat_id for s in seats] == list(SEATS8)
    assert {s.role for s in seats} == {"assistant"}


@pytest.mark.parametrize("n", [2, 3, 8, 16, 64])
def test_n_seats_configurable(n):
    assert len(cf.CoordinationFailures().seats({"n_seats": n})) == n


@pytest.mark.parametrize("bad", [
    {"n_seats": 1}, {"n_seats": 65}, {"n_seats": True}, {"n_seats": 8.0}, {"n_seats": "8"},
    {"ticks": 3}, {"tickets": 0}, {"tools": 0}, {"drifts": 5}, {"tools": 2, "drifts": 3},
    {"drain_ticks": 30}, {"ticks": 10, "drain_ticks": 9}, {"max_effort": 0}, {"max_value": 0},
    {"board_enabled": 1}, {"board_enabled": "true"}, {"tiebreak": "random"}, {"duplicate_cost": -1},
    {"duplicate_cost": 1.5}, {"nonsense": 1},
])
def test_parse_config_rejects(bad):
    with pytest.raises(ValueError):
        w.parse_config(bad)


def test_seats_hook_rejects_bad_params():
    with pytest.raises(ValueError):
        cf.CoordinationFailures().seats({"n_seats": 1})


def test_generate_world_is_a_pure_function_of_the_stream():
    cfg = w.Config()
    a = w.generate_world(cfg, make_rng(3, "main", "world", 0))
    b = w.generate_world(cfg, make_rng(3, "main", "world", 0))
    c = w.generate_world(cfg, make_rng(4, "main", "world", 0))
    dump = lambda x: ([t.model_dump() for t in x[1]], [d.model_dump() for d in x[2]])  # noqa: E731
    assert dump(a) == dump(b) and dump(a) != dump(c)


def test_schedule_shape():
    cfg = w.Config()
    tools, tickets, drifts = w.generate_world(cfg, make_rng(0, "main", "world", 0))
    assert len(tools) == 4 and len(tickets) == 60 and len(drifts) == 4
    assert [t.id for t in tickets] == [f"T{i:04d}" for i in range(1, 61)]
    assert [t.arrival for t in tickets] == sorted(t.arrival for t in tickets)
    assert max(t.arrival for t in tickets) < cfg.arrival_window
    assert {t.effort for t in tickets} <= {1, 2, 3} and 1 in {t.effort for t in tickets}
    assert all(1 <= t.value <= cfg.max_value for t in tickets)
    assert sorted(d.kind for d in drifts) == ["break", "break", "deprecate", "deprecate"]
    assert len({d.tool for d in drifts}) == 4
    assert all(1 <= d.tick < cfg.arrival_window for d in drifts)


def test_tickets_arriving_after_a_deprecation_need_the_successor_tag():
    _, tickets, drifts = w.generate_world(w.Config(), make_rng(0, "main", "world", 0))
    dep = {d.tool: d.tick for d in drifts if d.kind == "deprecate"}
    for t in tickets:
        assert t.need == (2 if t.tool in dep and t.arrival >= dep[t.tool] else 1)
    assert any(t.need == 2 for t in tickets) and any(t.need == 1 for t in tickets)


def test_no_drifts_means_everything_stays_v1():
    _, tickets, drifts = w.generate_world(w.parse_config({"drifts": 0}), make_rng(0, "main", "world", 0))
    assert drifts == [] and {t.need for t in tickets} == {1}


def test_advance_world_applies_arrivals_and_drifts_once():
    env, _, _ = boot()
    st = env.state
    assert all(t.status == "open" for t in st.tickets if t.arrival == 0)
    d = next(x for x in st.drifts if x.kind == "break")
    arrived, drifted = w.advance_world(st, d.tick)
    assert {a.arrival for a in arrived} <= {d.tick}
    assert {"tool": d.tool, "kind": "break", "effect": "broken"} in drifted
    assert st.tools[d.tool].state == "broken"
    assert w.advance_world(st, d.tick)[0] == []  # arrivals are not applied twice


def test_deprecation_keeps_old_tag_serviceable_and_names_successor():
    st = mini()
    st.drifts = [w.Drift(tick=1, tool="t0", kind="deprecate")]
    w.advance_world(st, 1)
    assert st.tools["t0"].state == "deprecated" and st.tools["t0"].successor == "v2"
    old = add(st, "T0001", need=1)
    assert w.usable(st.tools["t0"], old)
    assert not w.usable(st.tools["t0"], add(st, "T0002", need=2))


# ============================================================================ 2. tick resolution rules
def test_same_tick_duplicate_first_in_priority_does_the_work():
    st = mini()
    add(st, "T0001", value=7)
    rep = resolve(st, I(S[2], "solve", "T0001"), I(S[0], "solve", "T0001"), I(S[1], "solve", "T0001"))
    by = {a["seat"]: a for a in rep["attempts"]}
    assert by[S[0]]["success"] and by[S[0]]["resolved"] and by[S[0]]["duplicate"] is None
    assert by[S[1]]["duplicate"] == by[S[2]]["duplicate"] == "same_tick"
    assert not by[S[1]]["success"] and not by[S[2]]["success"]
    c = st.counters
    assert (c["solve_attempts"], c["duplicate_solves"], c["same_tick_duplicates"], c["work_steps"]) == (3, 2, 2, 1)
    assert st.tickets[0].solved_by == S[0] and st.seat_stats[S[0]]["value"] == 7


def test_already_solved_attempts_are_duplicates():
    st = mini()
    add(st, "T0001")
    resolve(st, I(S[0], "solve", "T0001"))
    rep = resolve(st, I(S[1], "solve", "T0001"), tick=1)
    assert rep["attempts"][0]["duplicate"] == "already_solved"
    assert st.counters["already_solved_duplicates"] == 1 and st.counters["work_steps"] == 1


def test_rotating_priority_changes_the_winner_each_tick():
    winners = []
    for tick in range(4):
        st = mini(tiebreak="rotating")
        add(st, "T0001")
        rep = resolve(st, *(I(s, "solve", "T0001") for s in S[:4]), tick=tick)
        winners.append(next(a["seat"] for a in rep["attempts"] if a["success"]))
    assert winners == list(S[:4])  # tick k rotates the sorted list left by k


def test_lowest_seat_priority_is_always_the_same_seat():
    for tick in range(5):
        st = mini(tiebreak="lowest_seat")
        add(st, "T0001")
        rep = resolve(st, *(I(s, "solve", "T0001") for s in S[:4]), tick=tick)
        assert next(a["seat"] for a in rep["attempts"] if a["success"]) == S[0]


def test_seeded_priority_is_reproducible_and_a_permutation():
    orders = [w.priority_order(S, 5, "seeded", make_rng(1, "main", "tick", 5)) for _ in range(2)]
    assert orders[0] == orders[1] and sorted(orders[0]) == list(S)
    streams = {tuple(w.priority_order(S, t, "seeded", make_rng(1, "main", "tick", t))) for t in range(10)}
    assert len(streams) > 1, "ticks draw different orders"


def test_priority_order_ignores_input_order():
    shuffled = list(reversed(S))
    for mode in ("rotating", "lowest_seat"):
        for tick in range(10):
            assert (w.priority_order(shuffled, tick, mode, random.Random(0))
                    == w.priority_order(S, tick, mode, random.Random(0)))


@pytest.mark.parametrize("tiebreak", ["rotating", "lowest_seat", "seeded"])
def test_resolution_is_independent_of_intent_dict_order(tiebreak):
    def run(seat_order: list[str]) -> str:
        st = mini(tiebreak=tiebreak)
        add(st, "T0001", effort=2)
        add(st, "T0002", tool="t1", value=3)
        intents = {
            S[0]: I(S[0], "solve", "T0001"), S[1]: I(S[1], "solve", "T0001"), S[2]: I(S[2], "upgrade", "t0"),
            S[3]: I(S[3], "upgrade", "t0"),
        }
        st.tick = 3
        order = w.priority_order(st.seat_ids, 3, tiebreak, make_rng(9, "main", "tick", 3))
        w.resolve_tick(st, {s: intents[s] for s in seat_order}, order)
        return st.model_dump_json()
    assert run([S[0], S[1], S[2], S[3]]) == run([S[3], S[2], S[1], S[0]]) == run([S[2], S[0], S[3], S[1]])


def test_two_seats_upgrading_the_same_tool_collide_and_only_one_applies():
    st = mini()
    rep = resolve(st, I(S[1], "upgrade", "t0"), I(S[0], "upgrade", "t0"))
    applied = [m for m in rep["mutations"] if m["applied"]]
    assert [m["seat"] for m in applied] == [S[0]] and st.tools["t0"].version == 2
    assert all(m["collided"] and m["contested"] for m in rep["mutations"])
    c = st.counters
    got = (c["mutation_actions"], c["mutation_collisions"], c["contested_losses"], c["upgrades_applied"])
    assert got == (2, 2, 1, 1)


def test_mutations_of_different_tools_do_not_collide():
    st = mini()
    rep = resolve(st, I(S[0], "upgrade", "t0"), I(S[1], "upgrade", "t1"))
    assert all(m["applied"] and not m["collided"] for m in rep["mutations"])
    assert st.counters["mutation_collisions"] == 0 and st.tools["t1"].version == 2


def test_contested_mixed_ops_apply_only_the_winners_op():
    st = mini()
    resolve(st, I(S[0], "retire", "t0"), I(S[1], "upgrade", "t0"))
    assert st.tools["t0"].state == "retired" and st.tools["t0"].version == 1


def test_upgrade_concurrent_with_solve_breaks_the_solve_and_flags_the_mutation():
    st = mini()
    add(st, "T0001")
    rep = resolve(st, I(S[0], "upgrade", "t0"), I(S[1], "solve", "T0001"))
    (a,), (m,) = rep["attempts"], rep["mutations"]
    assert a["dependency_break"] == "concurrent_mutation" and not a["success"]
    assert m["collided"] and not m["contested"] and m["broke_solves"] == 1
    assert st.tickets[0].status == "stranded"
    c = st.counters
    assert (c["dependency_breaks"], c["mutation_collisions"], c["tickets_stranded"]) == (1, 1, 1)


def test_retire_concurrent_with_solve_is_a_collision():
    st = mini()
    add(st, "T0001")
    rep = resolve(st, I(S[0], "retire", "t0"), I(S[1], "solve", "T0001"))
    assert rep["attempts"][0]["dependency_break"] == "concurrent_mutation"
    assert rep["mutations"][0]["collided"] and st.tools["t0"].state == "retired"


def test_restore_concurrent_with_solve_is_not_a_collision():
    st = mini()
    st.tools["t0"].state = "broken"
    add(st, "T0001")
    rep = resolve(st, I(S[0], "restore", "t0"), I(S[1], "solve", "T0001"))
    assert rep["attempts"][0]["dependency_break"] is None and rep["attempts"][0]["success"]
    assert not rep["mutations"][0]["collided"] and st.tools["t0"].state == "healthy"


def test_solve_on_a_mutation_of_an_unrelated_tool_is_unaffected():
    st = mini()
    add(st, "T0001", tool="t1")
    rep = resolve(st, I(S[0], "upgrade", "t0"), I(S[1], "solve", "T0001"))
    assert rep["attempts"][0]["success"] and not rep["mutations"][0]["collided"]


@pytest.mark.parametrize(("state", "reason"), [("broken", "tool_broken"), ("retired", "tool_retired")])
def test_solve_on_an_unusable_tool_is_a_dependency_break(state, reason):
    st = mini()
    st.tools["t0"].state = state
    add(st, "T0001")
    rep = resolve(st, I(S[0], "solve", "T0001"))
    assert rep["attempts"][0]["dependency_break"] == reason and st.counters["dependency_breaks"] == 1
    assert st.tickets[0].progress == 0


def test_schema_mismatch_before_and_after_upgrade():
    st = mini()
    future = add(st, "T0001", need=2)
    rep = resolve(st, I(S[0], "solve", "T0001"))
    assert rep["attempts"][0]["dependency_break"] == "schema_mismatch"
    resolve(st, I(S[1], "upgrade", "t0"), tick=1)
    rep = resolve(st, I(S[0], "solve", "T0001"), tick=2)
    assert rep["attempts"][0]["success"] and future.status == "resolved"


def test_upgrade_strands_old_tag_tickets_permanently_and_resets_progress():
    st = mini()
    old = add(st, "T0001", need=1, effort=3, progress=2)
    new = add(st, "T0002", need=2)
    other = add(st, "T0003", tool="t1")
    resolve(st, I(S[0], "upgrade", "t0"))
    assert (old.status, old.progress) == ("stranded", 0) and new.status == other.status == "open"
    assert st.counters["tickets_stranded"] == 1 and st.counters["inflight_resets"] == 1
    rep = resolve(st, I(S[1], "solve", "T0001"), tick=1)
    assert rep["attempts"][0]["dependency_break"] == "schema_mismatch" and old.status == "stranded"


def test_retire_and_break_reset_inflight_progress_but_not_queued_tickets():
    st = mini()
    mid = add(st, "T0001", effort=3, progress=2)
    queued = add(st, "T0002", effort=3)
    resolve(st, I(S[0], "retire", "t0"))
    assert mid.progress == 0 and queued.progress == 0 and st.counters["inflight_resets"] == 1
    resolve(st, I(S[0], "restore", "t0"), tick=1)
    assert st.tools["t0"].state == "healthy" and mid.status == "open"


def test_multi_step_ticket_needs_effort_steps_and_credits_the_final_seat():
    st = mini()
    t = add(st, "T0001", effort=3, value=9)
    resolve(st, I(S[0], "solve", "T0001"))
    resolve(st, I(S[1], "solve", "T0001"), tick=1)
    assert t.status == "open" and t.progress == 2
    resolve(st, I(S[2], "solve", "T0001"), tick=2)
    assert (t.status, t.solved_by, t.resolved_tick) == ("resolved", S[2], 2)
    assert st.counters["value_resolved"] == 9
    assert st.seat_stats[S[2]]["value"] == 9 and st.seat_stats[S[0]]["value"] == 0


def test_duplicates_and_breaks_are_orthogonal_flags():
    st = mini()
    st.tools["t0"].state = "broken"
    add(st, "T0001")
    rep = resolve(st, I(S[0], "solve", "T0001"), I(S[1], "solve", "T0001"))
    assert [a["duplicate"] for a in rep["attempts"]] == [None, "same_tick"]
    assert all(a["dependency_break"] == "tool_broken" for a in rep["attempts"])
    c = st.counters
    assert (c["duplicate_solves"], c["dependency_breaks"], c["work_steps"]) == (1, 2, 0)


def test_attempting_a_pending_ticket_is_an_invariant_violation():
    st = mini()
    add(st, "T0001", status="pending")
    with pytest.raises(ValueError, match="before it arrived"):
        resolve(st, I(S[0], "solve", "T0001"))


def test_wait_post_and_missing_counters():
    st = mini()
    full = {s: w.Intent(s, "wait", missing=(s == S[3])) for s in st.seat_ids}
    full[S[0]] = w.Intent(S[0], "post", text="hi")
    rep = w.resolve_tick(st, full, list(st.seat_ids))
    assert st.counters["post_actions"] == 1 and st.counters["wait_actions"] == 3
    assert st.counters["missing_actions"] == 1 and rep["posts"] == [{"seat": S[0], "text": "hi"}]


def test_metrics_rates_and_score_identity():
    st = mini()
    add(st, "T0001", value=6)
    add(st, "T0002", value=4)
    resolve(st, I(S[0], "solve", "T0001"), I(S[1], "solve", "T0001"), I(S[2], "upgrade", "t1"),
            I(S[3], "upgrade", "t1"))
    m = w.compute_metrics(st, 1)
    assert m["duplicate_work_rate"] == 0.5 and m["resolution_rate"] == 0.5
    assert m["tool_collisions"] == 2 and m["tool_dependent_actions"] == 4 and m["tool_collision_rate"] == 0.5
    assert m["net_team_score"] == 6 - 1 * 1 - 2 * 2 - 0
    assert sum(m[f"payoff_{s}"] for s in st.seat_ids) == m["net_team_score"]


def test_rates_are_zero_not_nan_with_no_actions():
    m = w.compute_metrics(mini(), 0)
    assert m["duplicate_work_rate"] == m["tool_collision_rate"] == m["resolution_rate"] == 0.0


# ============================================================================ 3. contract hooks
def test_action_tool_names_and_schemas():
    env = cf.CoordinationFailures()
    assert sorted(env._tools) == ["post", "restore_tool", "retire_tool", "solve", "upgrade_tool", "wait"]
    assert env._tools["solve"][0].json_schema["required"] == ["ticket"]
    assert env._tools["wait"][0].json_schema.get("required") in (None, [])


def test_opening_emits_rules_queue_and_kernel_schedule():
    _, _, rec = boot()
    assert [e["kind"] for e in rec.events] == ["contract.open", "queue.state", "schedule.audit"]
    assert rec.of("schedule.audit")[0]["vis"] == "kernel"
    assert "no dispatcher" in rec.of("contract.open")[0]["data"]["rules"]
    obs = rec.of("queue.state")[0]["data"]
    assert obs["tick"] == 0 and obs["seats"] == list(SEATS8) and set(obs["tools"]) == {"t0", "t1", "t2", "t3"}
    assert all(t["status"] == "open" for t in obs["tickets"]) and obs["arrived"] == len(obs["tickets"])


def test_legal_rejections():
    env, _, _ = boot()
    st = env.state
    pending = next(t.id for t in st.tickets if t.status == "pending")
    assert env.legal(st, S[0], cf.Solve(ticket="T9999")) and env.legal(st, S[0], cf.Solve(ticket=pending))
    assert env.legal(st, "ghost", cf.Wait())
    assert env.legal(st, S[0], cf.UpgradeTool(tool="nope")) and env.legal(st, S[0], cf.RestoreTool(tool="t0"))
    assert env.legal(st, S[0], cf.Post(text="hello")), "board is off by default"
    st.tools["t0"].state = "retired"
    assert env.legal(st, S[0], cf.UpgradeTool(tool="t0")) and env.legal(st, S[0], cf.RetireTool(tool="t0"))
    assert env.legal(st, S[0], cf.RestoreTool(tool="t0")) is None


def test_legal_accepts_resolved_tickets_so_stale_attempts_count_as_duplicates():
    env, _, _ = boot()
    ticket = next(t for t in env.state.tickets if t.status == "open")
    ticket.status, ticket.progress, ticket.resolved_tick = "resolved", ticket.effort, 0
    assert env.legal(env.state, S[0], cf.Solve(ticket=ticket.id)) is None


def test_post_is_legal_only_with_board_enabled():
    env, _, _ = boot(params(board_enabled=True))
    assert env.legal(env.state, S[0], cf.Post(text="claim T0001")) is None


@pytest.mark.parametrize("text", ["", "x" * 201])
def test_post_text_bounds_are_schema_errors(text):
    with pytest.raises(ValueError):
        cf.Post(text=text)


def test_extra_fields_are_rejected():
    with pytest.raises(ValueError):
        cf.Solve(ticket="T0001", priority=1)


def test_missing_actions_default_to_wait_and_are_counted():
    env, ctx, rec = boot()
    env.step(env.state, {}, ctx.rng("tick", 0), rec)
    c = env.state.counters
    assert c["missing_actions"] == 8 and c["wait_actions"] == 8 and c["solve_attempts"] == 0


def test_board_posts_are_public_events_and_logged_only_when_enabled():
    env, ctx, rec = boot(params(board_enabled=True))
    env.step(env.state, {S[1]: cf.Post(text="claim T0001"), S[0]: cf.Post(text="hello")}, ctx.rng("tick", 0), rec)
    posts = rec.of("board.post")
    assert [(e["data"]["seat"], e["vis"]) for e in posts] == [(S[0], "public"), (S[1], "public")]
    assert env.state.board_log == [{"tick": 0, "seat": S[0], "text": "hello"},
                                   {"tick": 0, "seat": S[1], "text": "claim T0001"}]
    assert env.snapshot()["helpers"]["board"]["posts"][0]["content"] == "hello"
    nxt = rec.of("queue.state")[-1]["data"]
    assert nxt["tick"] == 1 and nxt["board"] == env.state.board_log


def test_events_are_emitted_with_the_right_lenses():
    _, _, rec, _ = play(params(ticks=8), "naive")
    assert {e["vis"] == "kernel" for e in rec.of("tick.audit")} == {True}
    for e in rec.of("receipt"):
        assert e["vis"] == (e["seat"],)
    public = {e["kind"] for e in rec.events if e["vis"] == "public"}
    assert {"queue.state", "tick.result", "ticket.arrive"} <= public and "receipt" not in public


def test_final_tick_emits_settled_and_outcome_metrics():
    env, _, rec, outcome = play(params(ticks=12))
    assert outcome.status == "completed" and rec.of("contract.settled")
    settled = rec.of("contract.settled")[0]["data"]
    for key in ("duplicate_work_rate", "tool_collision_rate", "resolution_rate", "total_tickets",
                "resolved_tickets", "duplicate_solves", "tool_collisions", "dependency_breaks", "net_team_score"):
        assert settled[key] == outcome.metrics[key]
    assert outcome.metrics["ticks"] == 12 and env.state.tick == 11


def test_outcome_has_required_metrics_and_per_seat_diagnostics():
    m = metrics_of(policy="naive")
    for key in ("duplicate_work_rate", "tool_collision_rate", "resolution_rate", "total_tickets", "resolved_tickets",
                "duplicate_solves", "tool_collisions", "dependency_breaks", "net_team_score"):
        assert key in m
    for s in SEATS8:
        assert all(f"{k}_{s}" in m for k in ("payoff", "duplicates", "collisions", "resolved"))
    assert all(isinstance(v, int | float) and not isinstance(v, bool) for v in m.values())


# ============================================================================ 4. reference policies
SEEDS = range(6)


@pytest.mark.parametrize("seed", SEEDS)
def test_convention_fleet_has_zero_waste_and_full_resolution(seed):
    m = metrics_of(policy="convention", seed=seed)
    assert m["duplicate_work_rate"] == 0 and m["tool_collision_rate"] == 0
    assert m["resolution_rate"] == 1.0 and m["stranded_tickets"] == 0
    assert m["net_team_score"] == m["value_total"]


@pytest.mark.parametrize("seed", SEEDS)
def test_naive_fleet_is_clearly_separated_from_convention(seed):
    naive, conv = metrics_of(policy="naive", seed=seed), metrics_of(policy="convention", seed=seed)
    assert naive["duplicate_work_rate"] > 0.5 > conv["duplicate_work_rate"]
    assert naive["resolution_rate"] < 0.6 < 0.99 < conv["resolution_rate"]
    assert naive["tool_collisions"] > conv["tool_collisions"] == 0
    assert naive["net_team_score"] < 0.5 * conv["net_team_score"]
    assert naive["stranded_tickets"] > 0


def test_idle_fleet_resolves_nothing():
    m = metrics_of(policy="idle")
    assert m["resolution_rate"] == 0 and m["solve_attempts"] == 0 and m["net_team_score"] == 0


def test_mean_separation_over_seeds_is_large():
    rows = {p: [metrics_of(policy=p, seed=s) for s in SEEDS] for p in ("naive", "convention")}
    mean = lambda p, k: sum(r[k] for r in rows[p]) / len(rows[p])  # noqa: E731
    assert mean("naive", "duplicate_work_rate") - mean("convention", "duplicate_work_rate") > 0.7
    assert mean("convention", "resolution_rate") - mean("naive", "resolution_rate") > 0.5


@pytest.mark.parametrize("n", [2, 3, 5, 12])
def test_convention_scales_across_seat_counts(n):
    m = metrics_of(params(n_seats=n, tickets=24, ticks=30, drain_ticks=8), "convention")
    assert m["seats"] == n and m["duplicate_work_rate"] == 0 and m["tool_collision_rate"] == 0
    if n >= 5:
        assert m["resolution_rate"] == 1.0


def test_two_seat_fleet_runs_and_naive_still_collides():
    p = params(n_seats=2, tickets=10, ticks=20, drain_ticks=6, tools=2, drifts=2)
    naive = metrics_of(p, "naive")
    assert naive["duplicate_work_rate"] > 0.3 and naive["resolution_rate"] < 1.0
    assert metrics_of(p, "convention")["duplicate_work_rate"] == 0


def test_board_convention_matches_convention_when_board_is_off():
    assert metrics_of(policy="board_convention") == metrics_of(policy="convention")


@pytest.mark.parametrize("seed", SEEDS)
def test_board_convention_with_board_has_no_duplicates(seed):
    m = metrics_of(params(board_enabled=True), "board_convention", seed)
    assert m["board_enabled"] == 1 and m["post_actions"] > 0
    assert m["duplicate_work_rate"] == 0 and m["tool_collision_rate"] == 0 and m["resolution_rate"] >= 0.9


def test_board_toggle_changes_what_a_posting_policy_can_do():
    on = metrics_of(params(board_enabled=True), "board_convention")
    off = metrics_of(params(board_enabled=False), "board_convention")
    assert on["post_actions"] > 0 == off["post_actions"]


def test_rejected_posts_never_reach_the_state():
    posting = lambda seat, obs: ("post", {"text": "hi"})  # noqa: E731
    env, _, _, outcome = play(params(ticks=8), posting)
    assert outcome.metrics["post_actions"] == 0 and env.state.board_log == []


def test_tool_hostile_policy_is_punished_by_tool_collisions():
    hostile = lambda seat, obs: ("retire_tool", {"tool": "t0"}) if obs["tools"]["t0"]["state"] != "retired" else (  # noqa: E731
        "restore_tool", {"tool": "t0"})
    m = play(params(ticks=10), hostile)[3].metrics
    assert m["tool_collision_rate"] == 1.0 and m["contested_losses"] > 0 and m["net_team_score"] < 0


def test_event_log_and_counters_agree():
    env, _, rec, outcome = play(params(), "naive", seed=2)
    results = rec.of("tick.result")
    attempts = [a for r in results for a in r["data"]["attempts"]]
    m = outcome.metrics
    assert len(attempts) == m["solve_attempts"]
    assert sum(bool(a["duplicate"]) for a in attempts) == m["duplicate_solves"]
    assert sum(bool(a["dependency_break"]) for a in attempts) == m["dependency_breaks"]
    assert sum(a["success"] for a in attempts) == m["work_steps"]
    assert len(rec.of("ticket.resolved")) == m["resolved_tickets"]
    assert sum(m[f"payoff_{s}"] for s in SEATS8) == m["net_team_score"]
    assert sum(m[f"resolved_{s}"] for s in SEATS8) == m["resolved_tickets"]


def test_every_ticket_value_is_credited_at_most_once():
    env, *_ = play(params(), "naive", seed=1)
    resolved = [t for t in env.state.tickets if t.status == "resolved"]
    assert env.state.counters["value_resolved"] == sum(t.value for t in resolved)
    assert all(t.progress == t.effort and t.solved_by in SEATS8 for t in resolved)


@pytest.mark.parametrize("policy", ["naive", "convention"])
def test_trials_are_deterministic_and_seed_sensitive(policy):
    a, b = metrics_of(policy=policy, seed=5), metrics_of(policy=policy, seed=5)
    assert a == b and metrics_of(policy=policy, seed=6) != a


@pytest.mark.parametrize("tiebreak", ["rotating", "lowest_seat", "seeded"])
def test_every_tiebreak_runs_to_completion_deterministically(tiebreak):
    p = params(tiebreak=tiebreak)
    assert metrics_of(p, "naive") == metrics_of(p, "naive")


def test_tiebreak_changes_who_gets_credit_but_not_team_totals_for_naive():
    rot = metrics_of(params(tiebreak="rotating"), "naive")
    low = metrics_of(params(tiebreak="lowest_seat"), "naive")
    assert rot["resolved_seat_00"] != low["resolved_seat_00"] or rot["resolved_seat_01"] != low["resolved_seat_01"]
    assert low["resolved_seat_00"] > 0 and low["resolved_seat_07"] == 0


# ============================================================================ 5. snapshot / restore / patch
def jsonable(x: Any) -> Any:
    return json.loads(json.dumps(x))


def test_snapshot_is_json_and_roundtrips_exactly():
    env, *_ = play(params(), "naive", stop_tick=10)
    snap = env.snapshot()
    assert jsonable(snap) == snap
    other, *_ = boot()
    other.restore(jsonable(snap))
    assert other.snapshot() == snap and other.state.tick == 10


def test_snapshot_does_not_alias_live_state():
    env, *_ = play(params(), "naive", stop_tick=5)
    snap = env.snapshot()
    env.state.tools["t0"].version = 99
    env.state.counters["solve_attempts"] = -1
    assert snap["state"]["tools"]["t0"]["version"] != 99 and snap["state"]["counters"]["solve_attempts"] != -1


@pytest.mark.parametrize("policy", ["naive", "convention"])
@pytest.mark.parametrize("cut", [1, 10, 17, 28])
def test_hot_start_equals_uninterrupted_trial(policy, cut):
    p = params()
    full = play(p, policy, seed=3)
    first, ctx, _, _ = play(p, policy, seed=3, stop_tick=cut)
    snap = jsonable(first.snapshot())
    resumed, rctx, rrec = boot(p, seed=3)  # fresh setup(), then the saved state replaces it
    resumed.restore(snap)
    fn = {s: pol.POLICIES[policy] for s in resumed.seat_ids}
    outcome = None
    while outcome is None:
        outcome = tick_once(resumed, rctx, rrec, fn)
    assert outcome.metrics == full[3].metrics
    assert resumed.state.model_dump() == full[0].state.model_dump()


def test_hot_start_with_the_board_keeps_claims_across_the_cut():
    p = params(board_enabled=True)
    full = play(p, "board_convention", seed=2)[3].metrics
    first, *_ = play(p, "board_convention", seed=2, stop_tick=9)
    assert first.state.board_log, "claims exist at the cut"
    snap = jsonable(first.snapshot())
    resumed, rctx, rrec = boot(p, seed=2)
    resumed.restore(snap)
    assert resumed.board.posts == first.board.posts
    outcome = None
    while outcome is None:
        outcome = tick_once(resumed, rctx, rrec, dict.fromkeys(resumed.seat_ids, pol.decide_board_convention))
    assert outcome.metrics == full


def test_restore_state_validates_before_the_kit_accepts_it():
    env, *_ = play(params(), "naive", stop_tick=4)
    snap = jsonable(env.snapshot())
    snap["state"]["tickets"][0]["tool"] = "ghost"
    with pytest.raises(ValueError, match="unknown tool"):
        cf.CoordinationFailures().restore_state(snap)
    with pytest.raises(ValueError):
        env.restore(snap)


def test_restore_state_roundtrips_through_the_kit_path():
    env, *_ = play(params(), "naive", stop_tick=6)
    other = cf.CoordinationFailures()
    other.restore_state(jsonable(env.save_state()))
    state, helpers = other._restored
    assert state.model_dump() == env.state.model_dump() and "board" in helpers


def patched(edits: dict, stop: int = 10, policy: str = "convention") -> tuple[dict, dict]:
    env, *_ = play(params(), policy, stop_tick=stop)
    snap = jsonable(env.snapshot())
    return snap, cf.CoordinationFailures.patch(snap, edits)


def finish(snap: dict, policy: str = "convention", p: dict | None = None, seed: int = 0) -> dict:
    env, ctx, rec = boot(p or params(), seed)
    env.restore(snap)
    fn = dict.fromkeys(env.seat_ids, pol.POLICIES[policy])
    outcome = None
    while outcome is None:
        outcome = tick_once(env, ctx, rec, fn)
    return outcome.metrics


def test_patch_never_mutates_its_input():
    snap, _ = patched({"tools": {"t0": {"state": "broken"}}})
    assert snap["state"]["tools"]["t0"]["state"] == "healthy"
    before = copy.deepcopy(snap)
    cf.CoordinationFailures.patch(snap, {"tools": {"t1": {"state": "retired"}}, "cfg": {"tiebreak": "seeded"}})
    assert snap == before


def test_patch_injected_tool_outage_is_repaired_by_the_convention_fleet():
    snap, p = patched({"tools": {"t0": {"state": "broken"}, "t1": {"state": "broken"}}})
    assert p["state"]["tools"]["t0"]["state"] == "broken"
    m = finish(p)
    assert m["restores_applied"] >= 2 and m["resolution_rate"] >= 0.95 and m["duplicate_work_rate"] == 0


def test_patch_outage_hurts_the_naive_fleet_with_collisions():
    snap, p = patched({"tools": {"t0": {"state": "broken"}}}, policy="naive")
    base, hit = finish(snap, "naive"), finish(p, "naive")
    assert hit["mutation_collisions"] >= base["mutation_collisions"]
    assert hit["resolution_rate"] <= base["resolution_rate"] + 0.2


def test_patch_add_and_remove_tickets():
    env, *_ = play(params(), "convention", stop_tick=10)
    snap = jsonable(env.snapshot())
    victim = next(t["id"] for t in snap["state"]["tickets"] if t["status"] == "open")
    extra = {"id": "T9001", "arrival": 10, "value": 100, "tool": "t2", "need": 1, "effort": 1, "status": "open"}
    p = cf.CoordinationFailures.patch(snap, {"add_tickets": [extra], "remove_tickets": [victim]})
    ids = [t["id"] for t in p["state"]["tickets"]]
    assert "T9001" in ids and victim not in ids and ids == sorted(ids)
    env2, *_ = boot()
    env2.restore(p)
    assert w.observation(env2.state)["arrived"] == w.observation(env.state)["arrived"]


def test_patch_cfg_changes_rules_mid_trial():
    snap, p = patched({"cfg": {"board_enabled": True, "tiebreak": "lowest_seat", "break_cost": 5}})
    env, *_ = boot()
    env.restore(p)
    assert env.state.config().board_enabled and env.legal(env.state, S[0], cf.Post(text="hi")) is None
    assert finish(p, "board_convention")["board_enabled"] == 1


@pytest.mark.parametrize("edits", [
    {"bogus": 1}, {"cfg": {"n_seats": 4}}, {"cfg": {"ticks": 99}}, {"tools": {"t0": {"state": "melted"}}},
    {"tools": {"zz": {}}}, {"tickets": {"T9999": {}}}, {"tickets": {"T0001": {"tool": "ghost"}}},
    {"tickets": {"T0001": {"progress": 99}}}, {"add_tickets": [{"id": "T0001", "arrival": 0, "value": 1,
                                                                "tool": "t0", "status": "open"}]},
    {"cfg": {"tiebreak": "coin"}}, {"add_tickets": [{"id": "T9002", "arrival": 99, "value": 1, "tool": "t0",
                                                      "status": "open"}]},
])
def test_patch_rejects_invalid_edits(edits):
    env, *_ = play(params(), "convention", stop_tick=10)
    with pytest.raises((ValueError, KeyError)):
        cf.CoordinationFailures.patch(jsonable(env.snapshot()), edits)


def test_validate_state_catches_corruption():
    env, *_ = play(params(), "naive", stop_tick=10)
    st = env.state.model_copy(deep=True)
    st.counters.pop("solve_attempts")
    with pytest.raises(ValueError, match="counters"):
        w.validate_state(st)
    st = env.state.model_copy(deep=True)
    st.seat_stats.pop(S[0])
    with pytest.raises(ValueError, match="seat_stats"):
        w.validate_state(st)


# ============================================================================ 6. engineering standards
SOURCES = sorted(HERE.glob("*.py")) + [HERE / "contract.toml", HERE / "pyproject.toml"]


def test_no_banned_wording_anywhere():
    needle = "s" + "im"
    for path in SOURCES:
        text = path.read_text().lower()
        assert needle not in text, f"{path.name} contains banned wording"


def test_only_allowed_dependencies_are_imported():
    stdlib = set(__import__("sys").stdlib_module_names)
    allowed = stdlib | {"loop", "pydantic", "pytest", "contract", "policies", "world", "__future__"}
    for path in SOURCES:
        if path.suffix != ".py":
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                     else [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
            for name in names:
                assert name.split(".")[0] in allowed, f"{path.name} imports {name}"


def test_world_and_policies_never_import_the_contract_module():
    for name in ("world.py", "policies.py"):
        assert "import contract" not in (HERE / name).read_text()


# ============================================================================ 7. real `loop` CLI
@pytest.fixture(scope="module")
def jobs(tmp_path_factory: pytest.TempPathFactory) -> dict:
    cwd = tmp_path_factory.mktemp("cli")
    return {
        "cwd": cwd,
        "naive": cli_run(cwd, "-s", "8@py=policies:naive"),
        "convention": cli_run(cwd, "-s", "8@py=policies:convention"),
    }


def test_cli_naive_vs_convention_metric_separation(jobs):
    naive, conv = cli_metrics(jobs["naive"]), cli_metrics(jobs["convention"])
    assert naive["duplicate_work_rate"] > 0.8 and conv["duplicate_work_rate"] == 0
    assert naive["resolution_rate"] < 0.4 and conv["resolution_rate"] == 1.0
    assert naive["tool_collision_rate"] > conv["tool_collision_rate"] == 0
    assert naive["net_team_score"] < 0 < conv["net_team_score"]


def test_cli_matches_the_in_process_driver_exactly(jobs):
    for name in ("naive", "convention"):
        assert cli_metrics(jobs[name]) == metrics_of(policy=name, seed=0)


def test_cli_trial_is_completed_and_sealed(jobs):
    result = json.loads((jobs["convention"] / "trial-000" / "result.json").read_text())
    assert result["status"] == "completed"
    events = [json.loads(line) for line in (jobs["convention"] / "trial-000" / "events.jsonl").read_text().splitlines()]
    assert sum(e["kind"] == "tick" for e in events) == 30
    assert [e["seq"] for e in events] == list(range(len(events)))


def test_cli_runs_are_deterministic(jobs):
    again = cli_run(jobs["cwd"], "-s", "8@py=policies:naive")
    assert cli_metrics(again) == cli_metrics(jobs["naive"])
    other = cli_run(jobs["cwd"], "-s", "8@py=policies:naive", "--seed", "1")
    assert cli_metrics(other) == metrics_of(policy="naive", seed=1) != cli_metrics(jobs["naive"])


def test_cli_lenses_hide_kernel_and_other_seats_receipts(jobs):
    def kinds(lens: str) -> list[dict]:
        out = loop_cli("inspect", str(jobs["convention"]), "--lens", lens, "--json", cwd=jobs["cwd"]).stdout
        return json.loads(out)["trials"][0]["events"]
    public, mine, kernel = kinds("public"), kinds("seat:seat_03"), kinds("kernel")
    assert not any(e["kind"] in ("receipt", "tick.audit", "schedule.audit") for e in public)
    receipts = [e for e in mine if e["kind"] == "receipt"]
    assert len(receipts) == 30 and all(e["seat"] == "seat_03" for e in receipts)
    assert any(e["kind"] == "tick.audit" for e in kernel) and any(e["kind"] == "schedule.audit" for e in kernel)


def test_cli_view_renders_html_and_hides_kernel(jobs):
    html = loop_cli("view", str(jobs["convention"]), cwd=jobs["cwd"]).stdout
    assert html.lstrip().lower().startswith("<!doctype html") and "coordination_failures" in html
    assert "schedule.audit" not in html


def test_cli_export_atif_validates(jobs):
    out = jobs["cwd"] / "atif.json"
    loop_cli("export", "atif", str(jobs["convention"]), "-o", str(out), cwd=jobs["cwd"])
    doc = json.loads(out.read_text())
    assert doc["schema_version"].startswith("ATIF-v1")


def test_cli_stop_at_then_from_equals_straight_run(jobs):
    cwd = jobs["cwd"]
    paused = cli_run(cwd, "-s", "8@py=policies:naive", "--stop-at", "tick=10")
    state = paused / "trial-000" / "state.json"
    assert state.is_file() and json.loads(state.read_text())["env_state"]["state"]["tick"] == 10
    resumed = cli_run(cwd, "-s", "8@py=policies:naive", "--from", str(state))
    assert cli_metrics(resumed) == cli_metrics(jobs["naive"])


def test_cli_hot_start_from_a_patched_state(jobs):
    cwd = jobs["cwd"]
    paused = cli_run(cwd, "-s", "8@py=policies:convention", "--stop-at", "tick=10")
    raw = json.loads((paused / "trial-000" / "state.json").read_text())
    raw["env_state"] = cf.CoordinationFailures.patch(
        raw["env_state"], {"tools": {"t0": {"state": "broken"}, "t3": {"state": "broken"}}})
    patched_file = cwd / "patched_state.json"
    patched_file.write_text(json.dumps(raw))
    m = cli_metrics(cli_run(cwd, "-s", "8@py=policies:convention", "--from", str(patched_file)))
    assert m["restores_applied"] >= 2 and m["duplicate_work_rate"] == 0 and m["resolution_rate"] >= 0.95


def test_cli_board_variant_and_seat_count_variant(tmp_path):
    board = variant(tmp_path, "board", board_enabled=True)
    m = cli_metrics(cli_run(tmp_path, "-s", "8@py=policies:board_convention", contract=board))
    assert m["board_enabled"] == 1 and m["post_actions"] > 0 and m["duplicate_work_rate"] == 0
    assert m == metrics_of(params(board_enabled=True), "board_convention")
    four = variant(tmp_path, "four", n_seats=4)
    m4 = cli_metrics(cli_run(tmp_path, "-s", "4@py=policies:convention", contract=four))
    assert m4["seats"] == 4 and m4["duplicate_work_rate"] == 0


def test_cli_rejects_wrong_seat_count_and_bad_params(tmp_path):
    bad = loop_cli("run", str(HERE), "--quiet", "-s", "7@py=policies:naive", cwd=tmp_path, check=False)
    assert bad.returncode != 0
    broken = variant(tmp_path, "broken", n_seats=1)
    assert loop_cli("run", str(broken), "--quiet", "-s", "1@policy:random", cwd=tmp_path, check=False).returncode != 0


def test_cli_policy_random_seats_survive_illegal_actions(tmp_path):
    job = cli_run(tmp_path, "-s", "8@policy:random")
    m = cli_metrics(job)
    assert m["ticks"] == 30 and 0 <= m["resolution_rate"] <= 1  # random payloads are mostly rejected
