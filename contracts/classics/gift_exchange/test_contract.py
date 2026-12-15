"""Tests for classics/gift_exchange. Run with loop/.venv/bin/python -m pytest (needs `loop` CLI)."""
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
import contract as gx

LOOP = shutil.which("loop") or str(Path(sys.executable).parent / "loop")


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
    k = gx.GiftExchange()
    ctx = SimpleNamespace(trial=SimpleNamespace(params=params), rng=lambda *a: random.Random(0))
    k.seat_ids = tuple(s.seat_id for s in k.seats(params))
    k.state = k.setup(ctx)
    return k


def play(k, wages, efforts, emitted=None):
    emit = (lambda kind, data, **kw: emitted.append((kind, data, kw))) if emitted is not None else (lambda *a, **kw: None)
    st = k.state
    a = {f: gx.Offer(wage=w) for f, w in zip(gx.firms(4), wages)}
    k.step(st, a, None, emit)
    st.tick += 1
    a = {w: gx.Work(effort=e) for w, e in zip(gx.workers(4), efforts)}
    out = k.step(st, a, None, emit)
    st.tick += 1
    return out


def test_toml_matches_defaults():
    t = tomllib.loads((HERE / "contract.toml").read_text())
    assert t["contract"]["version"] == "0.2.5" and gx.parse_config(t["params"]) == gx.parse_config({})


@pytest.mark.parametrize("bad", [{"seats": 3}, {"seats": 0}, {"pairing": "x"}, {"rounds": 0},
                                 {"wage_min": 130}, {"cost": [3, 1]}])
def test_bad_params(bad):
    with pytest.raises(ValueError):
        gx.parse_config(bad)


def test_payoffs_exact():
    k = kit()
    play(k, [100, 20], [10, 1])
    s = k.state.payoffs
    assert s["firm_0"] == 12 * 10 - 100 and s["worker_0"] == 100 - 18
    assert s["firm_1"] == 12 - 20 and s["worker_1"] == 20 - 0


def test_legal_by_phase_and_range():
    k = kit()
    assert k.legal(k.state, "firm_0", gx.Offer(wage=20)) is None
    assert k.legal(k.state, "firm_0", gx.Offer(wage=19)) and k.legal(k.state, "firm_0", gx.Offer(wage=121))
    assert k.legal(k.state, "worker_0", gx.Work(effort=3))  # wrong phase
    assert k.active(k.state) == gx.firms(4)
    k.state.tick = 1
    assert k.active(k.state) == gx.workers(4)
    assert k.legal(k.state, "worker_0", gx.Work(effort=10)) is None
    assert k.legal(k.state, "worker_0", gx.Work(effort=11)) and k.legal(k.state, "worker_0", gx.Work(effort=0))


def test_pairing_partner_vs_stranger():
    p, s = gx.parse_config({}), gx.parse_config({"pairing": "stranger"})
    assert gx.match(p, 0) == gx.match(p, 5) == {"firm_0": "worker_0", "firm_1": "worker_1"}
    assert gx.match(s, 0) != gx.match(s, 1) and gx.match(s, 0) == gx.match(s, 2)


def test_missing_actions_default_to_nash():
    k = kit()
    k.step(k.state, {}, None, lambda *a, **kw: None)
    assert set(k.state.wages.values()) == {20}
    k.state.tick = 1
    k.step(k.state, {}, None, lambda *a, **kw: None)
    assert {h["effort"] for h in k.state.history} == {1}


def test_worker_lens_hides_other_wages():
    k, ev = kit(), []
    play(k, [90, 30], [5, 5], ev)
    offers = [(d, kw) for kind, d, kw in ev if kind == "wage.offer"]
    assert {kw["seat"]: d["wage"] for d, kw in offers} == {"worker_0": 90, "worker_1": 30}
    assert all(kw["vis"] == (kw["seat"],) for _, kw in offers)


def test_metrics_and_state_roundtrip():
    k = kit(rounds=2)
    play(k, [100, 20], [10, 1])
    state = gx.GiftState.model_validate(json.loads(k.state.model_dump_json()))  # snapshot/restore
    k.state = state
    out = play(k, [100, 20], [10, 1])
    m = out.metrics
    assert m["mean_wage"] == 60 and m["mean_effort"] == 5.5 and m["shirking_rate"] == 0.0
    assert m["wage_effort_correlation"] == pytest.approx(1.0)
    assert m["surplus_efficiency"] == pytest.approx((102 + 12) / (2 * 102))
    assert m["payoff_firm_0"] == 2 * 20 and sum(v for k_, v in m.items() if k_.startswith("payoff_")) == m["total_payoff"]


def test_shirking_rate():
    k = kit(rounds=1)
    m = play(k, [80, 80], [1, 4]).metrics
    assert m["shirking_rate"] == 0.5


def test_pearson_degenerate():
    assert gx.pearson([1, 1], [2, 3]) == 0.0 and gx.pearson([1], [1]) == 0.0


def test_live_nash_selfish(tmp_path):
    m = metrics(run(tmp_path, "-s", "4@py=policies:nash_selfish"))
    assert (m["mean_wage"], m["mean_effort"], m["wage_effort_correlation"]) == (20, 1, 0.0)
    assert m["surplus_efficiency"] == pytest.approx(12 / 102) and m["payoff_firm_0"] == 8 * -8


def test_live_reciprocal_beats_nash(tmp_path):
    m = metrics(run(tmp_path, "-s", "4@py=policies:reciprocal_fair"))
    assert m["mean_wage"] == 80 and m["mean_effort"] == 6.0 and m["shirking_rate"] == 0.0
    assert m["surplus_efficiency"] > 5 * 12 / 102 and m["payoff_worker_0"] > 8 * 20


def test_live_pause_resume(tmp_path):
    seats = ["-s", "4@py=policies:reciprocal_fair"]
    full = metrics(run(tmp_path, *seats))
    paused = run(tmp_path, *seats, "--stop-at", "tick=3")
    resumed = metrics(run(tmp_path, *seats, "--from", str(paused / "state.json")))
    assert resumed == full
