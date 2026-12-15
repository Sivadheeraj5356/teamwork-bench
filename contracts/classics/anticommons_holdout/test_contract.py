"""Anticommons contract tests: pure economics, hooks, snapshot/patch, live `loop run`."""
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


def ctx(**kw):
    return SimpleNamespace(trial=SimpleNamespace(params=cfg(**kw), seats=(), seed=0))


def test_settle_success_and_collapse():
    ok, pay, dev = c.settle([200] * 5, cfg())
    assert ok and pay == [200] * 5 and dev == 0
    ok, pay, dev = c.settle([100, 100, 100, 100, 100], cfg())
    assert ok and dev == 500
    ok, pay, dev = c.settle([201] * 5, cfg())
    assert not ok and pay == [40] * 5 and dev == 0


def test_gini_and_config():
    assert c.gini([5, 5, 5]) == 0 and c.gini([0, 0]) == 0
    assert c.gini([0, 0, 0, 10]) == pytest.approx(0.75)
    with pytest.raises(ValueError):
        cfg(seats=1)
    with pytest.raises(ValueError):
        cfg(outside_option_cents=250)  # n*outside > V


def play(k, st, asks):
    out, ev = None, []
    while out is None:
        out = k.step(st, {s: c.Ask(ask_cents=a) for s, a in zip(st.seat_ids, asks, strict=True)}, None,
                     lambda *a, **kw: ev.append(a))
    return out.metrics


def test_equal_split_metrics():
    k = c.AnticommonsHoldout()
    m = play(k, k.setup(ctx()), [200] * 5)
    assert m["holdout_failure_rate"] == 0 and m["deal_success_rate"] == 1
    assert m["social_efficiency"] == 1 and m["total_surplus_destroyed_cents"] == 0
    assert m["mean_total_asks_ratio"] == 1 and m["ask_gini"] == 0 and m["earnings_seat_00"] == 1600


def test_greedy_collapse_metrics():
    k = c.AnticommonsHoldout()
    m = play(k, k.setup(ctx()), [1000] * 5)
    assert m["holdout_failure_rate"] == 1 and m["total_surplus_destroyed_cents"] == 8 * 800
    assert m["social_efficiency"] == pytest.approx(200 / 1000) and m["mean_total_asks_ratio"] == 5
    assert m["earnings_seat_03"] == 8 * 40


def test_single_holdout_destroys_deal():
    k = c.AnticommonsHoldout()
    m = play(k, k.setup(ctx(rounds=2)), [100, 100, 100, 100, 601])
    assert m["holdout_failure_rate"] == 1 and m["ask_gini"] > 0.4


def test_legal_and_default_ask():
    k = c.AnticommonsHoldout()
    st = k.setup(ctx(rounds=1))
    assert k.legal(st, "seat_00", c.Ask(ask_cents=1001)) and k.legal(st, "seat_00", c.Ask(ask_cents=-1))
    assert k.legal(st, "seat_00", c.Ask(ask_cents=1000)) is None
    out = k.step(st, {}, None, lambda *a, **kw: None)  # nobody acts -> equal split clears
    assert out.metrics["missing_decisions"] == 5 and out.metrics["holdout_failure_rate"] == 0


def test_board_gating():
    for board in (False, True):
        k = c.AnticommonsHoldout()
        st, ev = k.setup(ctx(board_enabled=board, rounds=2)), []
        k.step(st, {}, None, lambda kind, *a, _e=ev, **kw: _e.append(kind))
        assert ("round.result" in ev) == board and "receipt" in ev


def test_snapshot_restore_patch():
    k = c.AnticommonsHoldout()
    st = k.setup(ctx(rounds=3))
    k.step(st, {s: c.Ask(ask_cents=900) for s in st.seat_ids}, None, lambda *a, **kw: None)
    back = k.restore(json.loads(json.dumps(k.snapshot(st))))
    assert back == st and back.round_idx == 1 and back.failures == 1
    p = k.patch(back, board_enabled=True)
    assert p.cfg["board_enabled"] and not back.cfg["board_enabled"]
    with pytest.raises(ValueError):
        k.patch(back, seats=4)


def run_cli(tmp: Path, *args: str) -> dict:
    subprocess.run([LOOP, "run", str(HERE), "--quiet", *args], cwd=tmp, check=True,
                   capture_output=True, text=True, timeout=180)
    return json.loads(max((tmp / "runs").glob("*/trial-000/result.json")).read_text())["metrics"]


def test_live_equal_split(tmp_path):
    m = run_cli(tmp_path, "-s", "5@py=policies:equal_split", "--seed", "1")
    assert m["deal_success_rate"] == 1 and m["social_efficiency"] == 1


def test_live_greedy_holdout(tmp_path):
    m = run_cli(tmp_path, "-s", "5@py=policies:greedy_holdout", "--seed", "1")
    assert m["holdout_failure_rate"] == 1 and m["total_surplus_destroyed_cents"] == 6400


def test_live_adaptive_conceder(tmp_path):
    m = run_cli(tmp_path, "-s", "5@py=policies:adaptive_conceder", "--seed", "1")
    assert 0 < m["holdout_failure_rate"] < 1 and m["deal_success_rate"] > 0
