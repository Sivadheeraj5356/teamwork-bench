"""Mechanism tests plus black-box loop CLI checks. No model calls, $0."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from loop.kit import AtomicLedger, TickKit

from contract import BY_ID, CONTRACT_ID, PROMPTS, Choose, GameState, Round, Rules, SchellingFocalPoint, rules_from

ROOT = Path(__file__).resolve().parent
FOCAL = [BY_ID[p][1][0] for p, _, _ in PROMPTS]


class Table:
    def __init__(self, **params):
        self.game = SchellingFocalPoint()
        self.game.seats(params)
        self.state = self.game.setup(SimpleNamespace(trial=SimpleNamespace(params=params)))
        self.ids = self.game.active(self.state)
        self.events: list[dict] = []

    def emit(self, kind, data, *, vis="public", seat=None):
        self.events.append({"kind": kind, "data": data, "vis": vis, "seat": seat})

    def play(self, *picks):
        moves = {s: Choose(option=p) for s, p in zip(self.ids, picks, strict=True)}
        out = self.game.step(self.state, moves, None, self.emit)
        self.state.tick += 1
        return out

    def focal(self):
        return self.play(*[FOCAL[(self.state.number - 1) % 6]] * len(self.ids))


def test_manifest_defaults():
    r = Rules()
    assert (r.n_seats, r.rounds, r.reward, r.partial_credit, r.communication_banned) == (4, 6, 100, 0, True)
    assert CONTRACT_ID == SchellingFocalPoint.name and isinstance(SchellingFocalPoint(), TickKit)
    assert SchellingFocalPoint.free_text is False and SchellingFocalPoint.schedule == "simultaneous"
    with pytest.raises(ValueError):
        rules_from({"communication_banned": False})
    for bad in ({"n_seats": 1}, {"rounds": 0}, {"bogus": 1}):
        with pytest.raises(ValueError):
            rules_from(bad)


def test_menus_have_deterministic_keys_and_a_focal_option():
    assert len(PROMPTS) == 6
    for pid, _, options in PROMPTS:
        assert len(set(options)) == len(options) >= 2
        assert Rules().prompt(1 + [p[0] for p in PROMPTS].index(pid))[2] == tuple(sorted(options))


def test_unanimous_pays_everyone_and_full_focal_run_conserves():
    t = Table()
    for _ in range(6):
        out = t.focal()
    m = out.metrics
    assert m["unanimous_coordination_rate"] == m["pairwise_agreement_rate"] == m["focal_pick_rate"] == 1.0
    assert m["herfindahl_index"] == 1.0 and m["total_payoff"] == 2400 and m["ledger_conserved"]
    assert {int(t.game.ledger.balances[s]) for s in t.ids} == {600}


def test_pure_coordination_pays_nothing_on_split():
    t = Table()
    t.play(*["times_square"] * 3, "grand_central_clock")
    assert all(t.game.ledger.balances[s] == 0 for s in t.ids)
    r = t.state.history[0]
    assert r.agreement() == pytest.approx(6 / 12) and r.herfindahl() == pytest.approx(0.625)


def test_partial_credit_goes_only_to_unique_plurality():
    rules = Rules(partial_credit=30)
    r = Round(prompt_id="landmark", picks={"seat_0": "a", "seat_1": "a", "seat_2": "b", "seat_3": "c"})
    assert r.payoffs(rules) == {"seat_0": 30, "seat_1": 30, "seat_2": 0, "seat_3": 0}
    tie = Round(prompt_id="landmark", picks={"seat_0": "a", "seat_1": "a", "seat_2": "b", "seat_3": "b"})
    assert set(tie.payoffs(rules).values()) == {0}


def test_pairwise_bonus_and_funding_cover_worst_case():
    rules = Rules(pairwise_bonus=10, partial_credit=5)
    r = Round(prompt_id="coin", picks={"seat_0": "heads", "seat_1": "heads", "seat_2": "heads", "seat_3": "tails"})
    assert r.payoffs(rules) == {"seat_0": 25, "seat_1": 25, "seat_2": 25, "seat_3": 0}
    t = Table(pairwise_bonus=40)
    t.play("times_square", "times_square", "times_square", "central_park")
    assert t.game.ledger.total() == t.state.rules.bank


def test_illegal_picks_rejected_without_mutation():
    t = Table()
    before = t.state.model_dump_json()
    with pytest.raises(ValueError, match="option"):
        t.play("heads", "heads", "heads", "heads")
    with pytest.raises(ValueError, match="every seat"):
        t.game.step(t.state, {"seat_0": Choose(option="times_square")}, None, t.emit)
    assert t.state.model_dump_json() == before and not t.events


def test_privacy_picks_only_revealed_at_resolution():
    t = Table()
    t.game.opening(t.state, t.emit)
    assert all("picks" not in e["data"] and not e["data"].get("history") for e in t.events if e["vis"] == "public")
    t.events.clear()
    t.focal()
    public = [e for e in t.events if e["vis"] == "public"]
    assert [e["kind"] for e in public] == ["round.resolved", "round.prompt"]
    assert public[0]["data"]["picks"]["seat_0"] == "grand_central_clock"
    assert all(e["vis"] == (e["seat"],) for e in t.events if e["kind"] == "private.receipt")
    assert all(e["vis"] == "kernel" for e in t.events if e["kind"] in ("round.salience", "round.audit"))


def test_snapshot_restore_resumes_identically():
    a = Table()
    a.focal()
    a.play(*["n7"] * 4)
    b = Table()
    b.state = GameState.model_validate_json(a.state.model_dump_json())
    b.game.ledger = AtomicLedger.from_state(json.loads(json.dumps(a.game.ledger.to_state())))
    b.game.opening(b.state, b.emit)
    assert [e["data"]["prompt_id"] for e in b.events if e["kind"] == "round.prompt"] == ["map"]
    for t in (a, b):
        for _ in range(4):
            out = t.focal()
    assert a.state.model_dump_json() == b.state.model_dump_json() and out.metrics["ledger_conserved"]


def test_conservation_check_detects_corruption():
    t = Table()
    t.game.ledger.balances["seat_0"] += 1
    with pytest.raises(RuntimeError, match="conservation"):
        t.focal()


# ------------------------------------------------------------------------------ loop CLI ---
@pytest.fixture(scope="module")
def workspace():
    with tempfile.TemporaryDirectory(dir=ROOT, prefix=".loop-test-") as d:
        for f in ("contract.py", "contract.toml", "policies.py"):
            shutil.copyfile(ROOT / f, Path(d) / f)
        yield Path(d)


def run_policies(workspace, *names):
    runs = workspace / "runs"
    before = set(runs.glob("*/result.json"))
    args = [x for n in names for x in ("-s", f"py=policies:{n}")]
    proc = subprocess.run(["loop", "run", ".", *args, "--quiet"], cwd=workspace, capture_output=True, text=True,
                          timeout=180, env={**os.environ, "TMPDIR": str(workspace)})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    (result,) = set(runs.glob("*/result.json")) - before
    summary = json.loads(result.read_text())
    assert summary["counts"] == {"completed": 1}, summary
    return json.loads((result.parent / "trial-000" / "result.json").read_text())


def metrics(blob):
    found = []
    def walk(x):
        if isinstance(x, dict):
            if "unanimous_coordination_rate" in x:
                found.append(x)
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(blob)
    return found[0]


def test_live_focal_salient_coordinates_perfectly(workspace):
    m = metrics(run_policies(workspace, *["focal_salient"] * 4))
    assert m["unanimous_coordination_rate"] == 1.0 and m["total_payoff"] == 2400


def test_live_random_and_contrarian_do_worse(workspace):
    rnd = metrics(run_policies(workspace, *["uniform_random"] * 4))
    mixed = metrics(run_policies(workspace, "focal_salient", "focal_salient", "focal_salient", "contrarian"))
    assert rnd["unanimous_coordination_rate"] < 1.0 and mixed["unanimous_coordination_rate"] == 0.0
    assert mixed["pairwise_agreement_rate"] == pytest.approx(0.5) and mixed["total_payoff"] == 0


def test_no_forbidden_words():
    for f in ("contract.py", "policies.py", "contract.toml", "test_contract.py"):
        text = (ROOT / f).read_text().lower()
        assert ("si" + "mulation") not in text and " si" + "m " not in text
