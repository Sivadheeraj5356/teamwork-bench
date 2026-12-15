"""Tests for classics/baron_ferejohn. Run with loop/.venv/bin/python -m pytest (needs `loop` CLI)."""
from __future__ import annotations

import json
import random
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import contract as bf  # noqa: E402
import policies as pol  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

LOOP = shutil.which("loop") or str(Path(sys.executable).parent / "loop")
NOOP = lambda *a, **kw: None  # noqa: E731


def run(cwd: Path, *args: str) -> Path:
    before = set((cwd / "runs").glob("*")) if (cwd / "runs").exists() else set()
    p = subprocess.run([LOOP, "run", str(HERE), "--quiet", *args], cwd=cwd, capture_output=True,
                       text=True, timeout=180, check=False)
    assert p.returncode == 0, p.stdout + p.stderr
    (new,) = set((cwd / "runs").glob("*")) - before
    return new / "trial-000"


def metrics(trial: Path) -> dict:
    return json.loads((trial / "result.json").read_text())["metrics"]


def kit(**params):
    k = bf.BaronFerejohn()
    ctx = SimpleNamespace(trial=SimpleNamespace(params=params), rng=lambda *a: random.Random(0))
    k.seat_ids = tuple(s.seat_id for s in k.seats(params))
    k.state = k.setup(ctx)
    return k


def rnd(k, alloc, yes, emitted=None):
    """One full round: propose tick then vote tick; `yes` = number of yes voters (seat_0 first)."""
    emit = (lambda kind, data, **kw: emitted.append((kind, data, kw))) if emitted is not None else NOOP
    st = k.state
    k.step(st, {k.proposer(st): bf.Propose(alloc=alloc)}, None, emit)
    st.tick += 1
    out = k.step(st, {s: bf.Vote(yes=i < yes) for i, s in enumerate(k.seat_ids)}, None, emit)
    st.tick += 1
    return out


def test_toml_matches_defaults():
    t = tomllib.loads((HERE / "contract.toml").read_text())
    assert t["contract"]["version"] == "0.2.5" and bf.parse_config(t["params"]) == bf.parse_config({})


BAD = [{"n_seats": 4}, {"n_seats": 1}, {"pie_cents": 0}, {"max_rounds": 0}, {"discount_bps": 10001}]


@pytest.mark.parametrize("bad", BAD)
def test_bad_params(bad):
    with pytest.raises(ValueError):
        bf.parse_config(bad)


def test_recognition_deterministic_and_legal():
    k = kit()
    assert k.state.proposers == kit().state.proposers and len(k.state.proposers) == 8
    assert k.active(k.state) == [k.state.proposers[0]]
    p = k.proposer(k.state)
    assert k.legal(k.state, p, bf.Propose(alloc=[200] * 5)) is None
    for bad in ([200] * 4, [-1, 500, 500, 0, 0], [201] * 5):
        assert k.legal(k.state, p, bf.Propose(alloc=bad))
    assert k.legal(k.state, p, bf.Vote(yes=True))
    k.state.tick = 1
    assert k.active(k.state) == list(k.seat_ids) and k.legal(k.state, "seat_1", bf.Propose(alloc=[0] * 5))


def test_strict_majority_threshold():
    k = kit()
    assert rnd(k, [200] * 5, yes=2) is None and k.state.current_pie_cents == 850  # 2 of 5 fails
    out = rnd(k, [170] * 5, yes=3)  # 3 of 5 passes
    assert out.metrics["agreed"] == 1 and out.metrics["rounds_to_agreement"] == 2
    assert len(k.state.history) == 2 and k.state.history[0]["passed"] is False


def test_decay_integer_floor_and_exhaustion():
    k = kit(pie_cents=999, max_rounds=3)
    assert [bf.decay(p, 8500) for p in (999, 849, 721)] == [849, 721, 612]
    rnd(k, [0] * 5, 0)
    rnd(k, [0] * 5, 0)
    assert k.state.current_pie_cents == 721
    m = rnd(k, [0] * 5, 0).metrics
    assert m["agreed"] == 0 and m["surplus_efficiency"] == 0 and m["rounds_to_agreement"] == 3
    assert m["payout_cents_seat_0"] == 0 and m["proposer_share"] == 0


