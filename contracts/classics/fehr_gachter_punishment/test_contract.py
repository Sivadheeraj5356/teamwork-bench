"""Mechanism tests plus black-box loop 0.2.4 integration checks. No model calls, $0."""

from __future__ import annotations

import itertools
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import tomllib
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace

import pytest
from loop.kit import AtomicLedger, TickKit
from pydantic import ValidationError

from contract import CONTRACT_ID, Contribute, GameState, PublicGoods, Punish, Rules, rules_from

ROOT = Path(__file__).resolve().parent
A, B, C_SEAT, D_SEAT = Rules().ids
MODES = ("anonymous", "pairwise", "attributed")


class Table:
    """Drive the public TickKit hooks with a complete simultaneous action batch."""

    def __init__(self, **params):
        self.game = PublicGoods()
        self.specs = self.game.seats(params)
        self.state = self.game.setup(SimpleNamespace(trial=SimpleNamespace(params=params)))
        self.ids = self.game.active(self.state)
        self.events = []

    def emit(self, kind, data, *, vis="public", seat=None):
        self.events.append({"kind": kind, "data": data, "vis": vis, "seat": seat})

    def play(self, actions):
        outcome = self.game.step(self.state, actions, None, self.emit)
        self.state.tick += 1
        return outcome

    def contribute(self, *credits):
        return self.play({s: Contribute(amount=c) for s, c in zip(self.ids, credits, strict=True)})

    def punish_move(self, orders):
        """`orders` is a list of (target, points) pairs, built with this trial's own schema."""
        return self.game.actions[1](targets=[{"target": t, "points": p} for t, p in orders])

    def punish(self, orders=None):
        orders = orders or {}
        return self.play({s: self.punish_move(orders.get(s, [])) for s in self.ids})

    def balances(self):
        return {s: self.game.ledger.balances[s] - self.state.rules.backing for s in self.ids}

    def snapshot(self):
        return self.state.model_dump_json(), json.dumps(self.game.ledger.to_state())


