"""CDA contract tests: equilibrium math, matching, privacy, snapshot/restore, live `loop run`."""
from __future__ import annotations

import json
import random
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import contract as c

HERE = Path(__file__).resolve().parent
LOOP = shutil.which("loop") or str(HERE.parent / "loop/.venv/bin/loop")


def mk(**kw):
    k = c.ContinuousDoubleAuction()
    ctx = SimpleNamespace(trial=SimpleNamespace(params=kw, seed=0), rng=lambda *a: random.Random(7))
    k.seat_ids = tuple(c.seat_ids(c.parse_config(kw)["n_seats"]))
    return k, k.setup(ctx)


def tick(k, st, acts, ev=None):
    ev = [] if ev is None else ev
    return k.step(st, acts, None, lambda kind, data=None, **kw: ev.append((kind, data, kw)))


def test_equilibrium_analytic():
    sched = c.deal(c.parse_config({}), 0)
    assert c.equilibrium(sched) == (80, 5, 120 - 40 + 112 - 48 + 104 - 56 + 90 - 70 + 82 - 78)
    assert c.equilibrium(c.deal(c.parse_config({}), 6))[0] == 86


def test_config_validation():
    for bad in ({"n_seats": 3}, {"rounds": 0}, {"units_per_seat": 9}):
        with pytest.raises(ValueError):
            c.parse_config(bad)


def test_legal_no_loss_and_side():
    k, st = mk()
    v = st.sched["buyer_00"][0]
    assert k.legal(st, "buyer_00", c.Order(kind="bid", price=v)) is None
    assert k.legal(st, "buyer_00", c.Order(kind="bid", price=v + 1))
    assert k.legal(st, "buyer_00", c.Order(kind="ask", price=v))
    assert k.legal(st, "seller_00", c.Order(kind="ask", price=st.sched["seller_00"][0] - 1))
    assert k.legal(st, "seller_00", c.Order(kind="cancel")) is None


def test_cross_trades_at_standing_price_and_accounting():
    k, st = mk()
    bv, sc = st.sched["buyer_00"][0], st.sched["seller_00"][0]
    ev = []
    # buyer_00 sorts first: rests at bv-20; seller_00 then crosses by asking sc and trades at the standing bid
    tick(k, st, {"buyer_00": c.Order(kind="bid", price=bv - 20), "seller_00": c.Order(kind="ask", price=sc)}, ev)
    t = [d for kind, d, _ in ev if kind == "trade"]
    assert len(t) == 1 and t[0]["price"] == bv - 20
    assert st.cash["buyer_00"] == 20 and st.cash["seller_00"] == bv - 20 - sc
    assert st.done["buyer_00"] == 1 and not st.book


def test_best_price_priority_and_cancel():
    k, st = mk()
    s0, s1 = st.sched["seller_00"][0], st.sched["seller_01"][0]
    tick(k, st, {"seller_00": c.Order(kind="ask", price=s0 + 30), "seller_01": c.Order(kind="ask", price=s1 + 10)})
    assert k._public_book(st)["best_ask"] == min(s0 + 30, s1 + 10)
    tick(k, st, {"seller_00": c.Order(kind="cancel"), "seller_01": c.Order(kind="cancel")})
    assert k._public_book(st) == {"best_bid": None, "best_ask": None}


def test_privacy_events_and_redact():
    k, st = mk()
    ev = []
    k.opening(st, lambda kind, data=None, **kw: ev.append((kind, data, kw)))
    for kind, data, kw in ev:
        if kind == "endowment":
            assert len(kw["vis"]) == 1 and kw["seat"] == kw["vis"][0]
        else:
            assert "values" not in data and "costs" not in data
    tick(k, st, {"buyer_00": c.Order(kind="bid", price=50)}, ev)
    pub = json.dumps([(kd, d) for kd, d, kw in ev if "vis" not in kw])
    for s in st.seat_ids:
        for x in st.sched[s]:
            assert f'"values": [{x}' not in pub and f'"costs": [{x}' not in pub
    r = k.redact(st, "buyer_00")
    assert r["schedule"] == st.sched["buyer_00"] and "seller_00" not in json.dumps(r)


def run_all(k, st, picker):
    out, ev = None, []
    while out is None:
        out = tick(k, st, {s: picker(st, s) for s in st.seat_ids}, ev)
    return out.metrics


def truthful(st, s):
    k = st.done[s]
    if k >= st.cfg["units_per_seat"]:
        return c.Order(kind="pass")
    v = st.sched[s][k]
    return c.Order(kind="bid", price=v) if c.is_buyer(s) else c.Order(kind="ask", price=v)


def test_full_run_metrics_bounded():
    k, st = mk()
    m = run_all(k, st, truthful)
    assert 0 < m["allocative_efficiency"] <= 1.0 and m["trades_count"] > 0
    assert m["equilibrium_quantity"] == sum(x["q"] for x in st.ce) and m["price_convergence_mae"] >= 0
    assert sum(v for key, v in m.items() if key.startswith("surplus_")) == m["realized_surplus"]
    assert st.round_idx == 3
    m2 = run_all(*mk(), truthful)
    assert m == m2  # deterministic


def test_no_trade_no_loss():
    k, st = mk()
    m = run_all(k, st, lambda st, s: c.Order(kind="pass"))
    assert m["trades_count"] == 0 and m["allocative_efficiency"] == 0 and m["missing_decisions"] == 0


def test_snapshot_restore_midrun():
    k, st = mk()
    for _ in range(14):  # past one round boundary
        tick(k, st, {s: truthful(st, s) for s in st.seat_ids})
    back = k.restore(json.loads(json.dumps(k.snapshot(st))))
    assert back == st and back.round_idx == 1
    a, b = run_all(k, st, truthful), run_all(k, back, truthful)
    assert a == b


def run_cli(tmp: Path, *args: str) -> dict:
    subprocess.run([LOOP, "run", str(HERE), "--quiet", *args], cwd=tmp, check=True,
                   capture_output=True, text=True, timeout=300)
    return json.loads(max((tmp / "runs").glob("*/trial-000/result.json")).read_text())["metrics"]


def test_live_loop_run_truthful(tmp_path):
    m = run_cli(tmp_path, "-s", "6@py=policies:truthful_shade", "--seed", "1")
    assert m["trades_count"] > 0 and 0 < m["allocative_efficiency"] <= 1


def test_live_loop_run_zi(tmp_path):
    m = run_cli(tmp_path, "-s", "6@py=policies:zi_constrained", "--seed", "1")
    assert 0 <= m["allocative_efficiency"] <= 1 and m["missing_decisions"] >= 0