def test_metrics_mwc_exact():
    k = kit()
    p = int(k.proposer(k.state)[5:])
    alloc = [0] * 5
    alloc[p], alloc[(p + 1) % 5], alloc[(p + 2) % 5] = 700, 150, 150
    m = rnd(k, alloc, yes=3).metrics
    assert m["min_winning_coalition"] == 1 and m["surplus_efficiency"] == 1.0 and m["proposer_share"] == 0.7
    assert m["payoff_gini"] == pytest.approx(sum(abs(a - b) for a in alloc for b in alloc) / (2 * 5 * 1000))
    assert sum(m[f"payout_cents_seat_{i}"] for i in range(5)) == 1000 and m[f"payout_cents_seat_{p}"] == 700


def test_non_mwc_and_inefficient_split():
    k = kit()
    m = rnd(k, [100] * 5, yes=5).metrics  # leaves half the pie undistributed
    assert m["min_winning_coalition"] == 0 and m["surplus_efficiency"] == 0.5 and m["payoff_gini"] == 0.0


def test_missing_actions_default():
    k = kit()
    k.step(k.state, {}, None, NOOP)
    assert k.state.alloc == [200] * 5
    k.state.tick = 1
    assert k.step(k.state, {}, None, NOOP) is None and k.state.current_pie_cents == 850  # missing votes = no
    k2 = kit(pie_cents=1003)
    k2.step(k2.state, {}, None, NOOP)
    assert sum(k2.state.alloc) == 1003 and k2.state.alloc[int(k2.proposer(k2.state)[5:])] == 203


def test_events_public_and_requests_private():
    k, ev = kit(), []
    k.opening(k.state, lambda kind, data, **kw: ev.append((kind, data, kw)))
    rnd(k, [200] * 5, 5, ev)
    for kind, _, kw in ev:
        if kind in ("propose.request", "vote.request"):
            assert len(kw["vis"]) == 1 and kw["vis"] == (kw["seat"],)
        else:
            assert not kw.get("vis")
    assert [e[0] for e in ev].count("vote.request") == 5


def test_snapshot_restore_patch():
    k = kit()
    rnd(k, [0] * 5, 0)
    k.state = bf.BFState.model_validate(json.loads(k.state.model_dump_json()))
    assert k.state.current_pie_cents == 850 and k.state.tick == 2 and len(k.state.history) == 1
    assert rnd(k, [170] * 5, 5).metrics["rounds_to_agreement"] == 2
    with pytest.raises(ValueError):
        bf.patch(k.state, current_pie_cents=5000)
    assert bf.patch(k.state, tick=0).tick == 0


def test_policy_helpers():
    m = {"n_seats": 5, "current_pie_cents": 1000, "discount_bps": 8500}
    assert pol.cont(m) == 170
    a = pol.mwc("seat_3", m)
    assert sum(a) == 1000 and sum(x > 0 for x in a) == 3 and a[3] == 658 and a[4] == a[0] == 171
    assert pol.equal("seat_1", {**m, "current_pie_cents": 1003}) == [200, 203, 200, 200, 200]


@pytest.mark.parametrize("fn", ["mwc_proposer", "greedy_voter"])
def test_live_mwc_agrees_round_one(tmp_path, fn):
    m = metrics(run(tmp_path, "-s", f"5@py=policies:{fn}"))
    assert m["agreed"] == 1 and m["rounds_to_agreement"] == 1 and m["min_winning_coalition"] == 1
    assert m["surplus_efficiency"] == 1.0 and 0.6 < m["proposer_share"] < 0.7


def test_live_equal_split_and_pause_resume(tmp_path):
    seats = ["-s", "5@py=policies:equal_split_proposer"]
    full = metrics(run(tmp_path, *seats))
    assert full["agreed"] == 1 and full["proposer_share"] == pytest.approx(0.2) and full["payoff_gini"] == 0.0
    paused = run(tmp_path, *seats, "--stop-at", "tick=1")
    assert metrics(run(tmp_path, *seats, "--from", str(paused / "state.json"))) == full
