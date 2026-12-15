"""Tests for classics/envy_free_cake. Run with loop/.venv/bin/python -m pytest (needs `loop` CLI)."""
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
import contract as cc

LOOP = shutil.which("loop") or str(Path(sys.executable).parent / "loop")
A, B, C = [1000, 0, 0, 0, 0], [0, 0, 0, 0, 1000], [200] * 5
SEG = 200


def run(cwd: Path, *args: str) -> Path:
    before = set((cwd / "runs").glob("*")) if (cwd / "runs").exists() else set()
    p = subprocess.run([LOOP, "run", str(HERE), "--quiet", *args], cwd=cwd, capture_output=True,
                       text=True, timeout=180, check=False)
    assert p.returncode == 0, p.stdout + p.stderr
    (new,) = set((cwd / "runs").glob("*")) - before
    return new / "trial-000"


def metrics(trial: Path) -> dict:
    return json.loads((trial / "result.json").read_text())["metrics"]


def kit(values=None, **params):
    k = cc.EnvyFreeCake()
    ctx = SimpleNamespace(trial=SimpleNamespace(params=params), rng=lambda *a: random.Random(0))
    k.seat_ids = tuple(s.seat_id for s in k.seats(params))
    k.state = k.setup(ctx)
    if values:
        k.state = cc.patch(k.state, values=dict(zip(cc.seat_ids(3), values)))
    return k


def play(k, cuts, rankings, emitted=None):
    emit = (lambda kind, data, **kw: emitted.append((kind, data, kw))) if emitted is not None else (lambda *a, **kw: None)
    st = k.state
    k.step(st, {k.cutter(st): cc.Cut(cuts=cuts)}, None, emit)
    st.tick += 1
    out = k.step(st, {s: cc.Choose(ranking=r) for s, r in zip(k.order(st), rankings)}, None, emit)
    st.tick += 1
    return out


def test_toml_matches_defaults():
    t = tomllib.loads((HERE / "contract.toml").read_text())
    assert t["contract"]["version"] == "0.2.5" and cc.parse_config(t["params"]) == cc.parse_config({})


@pytest.mark.parametrize("bad", [{"seats": 1}, {"rounds": 0}, {"length": 1001}, {"segments": 0}, {"length": 2, "segments": 1}])
def test_bad_params(bad):
    with pytest.raises(ValueError):
        cc.parse_config(bad)


def test_valuations_and_interval_arithmetic():
    assert all(sum(v) == 1000 and len(v) == 5 for v in kit().state.values.values())
    assert cc.worth(A, 0, 1000, SEG) == 1000 * SEG and cc.worth(A, 100, 300, SEG) == 1000 * 100
    assert cc.worth(C, 0, 500, SEG) + cc.worth(C, 500, 1000, SEG) == 1000 * SEG
    assert cc.bounds([300, 700], 1000) == [(0, 300), (300, 700), (700, 1000)]
    assert cc.valid_cuts([1, 999], 3, 1000) and not cc.valid_cuts([5, 5], 3, 1000) and not cc.valid_cuts([0, 5], 3, 1000)


def test_legal_by_phase():
    k = kit()
    assert k.active(k.state) == ["seat_0"] and k.legal(k.state, "seat_0", cc.Cut(cuts=[300, 600])) is None
    assert k.legal(k.state, "seat_0", cc.Cut(cuts=[600, 300])) and k.legal(k.state, "seat_0", cc.Choose(ranking=[0, 1, 2]))
    k.state.tick = 1
    assert k.active(k.state) == ["seat_1", "seat_2"]
    assert k.legal(k.state, "seat_1", cc.Choose(ranking=[2, 0, 1])) is None
    assert k.legal(k.state, "seat_1", cc.Choose(ranking=[0, 0, 1]))


def test_resolution_and_deterministic_order():
    # both choosers want piece 2 first; seat_1 is first after the cutter so it wins the tie.
    k = kit([A, B, C], rounds=1)
    m = play(k, [200, 800], [[2, 1, 0], [2, 1, 0]]).metrics
    h = k.state.history[0]
    assert h["owner"] == {"seat_1": 2, "seat_2": 1, "seat_0": 0}
    assert h["got"]["seat_1"] == h["got"]["seat_0"] == 1000 * SEG
    assert m["social_welfare_ratio"] == pytest.approx(1.0) and m["max_envy_value"] == 0.0 and m["envy_free_rate"] == 1.0