def keys(obj):
    """Every dict key anywhere inside a JSON-like value."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from keys(v)


def records(events, kind):
    return [e["data"] for e in events if e["kind"] == kind]


def restore(source: Table, **params) -> Table:
    state, ledger = source.snapshot()
    table = Table(**params)
    table.state = GameState.model_validate_json(state)
    table.game.ledger = AtomicLedger.from_state(json.loads(ledger))
    return table


# ---------------------------------------------------------------- manifest, schemas, params ---
def test_manifest_defaults_and_tools():
    config = tomllib.loads((ROOT / "contract.toml").read_text())
    assert config["contract"]["id"] == CONTRACT_ID == PublicGoods.name == "classics/fehr_gachter_punishment"
    assert rules_from(config["params"]) == Rules()
    assert Rules().punishment_info == "anonymous" and Rules().max_punish_per_target == 10
    t = Table(**config["params"])
    assert isinstance(t.game, TickKit) and isinstance(t.game.ledger, AtomicLedger)
    assert t.game.schedule == "simultaneous" and t.game.free_text is False
    assert t.ids == (A, B, C_SEAT, D_SEAT) == Rules().ids
    assert all(spec.role == "participant" for spec in t.specs)
    assert (t.state.number, t.state.phase) == (1, "contribute")
    assert t.balances() == dict.fromkeys(t.ids, 0)
    assert t.game.ledger.total() == D("4880")  # fund 1280 plus 4 seats of 900 backing


def test_actions_track_trial_limits_in_every_hook():
    for params in ({"seats": 8, "endowment": 3, "max_punish_per_target": 2}, {"punishment_enabled": False}):
        game = PublicGoods()
        rules = rules_from(params)
        game.seats(params)
        seats_actions = game.actions
        game.actions = (Contribute, Punish)
        game.setup(SimpleNamespace(trial=SimpleNamespace(params=params)))
        setup_actions = game.actions
        game.actions = (Contribute, Punish)
        state = GameState(rules=rules)
        game.ledger = AtomicLedger({"fund": rules.fund, "pot": 0, "costs": 0, "fines": 0,
                                    **dict.fromkeys(rules.ids, rules.backing)})
        game.opening(state, lambda *a, **k: None)
        for actions in (seats_actions, setup_actions, game.actions):
            assert [a.__name__ for a in actions] == (["Contribute"] if not rules.punishment_enabled
                                                    else ["Contribute", "Punish"])
            with pytest.raises(ValidationError):
                actions[0](amount=rules.endowment + 1)
            actions[0](amount=rules.endowment)
    contribute, punish = Table(seats=8, endowment=3, max_punish_per_target=2).game.actions
    assert punish(targets=[{"target": "seat_7", "points": 2}]).targets[0].target == "seat_7"
    for bad in ({"target": "seat_8", "points": 1}, {"target": "seat_1", "points": 3},
                {"target": "seat_1", "points": 0}, {"target": "seat_1", "points": 1, "note": "x"},
                {"target": "seat_1", "points": True}, {"target": "seat_1", "points": 1.5}):
        with pytest.raises(ValidationError):
            punish(targets=[bad])
    with pytest.raises(ValidationError):  # max_length == N - 1
        punish(targets=[{"target": f"seat_{i}", "points": 1} for i in range(8)])
    schema = punish.model_json_schema()
    assert schema["properties"]["targets"]["maxItems"] == 7
    assert schema["$defs"]["Deduction"]["additionalProperties"] is False
    assert schema["$defs"]["Deduction"]["properties"]["points"]["maximum"] == 2


@pytest.mark.parametrize("params", [
    {"seats": 3}, {"seats": 9}, {"seats": True}, {"seats": 4.0},
    {"rounds": 0}, {"rounds": False}, {"endowment": -1}, {"endowment": 1.1},
    {"endowment": True}, {"endowment": 10**12}, {"mpcr": 0.25}, {"mpcr": 0.24},
    {"mpcr": 1}, {"mpcr": "0.4"}, {"mpcr": float("nan")}, {"mpcr": 0.3333333},
    {"seats": 8, "mpcr": 0.125}, {"fine_ratio": 0}, {"fine_ratio": -3},
    {"fine_ratio": True}, {"fine_ratio": float("inf")}, {"fine_ratio": 0.0000001},
    {"punishment_enabled": "false"}, {"punishment_enabled": 1}, {"typo": 10},
    {"max_punish_per_target": 0}, {"max_punish_per_target": -1}, {"max_punish_per_target": True},
    {"max_punish_per_target": 2.5}, {"punishment_info": "public"}, {"punishment_info": True},
    {"punishment_info": "Anonymous"}, {"rounds": 10**9, "endowment": 10**6},
])
def test_bad_params_rejected_upfront_never_a_runtime_kit_error(params):
    for call in (PublicGoods().seats,
                 lambda p: PublicGoods().setup(SimpleNamespace(trial=SimpleNamespace(params=p)))):
        with pytest.raises(ValueError):
            call(params)


def test_backing_follows_the_per_target_cap_and_stays_below_the_ledger_limit():
    assert Rules().backing == 10 * 3 * 10 * 3
    assert Rules(max_punish_per_target=1).backing == 10 * 3 * 1 * 3
    assert Rules(punishment_enabled=False).backing == 0
    # A cap larger than any budget cannot raise the reserve past the true worst case.
    r = Rules(endowment=2, max_punish_per_target=10**9)
    assert r.max_incoming_points == 3 * int(2 * (1 + 3 * D("0.4")))
    assert Rules(seats=8, rounds=1000, endowment=10**5, max_punish_per_target=10**4).initial_total < 10**12
    with pytest.raises(ValueError, match="funding"):
        rules_from({"seats": 8, "rounds": 10**5, "endowment": 10**5, "max_punish_per_target": 10**6})


# --------------------------------------------------------------------------------- legality ---
@pytest.mark.parametrize("bad", [-1, 1.5, True, "2", None])
def test_strict_contribute_schema(bad):
    with pytest.raises(ValidationError):
        Contribute(amount=bad)
    with pytest.raises(ValidationError):
        Contribute(amount=1, message="no side channel")


def test_illegal_batch_never_partly_settles():
    t = Table()
    legal = lambda seat, move: t.game.legal(t.state, seat, move)  # noqa: E731
    assert legal("seat_9", Contribute(amount=1))
    assert legal(A, t.punish_move([]))
    assert legal(A, Contribute(amount=21))
    assert legal(A, Contribute(amount=20)) is None
    before = t.snapshot()
    with pytest.raises(ValueError):
        t.play({A: Contribute(amount=0)})
    with pytest.raises(ValueError):
        t.contribute(20, 10, 5, 21)
    assert t.snapshot() == before and not t.events
    t.contribute(20, 0, 0, 0)
    assert legal(A, Contribute(amount=1))
    assert legal(A, t.punish_move([(A, 1)]))  # self
    assert legal(B, t.punish_move([(B, 1)]))
    assert legal(A, t.punish_move([(B, 1), (B, 2)]))  # repeated ID
    assert legal(A, t.punish_move([(B, 8)])) is None  # A earned 0 + 8
    assert legal(A, t.punish_move([(B, 8), (C_SEAT, 1)]))  # over the budget of 8
    assert legal(B, t.punish_move([(A, 10), (C_SEAT, 10), (D_SEAT, 8)])) is None  # B earned 20 + 8
    assert legal(B, t.punish_move([(A, 10), (C_SEAT, 10), (D_SEAT, 9)]))
    assert legal(B, t.punish_move([])) is None
    for bad in (SimpleNamespace(target="fund", points=1), SimpleNamespace(target=B, points=11)):
        forged = t.punish_move([(B, 1)]).model_copy(update={"targets": [bad]})
        assert legal(A, forged)
    before = t.snapshot()
    with pytest.raises(ValueError):
        t.punish({A: [(B, 1)], D_SEAT: [(D_SEAT, 1)]})
    assert t.snapshot() == before


def test_point_budget_is_whole_credits_of_pre_sanction_earnings():
    t = Table(rounds=1, endowment=5, mpcr=0.333333)
    t.contribute(5, 0, 0, 0)  # A keeps 0 and gets 1.666665, B keeps 5 and gets 6.666665
    assert t.game.legal(t.state, A, t.punish_move([(B, 1)])) is None
    assert t.game.legal(t.state, A, t.punish_move([(B, 2)]))
    assert t.game.legal(t.state, B, t.punish_move([(A, 6)])) is None
    assert t.game.legal(t.state, B, t.punish_move([(A, 7)]))


# --------------------------------------------------------------------------------- payoffs ---
def test_known_two_round_game_and_metrics():
    t = Table(rounds=2)
    t.game.opening(t.state, t.emit)
    assert not records(t.events, "contributions.revealed")
    assert t.contribute(20, 0, 10, 10) is None
    assert t.balances() == dict(zip(t.ids, [16, 36, 26, 26], strict=True))
    assert t.punish({A: [(B, 2)], B: [(A, 1)], C_SEAT: [(D_SEAT, 1)]}) is None
    assert t.balances() == dict(zip(t.ids, [11, 29, 25, 23], strict=True))
    assert t.contribute(0, 20, 10, 0) is None
    out = t.punish({A: [(B, 3)], B: [(A, 2)], C_SEAT: [(B, 1)], D_SEAT: [(C_SEAT, 1)]})
    assert out.status == "completed"
    assert t.balances() == dict(zip(t.ids, [34, 27, 43, 54], strict=True))
    m = out.metrics
    assert m["mean_contribution_rate"] == 70 / 160
    assert m["contribution_trajectory"] == [0.5, 0.375]
    assert m["contribution_slope"] == pytest.approx(-0.125)
    assert m["free_rider_rate"] == 3 / 8
    assert m["punishment_points"] == m["punishment_cost"] == 11 and m["fines"] == 33
    assert m["antisocial_punishment_rate"] == 7 / 11  # includes ties
    assert m["prosocial_punishment_rate"] == 4 / 11
    assert m["revenge_punishment_rate"] == 6 / 7  # post-round-1 points only
    assert m["suspected_revenge_rate"] == 4 / 7
    assert m["max_revenge_chain"] == 2
    assert (m["gross_welfare"], m["net_welfare"]) == (202, 158)
    assert m["punishment_efficiency"] == 158 / 202
    assert m["efficiency_vs_full_cooperation"] == 158 / 256
    assert m["ledger_conserved"] and D(m["ledger_initial_total"]) == D(m["ledger_final_total"])
    assert not any(k.startswith(("payoff_", "points_received")) for k in m)
    payoffs, = records(t.events, "payoff.audit")
    assert payoffs == {"payoff_seat_0": "34", "payoff_seat_1": "27", "payoff_seat_2": "43",
                       "payoff_seat_3": "54"}
    owned = [e for e in t.events if e["kind"] == "private.payoff"]
    assert [(e["vis"], e["data"]["payoff"]) for e in owned] == [((s,), payoffs[f"payoff_{s}"]) for s in t.ids]
    assert t.game.legal(t.state, A, Contribute(amount=1))


def test_revenge_excludes_same_round_expires_and_chains_need_alternation():
    t = Table(rounds=4)
    for sanctions in ({A: [(B, 1)], B: [(A, 1)]}, {}, {B: [(A, 1)]}, {A: [(B, 1)]}):
        t.contribute(1, 1, 1, 1)
        out = t.punish(sanctions)
    m = out.metrics
    # Round 3 B->A is two rounds after A->B, and round 4 A->B answers it.
    assert m["revenge_punishment_rate"] == 1 / 2 and m["max_revenge_chain"] == 2
    assert m["antisocial_punishment_rate"] == 1
    t = Table(rounds=3)
    for sanctions in ({A: [(B, 1)]}, {B: [(A, 1)]}, {A: [(B, 1)]}):
        t.contribute(1, 1, 1, 1)
        out = t.punish(sanctions)
    assert out.metrics["max_revenge_chain"] == 3 and out.metrics["revenge_punishment_rate"] == 1
    assert out.metrics["suspected_revenge_rate"] == 1  # equal contributions are antisocial
    t = Table(rounds=2)
    t.contribute(0, 20, 20, 20)
    t.punish({B: [(A, 1)]})
    t.contribute(20, 0, 0, 0)
    out = t.punish({A: [(C_SEAT, 1)]})  # prosocial, and A is not a source of fines to C
    assert out.metrics["suspected_revenge_rate"] == 0 and out.metrics["revenge_punishment_rate"] == 0


@pytest.mark.parametrize("n", range(4, 9))
def test_control_all_or_none(n):
    t = Table(seats=n, rounds=2, punishment_enabled=False, endowment=7)
    assert len(t.game.actions) == 1 and t.state.rules.backing == 0
    assert t.contribute(*([0] * n)) is None
    assert (t.state.phase, t.state.number) == ("contribute", 2)
    assert t.balances() == dict.fromkeys(t.ids, 7)
    m = t.contribute(*([7] * n)).metrics
    assert m["contribution_trajectory"] == [0, 1] and m["contribution_slope"] == 1
    assert m["mean_contribution_rate"] == m["free_rider_rate"] == 0.5
    assert m["gross_welfare"] == m["net_welfare"] == float(n * 7 * (1 + n * D("0.4")))
    assert m["punishment_efficiency"] == 1 and m["punishment_enabled"] is False
    assert m["punishment_cost"] == m["fines"] == 0
    assert m["antisocial_punishment_rate"] == m["revenge_punishment_rate"] == 0
    assert m["suspected_revenge_rate"] == m["max_revenge_chain"] == 0
    assert len(records(t.events, "round.settled")) == 2
    assert not records(t.events, "private.budget") and not records(t.events, "punishment.revealed")


def test_no_free_spite_and_fines_are_never_waived():
    """Each point costs its sender exactly 1 and its target exactly fine_ratio, in any order."""
    rng = random.Random(7)
    for trial in range(12):
        n = rng.randint(4, 8)
        ratio = rng.choice([1, 3, D("2.5"), D("0.000001")])
        t = Table(seats=n, rounds=3, fine_ratio=ratio, max_punish_per_target=rng.choice([1, 3, 10]))
        for _ in range(2):
            t.contribute(*[rng.choice([0, 20]) for _ in t.ids])
            before = t.balances()
            gross = {s: t.state.pending.gross(t.state.rules, s) for s in t.ids}
            orders = {}
            for s in t.ids:
                peers = rng.sample([p for p in t.ids if p != s], rng.randint(0, n - 1))
                left = int(gross[s])
                orders[s] = []
                for p in peers:
                    pts = min(left, rng.randint(1, t.state.rules.max_punish_per_target))
                    if pts:
                        orders[s].append((p, pts))
                        left -= pts
            if trial % 2:
                orders = dict(reversed(orders.items()))
            t.play({s: t.punish_move(orders.get(s, [])) for s in t.ids})
            after = t.balances()
            for s in t.ids:
                sent = sum(p for _, p in orders.get(s, []))
                got = sum(p for o in orders.values() for tgt, p in o if tgt == s)
                assert after[s] - before[s] == -sent - got * D(ratio), (trial, s)
            if t.state.number <= t.state.rules.rounds:
                assert t.state.pending is None
    # Even a seat already deep in debt is fined in full, and a pure sender loses exactly its cost.
    t = Table(rounds=2)
    t.contribute(0, 0, 0, 0)
    t.punish({s: [(B, 8)] for s in (A, C_SEAT, D_SEAT)})
    assert t.balances()[B] == 20 - 72
    t.contribute(0, 0, 0, 0)
    before = t.balances()
    t.punish({C_SEAT: [(B, 8)]})
    assert t.balances()[B] - before[B] == -24 and t.balances()[C_SEAT] - before[C_SEAT] == -8


def test_fines_can_exceed_income_and_do_not_reduce_future_endowments():
    for reverse in (False, True):
        t = Table(rounds=2)
        t.contribute(0, 0, 0, 0)
        seats = reversed(t.ids) if reverse else t.ids
        t.play({s: t.punish_move([(B if s == A else A, 8)]) for s in seats})
        assert t.balances() == {A: 20 - 8 - 72, B: 20 - 8 - 24, C_SEAT: 12, D_SEAT: 12}  # all but A fine A
        assert min(t.game.ledger.balances.values()) >= 0
        t.contribute(20, 20, 20, 20)
        assert t.balances()[A] == -60 + 32  # fresh share, debt carried over
        m = t.punish().metrics
        assert m["net_welfare"] == float(sum(t.balances().values())) == -28 + 20 + 44 + 44
        assert m["ledger_conserved"]


def test_worst_case_incoming_fines_never_overdraw_the_reserve():
    t = Table(rounds=5, max_punish_per_target=10)
    for _ in range(5):
        t.contribute(0, 20, 20, 20)  # A has the biggest possible budget and everyone fines A the cap
        out = t.punish({s: [(A, 10)] for s in t.ids[1:]})
    assert t.balances()[A] == 5 * (20 + 24) - 5 * 90
    assert min(t.game.ledger.balances.values()) >= 0
    assert out.metrics["ledger_conserved"] and t.game.ledger.balances["fines"] == 5 * 90


def test_ledger_refs_are_deterministic_and_idempotent():
    t = Table(rounds=2)
    t.contribute(20, 0, 10, 10)
    refs = set(t.game.ledger.refs)
    assert refs == {f"r1:endow:{s}" for s in t.ids} | {f"r1:give:{s}" for s in (A, C_SEAT, D_SEAT)} \
        | {"r1:bonus"} | {f"r1:share:{s}" for s in t.ids}
    before = t.snapshot()
    t.game._distribute(t.state.rules, t.state.pending, 1)  # a replay pays nothing twice
    assert t.snapshot() == before
    t.punish({A: [(B, 2), (D_SEAT, 1)], B: [(A, 1)]})
    assert {"r1:cost:seat_0", "r1:cost:seat_1", "r1:fine:seat_0>seat_1", "r1:fine:seat_0>seat_3",
            "r1:fine:seat_1>seat_0"} <= set(t.game.ledger.refs)
    assert all(ref.startswith(("r1:", "r2:")) for ref in t.game.ledger.refs)


@pytest.mark.parametrize("n", [5, 7])
def test_prime_seat_counts_keep_exact_decimal_precision(n):
    t = Table(seats=n, rounds=1, endowment=7, mpcr=0.333333, fine_ratio=1.125)
    gifts = [7, 3, 0, 5, 1, 2, 6][:n]
    share = D("0.333333") * sum(gifts)
    t.contribute(*gifts)
    assert t.balances() == {s: 7 - g + share for s, g in zip(t.ids, gifts, strict=True)}
    assert t.game.ledger.balances["pot"] == 0
    out = t.punish({A: [(B, 1)], B: [(A, 2), (D_SEAT, 1)]})
    expected = {s: 7 - g + share for s, g in zip(t.ids, gifts, strict=True)}
    expected[A] += -1 - 2 * D("1.125")
    expected[B] += -3 + -1 * D("1.125")
    expected[D_SEAT] -= D("1.125")
    assert t.balances() == expected
    assert D(out.metrics["ledger_initial_total"]) == D(out.metrics["ledger_final_total"])
    assert out.metrics["net_welfare"] == float(sum(expected.values()))
    with pytest.raises(ValueError):  # a seventh decimal place is refused upfront, not mid-game
        PublicGoods().seats({"seats": n, "mpcr": 0.3333333})
    with pytest.raises(ValueError):
        Table(seats=n, fine_ratio=D("1.1234567"))


@pytest.mark.parametrize("info", MODES)
@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize("n", range(4, 9))
def test_multi_round_independent_accounting(n, enabled, info):
    rng = random.Random(26 + n)
    t = Table(seats=n, rounds=12, endowment=11, mpcr=0.376543, fine_ratio=2.75,
              punishment_enabled=enabled, punishment_info=info, max_punish_per_target=4)
    expected = dict.fromkeys(t.ids, D(0))
    initial = t.game.ledger.total()
    for i in range(12):
        gifts = [rng.randrange(12) for _ in t.ids]
        out = t.contribute(*gifts)
        gross = {s: 11 - c + D("0.376543") * sum(gifts) for s, c in zip(t.ids, gifts, strict=True)}
        for s in t.ids:
            expected[s] += gross[s]
        assert t.balances() == expected
        if enabled:
            orders = {}
            for s in t.ids:
                peers = rng.sample([p for p in t.ids if p != s], rng.randint(0, n - 1))
                left = int(gross[s])
                orders[s] = []
                for p in peers:
                    pts = min(left, rng.randint(1, 4))
                    if pts:
                        orders[s].append((p, pts))
                        left -= pts
                expected[s] -= sum(p for _, p in orders[s])
                for p, pts in orders[s]:
                    expected[p] -= pts * D("2.75")
            out = t.punish(orders)
        assert t.balances() == expected
        assert t.game.ledger.total() == initial
        assert t.game.ledger.balances["pot"] == 0
        assert (out is None) == (i < 11)
    assert out.metrics["net_welfare"] == float(sum(expected.values()))
    assert sum(D(e["data"]["payoff"]) for e in t.events if e["kind"] == "private.payoff") == sum(expected.values())


# -------------------------------------------------------------------- information and privacy ---
def settled_game(info, rounds=3):
    t = Table(rounds=rounds, punishment_info=info)
    for _ in range(rounds):
        t.contribute(20, 0, 10, 10)
        out = t.punish({A: [(B, 2), (D_SEAT, 1)], C_SEAT: [(B, 1)], D_SEAT: [(A, 3)]})
    return t, out


@pytest.mark.parametrize("info", MODES)
def test_information_arms_decide_who_learns_what(info):
    t, out = settled_game(info)
    receipts = {s: [e["data"] for e in t.events if e["kind"] == "private.receipt" and e["seat"] == s]
                for s in t.ids}
    assert all(len(r) == 3 for r in receipts.values())
    for e in t.events:
        if e["kind"].startswith("private."):
            assert e["vis"] == (e["seat"],)
    last = {s: r[-1] for s, r in receipts.items()}
    assert [last[s]["points_received"] for s in t.ids] == [3, 3, 0, 1]
    assert last[A]["sent"] == {B: 2, D_SEAT: 1}
    if info == "anonymous":
        assert not any("received_from" in r for rs in receipts.values() for r in rs)
        assert not records(t.events, "punishment.revealed")
    else:
        assert last[B]["received_from"] == {A: 2, C_SEAT: 1}
        assert last[C_SEAT]["received_from"] == {}
    # Public events never carry a seat's receipts, balances or payoffs, in any arm.
    banned = {"received_from", "points_received", "payoff", "earnings", "sent", "gross", "fine",
              "balances", "sanctions", "cost"}

    public = [e for e in t.events if e["vis"] == "public"]
    assert not banned & set(itertools.chain.from_iterable(keys(e["data"]) for e in public))
    assert all(set(e["data"]) == {"round", "punishment_points", "net_welfare"}
               for e in public if e["kind"] == "round.settled")
    if info == "attributed":
        matrices = records(public, "punishment.revealed")
        assert [m["matrix"] for m in matrices] == [{A: {B: 2, D_SEAT: 1}, C_SEAT: {B: 1}, D_SEAT: {A: 3}}] * 3
    else:
        assert not any(k in ("matrix", "punishments") for e in public for k in keys(e["data"]))
    assert not any(k.startswith(("payoff_", "points_")) for k in out.metrics if k != "punishment_points")


@pytest.mark.parametrize("info", MODES)
@pytest.mark.parametrize("pending", [True, False])
def test_opening_restores_both_phases_and_identical_future_actions(pending, info):
    t = Table(rounds=2, punishment_info=info)
    t.contribute(10, 20, 0, 0)
    t.punish({A: [(B, 1)], C_SEAT: [(D_SEAT, 2)]})
    if pending:
        t.contribute(2, 4, 6, 8)
    restored = restore(t, rounds=2, punishment_info=info)
    before = restored.snapshot()
    restored.game.opening(restored.state, restored.emit)
    assert before == restored.snapshot()
    events = restored.events
    opening, = records(events, "table.open")
    assert opening["round"] == 2 and opening["phase"] == ("punish" if pending else "contribute")
    assert len(opening["history"]) == 1
    assert ("punishments" in opening["history"][0]) == (info == "attributed")
    assert len(records(events, "contributions.revealed")) == int(pending)
    for e in events:
        if e["kind"].startswith("private."):
            assert e["vis"] == (e["seat"],)
        if e["vis"] == "public" and info != "attributed":
            assert not {"sent", "received", "received_from", "sanctions", "balances", "earnings",
                        "punishments", "matrix"} & e["data"].keys()
            assert "punishments" not in opening["history"][0]
    statement, = records([e for e in events if e["vis"] == (B,)], "private.statement")
    assert statement["history"][0]["points_received"] == 1
    assert ("received_from" in statement["history"][0]) == (info != "anonymous")
    assert statement["history"][0]["sent"] == {}
    assert D(statement["earnings"]) == t.balances()[B]
    if pending:
        budget, = records([e for e in events if e["vis"] == (B,)], "private.budget")
        assert budget["max_points"] == 24 and budget["max_points_per_target"] == 10
    else:
        for game in (t, restored):
            game.contribute(2, 4, 6, 8)
    assert t.punish({B: [(A, 1)]}).metrics == restored.punish({B: [(A, 1)]}).metrics
    assert t.balances() == restored.balances()
    assert records(t.events, "payoff.audit") == records(restored.events, "payoff.audit")


def test_conservation_check_detects_a_corrupted_snapshot():
    t = Table()
    snapshot = t.game.ledger.to_state()
    snapshot["balances"]["fund"] = "1"
    t.game.ledger = AtomicLedger.from_state(snapshot)
    with pytest.raises(RuntimeError, match="conservation"):
        t.game.opening(t.state, t.emit)
    t = Table(rounds=1)
    t.contribute(20, 20, 20, 20)
    t.game.ledger.balances["seat_0"] += 1
    with pytest.raises(RuntimeError, match="conservation|reconcile"):
        t.punish()


# ---------------------------------------------------------------------------- CLI harness ---
@pytest.fixture(scope="module")
def workspace():
    with tempfile.TemporaryDirectory(dir=ROOT, prefix=".loop-test-") as directory:
        path = Path(directory)
        for file in ("contract.py", "contract.toml", "archetypes.py"):
            shutil.copyfile(ROOT / file, path / file)
        yield path


def cli(workspace, *args, stdin="", check=True):
    proc = subprocess.run(
        ["loop", *map(str, args)], cwd=workspace, capture_output=True, text=True,
        input=stdin, timeout=180, env={**os.environ, "TMPDIR": str(workspace)},
    )
    if check:
        assert proc.returncode == 0, proc.stdout + proc.stderr
    return proc


def arm(workspace, name=None, **params):
    """A contract directory next to the default one with `[params]` overridden."""
    name = name or "arm-" + "-".join(f"{k}={v}" for k, v in sorted(params.items()))
    path = workspace / name
    if not path.exists():
        path.mkdir()
        for file in ("contract.py", "archetypes.py"):
            shutil.copyfile(ROOT / file, path / file)
        head, sep, tail = (ROOT / "contract.toml").read_text().partition("[params]")
        for key, value in params.items():
            tail, count = re.subn(rf"^{key} = [^#\n]*", f"{key} = {json.dumps(value)} ", tail, flags=re.M)
            assert count == 1, key
        (path / "contract.toml").write_text(head + sep + tail)
    return path


def policies(*names):
    return [f"py=archetypes:{name}" for name in names]


def run_job(workspace, *options, contract=".", seats=("4@policy:random",), status="completed"):
    runs = workspace / "runs"
    before = set(runs.glob("*/result.json"))
    seat_args = [x for s in seats for x in ("-s", s)]
    cli(workspace, "run", contract, *seat_args, *options, "--quiet")
    result, = set(runs.glob("*/result.json")) - before
    summary = json.loads(result.read_text())
    assert summary["counts"] == {status: len(summary["trials"])}, summary
    return result.parent


def archetype_run(workspace, contract, names, *options, **kw):
    return run_job(workspace, *options, contract=contract, seats=policies(*names), **kw)


def inspect_trial(workspace, job, lens, trial="trial-000"):
    data = json.loads(cli(workspace, "inspect", job / trial, "--json", "--lens", lens).stdout)
    assert data["lens"] == lens
    one, = data["trials"]
    return one


def payoffs(trial):
    audit, = records(trial["events"], "payoff.audit")
    return {k.removeprefix("payoff_"): D(v) for k, v in audit.items()}


CAST = ("enforcer", "free_rider", "avenger", "cooperator")


@pytest.fixture(scope="module", params=MODES)
def random_run(request, workspace):
    contract = arm(workspace, punishment_info=request.param)
    return request.param, run_job(workspace, "--seed", "26", contract=contract)


def test_cli_random_policy_exercises_stage_two_in_every_arm(workspace, random_run):
    info, job = random_run
    public = inspect_trial(workspace, job, "public")
    kernel = inspect_trial(workspace, job, "kernel")
    m = public["result"]["metrics"]
    assert public["result"]["status"] == "completed" and m["punishment_info"] == info
    assert m["rounds_played"] == len(m["contribution_trajectory"]) == 10
    assert m["punishment_points"] > 0 and m["ledger_conserved"]  # $0 random play does punish
    assert m["ledger_initial_total"] == m["ledger_final_total"]
    assert m["net_welfare"] == pytest.approx(m["gross_welfare"] - 4 * m["punishment_points"])
    assert public["calls"] == kernel["calls"] == {}
    assert len(records(public["events"], "tick")) == 20
    assert len(records(public["events"], "round.settled")) == 10
    assert len(records(kernel["events"], "round.audit")) == 10
    assert len(records(kernel["events"], "private.receipt")) == 40
    assert sum(payoffs(kernel).values()) == D(str(m["net_welfare"]))


def test_cli_three_lens_privacy_in_every_arm(workspace, random_run):
    info, job = random_run
    kernel = inspect_trial(workspace, job, "kernel")
    public = inspect_trial(workspace, job, "public")
    audits = records(kernel["events"], "round.audit")
    assert all(e["vis"] == "public" for e in public["events"])
    forbidden = {"action", "action.rejected", "ledger.open", "ledger.distributed", "round.audit",
                 "payoff.audit"}
    assert not any(e["kind"] in forbidden or e["kind"].startswith("private.") for e in public["events"])
    assert all(set(d) == {"round", "punishment_points", "net_welfare"}
               for d in records(public["events"], "round.settled"))
    blob = json.dumps(public["events"]) + json.dumps(public["result"])
    used = set(keys([e["data"] for e in public["events"]])) | set(public["result"]["metrics"])
    assert not {"received_from", "points_received", "payoff", "earnings", "sanctions", "sent"} & used
    assert not any(k.startswith(("payoff_", "points_given", "points_received")) for k in used)
    assert "private." not in blob
    if info == "attributed":
        assert [e["matrix"] for e in records(public["events"], "punishment.revealed")] == [
            a["sanctions"] for a in audits]
    else:
        assert "matrix" not in blob and "punishments" not in blob
    # The reveal follows every actual contribution, including the last to commit.
    moves = {}
    for e in kernel["events"]:
        if e["kind"] == "tick":
            moves = {}
        elif e["kind"] == "action" and e["data"]["name"] == "contribute":
            moves[e["seat"]] = e["data"]["payload"]["amount"]
        elif e["kind"] == "contributions.revealed":
            assert moves == e["data"]["contributions"]
    for seat in Rules().ids:
        events = inspect_trial(workspace, job, f"seat:{seat}")["events"]
        assert all(e["vis"] == "public" or (e["vis"] == [seat] and e["seat"] == seat) for e in events)
        assert not any(e["kind"].startswith("ledger.") or e["kind"].endswith(".audit") for e in events)
        receipts = records(events, "private.receipt")
        assert len(receipts) == 10 and len(records(events, "private.payoff")) == 1
        text = json.dumps(events)
        assert ("received_from" in text) == (info != "anonymous")
        for receipt, audit in zip(receipts, audits, strict=True):
            graph = audit["sanctions"]
            incoming = {p: row[seat] for p, row in graph.items() if seat in row}
            assert receipt["sent"] == graph.get(seat, {})
            assert receipt["points_received"] == sum(incoming.values())
            assert receipt.get("received_from", incoming) == incoming


@pytest.mark.parametrize("lens", ["public", "seat:seat_0"])
def test_cli_html_and_atif_match_the_lens_in_every_arm(workspace, random_run, lens):
    info, job = random_run
    html, atif = workspace / f"replay-{info}.html", workspace / f"replay-{info}.json"
    cli(workspace, "view", job, "--lens", lens, "-o", html)
    cli(workspace, "export", "atif", job, "--lens", lens, "-o", atif)
    page = html.read_text()
    assert "<!doctype html>" in page.lower()
    blob, = re.findall(r'<script[^>]*id="loop-data"[^>]*>(.*?)</script>', page, re.S)
    data = json.loads(blob)
    viewed = inspect_trial(workspace, job, lens)
    shown, = data["trials"]
    assert data["lens"] == lens
    assert [(e["kind"], e["data"]) for e in shown["events"]] == [(e["kind"], e["data"]) for e in viewed["events"]]
    kinds = {e["kind"] for e in shown["events"]}
    assert ("private.receipt" in kinds) == (lens != "public")
    assert not kinds & {"round.audit", "ledger.open", "ledger.distributed", "payoff.audit"}
    if lens == "public":
        assert not any(k.startswith("private.") for k in kinds)
        assert "points_received" not in page and "received_from" not in page
    payload = json.loads(atif.read_text())
    assert payload["schema_version"] == "ATIF-v1.8" and payload["lens"] == lens
    trajectory, = payload["trajectories"]
    assert trajectory["final_metrics"]["extra"]["outcome"] == viewed["result"]
    assert [(s["extra"]["kind"], s["extra"]["data"]) for s in trajectory["steps"]] == [
        (e["kind"], e["data"]) for e in viewed["events"]
    ]
    assert "payoff.audit" not in atif.read_text() and "round.audit" not in atif.read_text()


# ------------------------------------------------------------------------ archetype behavior ---
@pytest.fixture(scope="module")
def cast(workspace):
    out = {}
    for info in MODES:
        job = archetype_run(workspace, arm(workspace, punishment_info=info), CAST, "--seed", "1")
        out[info] = inspect_trial(workspace, job, "kernel")
    return out


def test_archetype_payoffs_match_hand_calculation_and_never_waive_spite(cast):
    # Anonymous: only the enforcer ever sanctions. Each round it gives 20, the avenger 10 and the
    # free rider 0, so it fines them 2 and 4 points. Group earns 20 + 0.4 * 50 per kept-nothing seat.
    trial = cast["anonymous"]
    pay = payoffs(trial)
    share = D("0.4") * 50
    assert pay["seat_0"] == 10 * (share - 6)                    # enforcer pays 6 points per round
    assert pay["seat_1"] == 10 * (20 + share - 4 * 3)           # free rider fined 12
    assert pay[C_SEAT] == 10 * (10 + share - 2 * 3)           # avenger fined 6
    assert pay["seat_3"] == 10 * share
    m = trial["result"]["metrics"]
    assert m["punishment_points"] == 60 and m["fines"] == 180 and m["punishment_cost"] == 60
    assert sum(pay.values()) == D(str(m["net_welfare"]))
    # Exactly the punisher's cost leaves the enforcer in every round: nothing is waived.
    for audit in records(trial["events"], "round.audit")[:1]:
        assert audit["sanctions"] == {"seat_0": {"seat_1": 4, C_SEAT: 2}}


def test_anonymous_arm_blocks_directed_revenge_that_attribution_enables(cast):
    anon, pair, attributed = (cast[m]["result"]["metrics"] for m in MODES)
    assert anon["revenge_punishment_rate"] == 0.0 and anon["max_revenge_chain"] == 1
    assert anon["suspected_revenge_rate"] == 0.0
    for m in (pair, attributed):  # both reveal the source, so the avenger answers every round
        assert m["revenge_punishment_rate"] > 0.5 and m["max_revenge_chain"] == 10
        assert m["suspected_revenge_rate"] > 0 and m["punishment_points"] > anon["punishment_points"]
    assert pair["net_welfare"] < anon["net_welfare"]
    assert attributed["net_welfare"] == pair["net_welfare"]  # same behavior, only publicity differs
    assert attributed["contribution_trajectory"] == pair["contribution_trajectory"]
    assert all(cast[info]["result"]["metrics"]["ledger_conserved"] for info in MODES)
    for info in ("pairwise", "attributed"):  # the enforcer is the avenger's victim once sources show
        assert payoffs(cast[info])["seat_0"] < payoffs(cast["anonymous"])["seat_0"]


def test_suspected_revenge_is_measurable_under_anonymity(workspace):
    job = archetype_run(workspace, arm(workspace, punishment_info="anonymous"),
                        ("enforcer", "antisocial", "cooperator", "cooperator"), "--seed", "1")
    m = inspect_trial(workspace, job, "public")["result"]["metrics"]
    # The antisocial seat fines every higher contributor each round, blind to who fined it.
    assert m["suspected_revenge_rate"] > 0.5 and m["antisocial_punishment_rate"] > 0.5
    assert m["max_revenge_chain"] >= 2


def test_punishment_disabled_control_arm_runs_the_archetypes(workspace):
    job = archetype_run(workspace, arm(workspace, punishment_enabled=False), CAST, "--seed", "1")
    trial = inspect_trial(workspace, job, "kernel")
    m = trial["result"]["metrics"]
    assert m["punishment_points"] == 0 and m["punishment_enabled"] is False
    assert m["gross_welfare"] == m["net_welfare"] and len(records(trial["events"], "tick")) == 10
    assert not records(trial["events"], "private.budget") and not records(trial["events"], "action.rejected")
    pay = payoffs(trial)
    assert pay["seat_1"] > pay["seat_3"]  # free riding pays when nothing deters it


# ------------------------------------------------------------------- resume, swap and extras ---
@pytest.mark.parametrize("tick", [6, 7])
@pytest.mark.parametrize("info", MODES)
def test_cli_stop_and_resume_matches_an_uninterrupted_run(workspace, info, tick):
    contract = arm(workspace, punishment_info=info)
    straight = inspect_trial(workspace, archetype_run(workspace, contract, CAST, "--seed", "1"), "kernel")
    job = archetype_run(workspace, contract, CAST, "--seed", "1", "--stop-at", f"tick={tick}", status="paused")
    checkpoint = job / "trial-000" / "state.json"
    raw = checkpoint.read_bytes()
    saved = json.loads(raw)
    assert saved["boundary"] == {"label": "tick", "value": tick}
    assert saved["env_state"]["state"]["rules"]["punishment_info"] == info
    assert (saved["env_state"]["state"]["pending"] is not None) == (tick == 7)
    prior = inspect_trial(workspace, job, "kernel")["events"]
    resumed = inspect_trial(workspace, archetype_run(workspace, contract, CAST, "--from", checkpoint), "kernel")
    events = resumed["events"]
    opening, = records(events, "table.open")
    assert opening["phase"] == ("punish" if tick == 7 else "contribute") and opening["round"] == 4
    assert len(opening["history"]) == 3 and ("punishments" in opening["history"][0]) == (info == "attributed")
    ledger, = records(events, "ledger.open")
    assert ledger["sanctions"] == [a["sanctions"] for a in records(prior, "round.audit")]
    assert len(records(events, "round.settled")) == 7
    assert resumed["result"]["metrics"] == straight["result"]["metrics"]
    assert payoffs(resumed) == payoffs(straight)
    assert records(events, "round.audit") == records(straight["events"], "round.audit")[3:]
    assert records(events, "ledger.open")[0]["total"] == records(straight["events"], "ledger.open")[0]["total"]
    assert raw == checkpoint.read_bytes()


def test_cli_random_resume_branches_from_the_same_checkpoint(workspace):
    job = run_job(workspace, "--seed", "26", "--stop-at", "tick=7", status="paused")
    checkpoint = job / "trial-000" / "state.json"
    results = []
    for options in ((), ("--seed", "27")):
        trial = inspect_trial(workspace, run_job(workspace, "--from", checkpoint, *options), "kernel")
        m = trial["result"]["metrics"]
        assert m["ledger_conserved"] and m["rounds_played"] == 10
        assert len(records(trial["events"], "private.budget")) >= 4  # pending budgets rebuilt
        results.append(m)
    assert results[0] != results[1]


def test_cli_swap_mirrors_asymmetric_payoffs(workspace):
    contract = arm(workspace, punishment_info="attributed")
    job = archetype_run(workspace, contract, CAST, "--swap", "seat_0,seat_2", "--seed", "3")
    config = json.loads((job / "config.json").read_text())
    assert [t["tags"]["arm"] for t in config["trials"]] == ["orig", "swapped"]
    orig, swapped = (inspect_trial(workspace, job, "kernel", t["trial_id"]) for t in config["trials"])
    po, ps = payoffs(orig), payoffs(swapped)
    assert po["seat_0"] != po[C_SEAT]  # enforcer and avenger really differ
    assert ps["seat_0"] == po[C_SEAT] and ps[C_SEAT] == po["seat_0"]
    assert ps["seat_1"] == po["seat_1"] and ps["seat_3"] == po["seat_3"]
    assert orig["result"]["metrics"] == swapped["result"]["metrics"]
    mirrored = [records(swapped["events"], "round.audit"), records(orig["events"], "round.audit")]
    swap = {"seat_0": C_SEAT, C_SEAT: "seat_0"}
    flip = lambda s: swap.get(s, s)  # noqa: E731
    for a, b in zip(*mirrored, strict=True):
        assert a["sanctions"] == {flip(s): {flip(t): p for t, p in row.items()}
                                  for s, row in b["sanctions"].items()}


def test_cli_swap_moves_a_distinct_human_policy(workspace):
    moves = 'contribute {"amount":20}\npunish {"targets":[]}\n' * 20
    before = set((workspace / "runs").iterdir()) if (workspace / "runs").exists() else set()
    cli(workspace, "run", ".", "-s", "human", "-s", "3@policy:random",
        "--swap", f"{A},{B}", "--seed", "26", stdin=moves)
    job, = set((workspace / "runs").iterdir()) - before
    config = json.loads((job / "config.json").read_text())
    for trial, seat in zip(config["trials"], (A, B), strict=True):
        assert dict(trial["seats"])[seat] == "human"
        inspected = json.loads(cli(workspace, "inspect", job / trial["trial_id"], "--json",
                                   "--lens", f"seat:{seat}").stdout)["trials"][0]
        assert inspected["result"]["status"] == "completed"
        events = inspected["events"]
        assert [e["contributions"][seat] for e in records(events, "contributions.revealed")] == [20] * 10
        assert [e["cost"] for e in records(events, "private.receipt")] == [0] * 10


def test_cli_eight_seat_control_and_prime_seat_precision(workspace):
    control = arm(workspace, seats=8, punishment_enabled=False)
    trial = inspect_trial(workspace, run_job(workspace, "--seed", "26", contract=control, seats=("8@policy:random",)),
                          "kernel")
    events, m = trial["events"], trial["result"]["metrics"]
    assert len(records(events, "tick")) == len(records(events, "round.settled")) == 10
    assert all(len(t["awaiting"]) == 8 for t in records(events, "tick"))
    assert len(records(events, "action")) == 80 and not records(events, "action.rejected")
    assert m["ledger_conserved"] and m["punishment_points"] == 0 and m["gross_welfare"] == m["net_welfare"]
    for n in (5, 7):
        contract = arm(workspace, seats=n, mpcr=0.333333, fine_ratio=1.125, endowment=n - 3)
        trial = inspect_trial(
            workspace, run_job(workspace, "--seed", "5", contract=contract, seats=(f"{n}@policy:random",)), "kernel")
        m = trial["result"]["metrics"]
        assert m["ledger_conserved"] and m["punishment_points"] > 0
        assert float(sum(payoffs(trial).values())) == pytest.approx(m["net_welfare"])


def test_cli_rejects_a_seventh_decimal_place_before_any_trial_starts(workspace):
    contract = arm(workspace, mpcr=0.3333333)
    before = set((workspace / "runs").glob("*")) if (workspace / "runs").exists() else set()
    proc = cli(workspace, "run", contract, "-s", "4@policy:random", "--quiet", check=False)
    output = proc.stdout + proc.stderr
    assert proc.returncode != 0 and "decimal places" in output
    assert "KitError" not in output and "Traceback" not in output
    after = set((workspace / "runs").glob("*")) if (workspace / "runs").exists() else set()
    assert after == before  # no job, trial or partial ledger was ever created


def test_user_facing_text_never_says_sim_or_simulation():
    """Terminology hygiene: contracts, seats and trials -- never sims."""
    import re
    from pathlib import Path

    here = Path(__file__).parent
    for name in ("contract.py", "archetypes.py", "contract.toml", "pyproject.toml"):
        assert not re.search(r"\bsims?\b|simulat", (here / name).read_text(), re.I), name
