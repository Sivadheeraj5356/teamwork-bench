"""Kidney exchange tests: cycle packing, privacy, hooks, snapshot/patch, live `loop run`."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import contract as c

HERE = Path(__file__).resolve().parent
LOOP = shutil.which("loop") or str(HERE.parent / "loop/.venv/bin/loop")
CYCLE3 = [[["O", "A"]], [["A", "B"]], [["B", "O"]]]  # one 3-cycle (0->1->2->0) plus a 2-cycle (1,2)


def cfg(**kw):
    return c.parse_config(kw)


def ctx(seed=0, **kw):
    return SimpleNamespace(trial=SimpleNamespace(params=cfg(**kw), seats=(), seed=seed))


def play(k, st, pick):
    out, ev = None, []
    while out is None:
        acts = {s: c.Submit(pair_ids=pick(h, st)) for h, s in enumerate(st.seat_ids)}
        out = k.step(st, acts, None, lambda *a, **kw: ev.append((a, kw)))
    return out.metrics, ev


def test_config_and_blood():
    assert c.can_give("O", "A") and c.can_give("A", "AB") and not c.can_give("A", "B")
    for bad in ({"n_seats": 1}, {"max_cycle_len": 4}, {"pairs_per_hospital": 0}):
        with pytest.raises(ValueError):
            cfg(**bad)


def test_exact_packing_prefers_three_cycle():
    pair_of = {0: ["O", "A"], 1: ["A", "B"], 2: ["B", "O"]}
    assert c.best_packing([0, 1, 2], pair_of, 3) == [(0, 1, 2)]
    assert c.best_packing([0, 1, 2], pair_of, 2) == [(1, 2)]  # deterministic, 2-cycles only


def test_withholding_destroys_three_cycle():
    full = c.clear(CYCLE3, [{0}, {0}, {0}], 3)
    assert sum(map(len, full["cycles"])) == 3
    held = c.clear(CYCLE3, [{0}, {0}, set()], 3)  # hospital 2 withholds its lone pair
    assert held["cycles"] == [] and held["by_hospital"] == [0, 0, 0]


def test_truthful_is_optimal_and_withholding_never_helps():
    k = c.KidneyExchange()
    m, _ = play(k, k.setup(ctx(seed=3)), lambda h, st: list(range(3)))
    assert m["allocative_efficiency"] == 1 and m["withholding_rate"] == 0
    assert m["total_transplants"] == m["global_optimal_transplants"]
    k2 = c.KidneyExchange()
    m2, _ = play(k2, k2.setup(ctx(seed=3)), lambda h, st: [])  # everyone withholds
    assert m2["withholding_rate"] == 1 and m2["total_transplants"] <= m["total_transplants"]
    assert m2["global_optimal_transplants"] == m["global_optimal_transplants"]


def test_three_way_metric_and_per_seat():
    k = c.KidneyExchange()
    st = k.setup(ctx(n_seats=3, pairs_per_hospital=1, rounds=1))
    st.pairs = CYCLE3
    m, _ = play(k, st, lambda h, s: [0])
    assert m["three_way_cycle_transplants"] == 3 and m["total_transplants"] == 3
    assert [m[f"transplants_seat_0{i}"] for i in range(3)] == [1, 1, 1]


def test_privacy_before_settlement():
    k = c.KidneyExchange()
    st, ev = k.setup(ctx(seed=1, rounds=2)), []
    k.opening(st, lambda kind, data, **kw: ev.append((kind, data, kw)))
    for kind, data, kw in ev:
        assert kind == "kidney.open" or (kind == "pairs" and len(kw["vis"]) == 1)
        assert kind != "kidney.open" or "pairs" not in data
    k.step(st, {}, None, lambda kind, data, **kw: ev.append((kind, data, kw)))
    pub = [d for kind, d, kw in ev if kind == "round.result"]
    assert pub == [{"round": 1, "transplants": pub[0]["transplants"]}]


def test_legal_and_missing_default():
    k = c.KidneyExchange()
    st = k.setup(ctx(rounds=1))
    assert k.legal(st, "seat_00", c.Submit(pair_ids=[3])) and k.legal(st, "seat_00", c.Submit(pair_ids=[1, 1]))
    assert k.legal(st, "seat_00", c.Submit(pair_ids=[0, 2])) is None
    out = k.step(st, {}, None, lambda *a, **kw: None)  # nobody acts -> submit all
    assert out.metrics["missing_decisions"] == 4 and out.metrics["withholding_rate"] == 0


def test_snapshot_restore_patch():
    k = c.KidneyExchange()
    st = k.setup(ctx(rounds=3))
    k.step(st, {}, None, lambda *a, **kw: None)
    back = k.restore(json.loads(json.dumps(k.snapshot(st))))
    assert back == st and back.round_idx == 1
    assert k.patch(back, max_cycle_len=2).cfg["max_cycle_len"] == 2 and back.cfg["max_cycle_len"] == 3
    with pytest.raises(ValueError):
        k.patch(back, n_seats=5)


def run_cli(tmp: Path, *args: str) -> dict:
    subprocess.run([LOOP, "run", str(HERE), "--quiet", *args], cwd=tmp, check=True,
                   capture_output=True, text=True, timeout=180)
    return json.loads(max((tmp / "runs").glob("*/trial-000/result.json")).read_text())["metrics"]


def test_live_truthful_submit_all(tmp_path):
    m = run_cli(tmp_path, "-s", "4@py=policies:truthful_submit_all", "--seed", "1")
    assert m["allocative_efficiency"] == 1 and m["withholding_rate"] == 0


def test_live_selfish_withholder(tmp_path):
    m = run_cli(tmp_path, "-s", "4@py=policies:selfish_withholder", "--seed", "1")
    assert m["withholding_rate"] > 0 and m["total_transplants"] <= m["global_optimal_transplants"]