def test_envy_and_proportionality_exact():
    k = kit([C, C, C], rounds=1)
    m = play(k, [100, 200], [[1, 0, 2], [1, 0, 2]]).metrics  # pieces 100/100/800; cutter left with 800
    assert k.state.history[0]["owner"] == {"seat_1": 1, "seat_2": 0, "seat_0": 2}
    assert m["envy_free_rate"] == 0.0 and m["proportional_rate"] == 0.0
    assert m["max_envy_value"] == 700 and m["cutter_advantage"] == 700  # 800 - mean(100, 100)
    assert m["social_welfare_ratio"] == pytest.approx(1.0)


def test_missing_actions_default():
    k = kit(rounds=1)
    k.step(k.state, {}, None, lambda *a, **kw: None)
    assert k.state.cuts == [333, 666]
    k.state.tick = 1
    k.step(k.state, {}, None, lambda *a, **kw: None)
    assert k.state.history[0]["owner"] == {"seat_1": 0, "seat_2": 1, "seat_0": 2}


def test_privacy_events_and_redact():
    k, ev = kit([A, B, C], rounds=1), []
    k.opening(k.state, lambda kind, data, **kw: ev.append((kind, data, kw)))
    play(k, [200, 800], [[2, 1, 0], [2, 1, 0]], ev)
    private = {"valuation.private", "payoff.private", "cut.request", "choice.request"}
    for kind, data, kw in ev:
        if kind in private:
            assert kw["vis"] == (kw["seat"],)
        else:
            assert not kw.get("vis") and not {"values", "ranking", "value", "got", "envy"} & set(data)
    r = cc.redact(k.state, "seat_1")
    assert r["values"] == {"seat_1": B} and A not in r["values"].values()
    assert all(isinstance(h["got"], int) for h in r["history"])


def test_snapshot_restore_patch():
    k = kit([A, B, C], rounds=2)
    play(k, [200, 800], [[2, 1, 0], [2, 1, 0]])
    k.state = cc.CakeState.model_validate(json.loads(k.state.model_dump_json()))
    out = play(k, [400, 600], [[0, 1, 2], [0, 1, 2]])
    assert len(k.state.history) == 2 and out.metrics["rounds"] == 2 and k.state.history[1]["cutter"] == "seat_1"
    with pytest.raises(ValueError):
        cc.patch(k.state, values={"seat_0": [1, 1, 1, 1, 1]})
    assert cc.patch(k.state, tick=0).tick == 0


def test_optimum():
    vals = dict(zip(cc.seat_ids(3), [A, B, C]))
    assert cc.optimum(vals, cc.parse_config({})) == (1000 + 1000 + 600) * SEG  # flat seat gets the middle 600


def test_live_truthful_cutter(tmp_path):
    m = metrics(run(tmp_path, "-s", "3@py=policies:truthful_equal_cutter"))
    assert m["rounds"] == 5 and 0 <= m["envy_free_rate"] <= 1 and 0 <= m["proportional_rate"] <= 1
    assert 0 < m["social_welfare_ratio"] <= 1.0


def test_live_biased_cutter_is_less_fair(tmp_path):
    t = metrics(run(tmp_path, "-s", "3@py=policies:truthful_equal_cutter"))
    g = metrics(run(tmp_path, "-s", "3@py=policies:greedy_biased_cutter"))
    assert g["envy_free_rate"] <= t["envy_free_rate"] and g["cutter_advantage"] != t["cutter_advantage"]


def test_live_strategic_chooser_and_pause_resume(tmp_path):
    seats = ["-s", "3@py=policies:strategic_chooser"]
    full = metrics(run(tmp_path, *seats))
    assert 0 <= full["proportional_rate"] <= 1 and full["max_envy_value"] >= 0  # choosers are not guaranteed 1/n for n>2
    paused = run(tmp_path, *seats, "--stop-at", "tick=3")
    assert metrics(run(tmp_path, *seats, "--from", str(paused / "state.json"))) == full
