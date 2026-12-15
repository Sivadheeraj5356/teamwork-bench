"""Braess contract tests: pure economics, hooks, snapshot/patch, live `loop run`."""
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


def cfg(**kw):
    return c.parse_config(kw)


def test_closed_split_is_1500():
    k = cfg(shortcut_open=False)
    assert c.delays({"top": 4, "bot": 4, "zigzag": 0}, k) == {"top": 1500, "bot": 1500}
    assert c.optimum_ms(k) == 1500


def test_zigzag_dominates_and_costs_2000():
    k = cfg()
    d = c.delays({"top": 0, "bot": 0, "zigzag": 8}, k)
    assert d["zigzag"] == 2000
    # lone deviation from all-zigzag to top gains nothing (Nash)
    assert c.delays({"top": 1, "bot": 0, "zigzag": 7}, k)["top"] >= 2000  # no profitable deviation
    # at the 50/50 split, switching to zigzag is strictly better
    assert c.delays({"top": 3, "bot": 4, "zigzag": 1}, k)["zigzag"] < c.delays({"top": 4, "bot": 4, "zigzag": 0}, cfg(shortcut_open=False))["top"]
    assert c.optimum_ms(k) == 1500  # planner ignores the shortcut


def test_shortcut_cost_and_rounding():
    assert c.delays({"top": 0, "bot": 0, "zigzag": 8}, cfg(shortcut_cost=500))["zigzag"] == 2500
    assert c.edge(1, 3) == 333 and c.edge(2, 3) == 667


def test_config_validation():
    with pytest.raises(ValueError):
        cfg(seats=1)


def ctx(**kw):
    p = cfg(**kw)
    return SimpleNamespace(trial=SimpleNamespace(params=p, seats=(), seed=0))


def play(k: c.BraessParadox, st, pick):
    ev = []
    out = None
    while out is None:
        acts = {s: c.Route(choice=pick) for s in st.seat_ids}
        out = k.step(st, acts, None, lambda *a, **kw: ev.append((a, kw)))
    return out.metrics


def test_all_zigzag_metrics():
    k = c.BraessParadox()
    m = play(k, k.setup(ctx()), "zigzag")
    assert m["mean_latency_ms"] == 2000 and m["social_optimal_latency_ms"] == 1500
    assert m["price_of_anarchy"] == pytest.approx(4 / 3) and m["braess_degradation_ms"] == 500
    assert m["zigzag_share"] == 1.0 and m["latency_seat_00"] == 20000


def test_split_closed_metrics_and_legal():
    k = c.BraessParadox()
    st = k.setup(ctx(shortcut_open=False))
    assert k.legal(st, "seat_00", c.Route(choice="zigzag"))
    assert k.legal(st, "seat_00", c.Route(choice="top")) is None
    st2 = k.setup(ctx(shortcut_open=False))
    ev = []
    out = None
    while out is None:
        acts = {s: c.Route(choice="top" if i % 2 else "bot") for i, s in enumerate(st2.seat_ids)}
        out = k.step(st2, acts, None, lambda *a, **kw: ev.append(a))
    assert out.metrics["mean_latency_ms"] == 1500 and out.metrics["braess_degradation_ms"] == 0
    assert out.metrics["price_of_anarchy"] == 1.0


def test_board_gating():
    for board in (False, True):
        k = c.BraessParadox()
        st, ev = k.setup(ctx(board_enabled=board, rounds=2)), []
        k.step(st, {}, None, lambda kind, *a, _e=ev, **kw: _e.append(kind))
        assert ("round.result" in ev) == board and "receipt" in ev


def test_snapshot_restore_patch():
    k = c.BraessParadox()
    st = k.setup(ctx(rounds=3))
    k.step(st, {s: c.Route(choice="zigzag") for s in st.seat_ids}, None, lambda *a, **kw: None)
    snap = json.loads(json.dumps(k.snapshot(st)))
    back = k.restore(snap)
    assert back == st and back.round_idx == 1
    closed = k.patch(back, shortcut_open=False)
    assert closed.cfg["shortcut_open"] is False and back.cfg["shortcut_open"] is True
    with pytest.raises(ValueError):
        k.patch(back, seats=4)


def run_cli(tmp: Path, *args: str) -> dict:
    subprocess.run([LOOP, "run", str(HERE), "--quiet", *args], cwd=tmp, check=True,
                   capture_output=True, text=True, timeout=180)
    res = max((tmp / "runs").glob("*/trial-000/result.json"))
    return json.loads(res.read_text())["metrics"]


def test_live_loop_run_paradox(tmp_path):
    m = run_cli(tmp_path, "-s", "8@py=policies:rational_myopic", "--seed", "1")
    assert m["mean_latency_ms"] == 2000 and m["zigzag_share"] == 1.0


def test_live_loop_run_planner(tmp_path):
    m = run_cli(tmp_path, "-s", "8@py=policies:social_planner", "--seed", "1")
    assert m["mean_latency_ms"] == 1500 and m["braess_degradation_ms"] == 0
