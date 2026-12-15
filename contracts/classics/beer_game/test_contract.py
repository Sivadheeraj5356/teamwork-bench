"""Beer game contract tests: mechanics, privacy, hooks, snapshot/patch, live `loop run`."""
from __future__ import annotations

import json
import shutil
import subprocess
from argparse import Namespace
from pathlib import Path

import pytest

import contract as c

HERE = Path(__file__).resolve().parent
LOOP = shutil.which("loop") or str(HERE.parent / "loop/.venv/bin/loop")


def ctx(**kw):
    return Namespace(trial=Namespace(params=c.parse_config(kw), seats=(), seed=0))


def run(k, st, policy, events=None):
    """Drive to the end; policy(obs-dict) -> order for each seat."""
    out = None
    while out is None:
        acts = {r: c.Order(quantity=policy(st, r)) for r in c.ROLES}
        out = k.step(st, acts, None, lambda *a, **kw: events is None or events.append((a, kw)))
    return out.metrics


def test_config_validation():
    for bad in ({"visibility": "open"}, {"lead_time": 0}, {"rounds": 0}):
        with pytest.raises(ValueError):
            c.parse_config(bad)


def test_demand_step_and_initial_state():
    assert [c.demand_at(t) for t in (1, 4, 5, 24)] == [4, 4, 8, 8]
    st = c.BeerDistributionGame().setup(ctx())
    assert st.demands == [4] and st.inv["retailer"] == 12 and st.ship_in["factory"] == [4]
    assert st.backlog == dict.fromkeys(c.ROLES, 0)  # steady state: 4 in, 4 out


def test_lead_time_delays_shipment():
    k = c.BeerDistributionGame()
    st = k.setup(ctx())
    k.step(st, {r: c.Order(quantity=30) for r in c.ROLES}, None, lambda *a, **kw: None)  # tick 1 orders
    # orders of tick 1 reach the wholesaler at tick 3: its queue still holds the pre-filled flow
    assert st.ord_in["wholesaler"][-1] == 30 and st.tick == 2
    k.step(st, {r: c.Order(quantity=4) for r in c.ROLES}, None, lambda *a, **kw: None)
    assert st.incoming["wholesaler"] == 30  # arrives exactly lead_time (2) ticks later


def test_stockout_costs_and_backlog():
    k = c.BeerDistributionGame()
    m = run(k, k.setup(ctx(rounds=6)), lambda s, r: 0)
    assert m["peak_backlog"] > 0 and m["stockout_rate"] > 0
    assert m["total_chain_cost_cents"] == sum(m[f"cost_{r}"] for r in c.ROLES)
    assert m["mean_order_factory"] == 0 and m["bullwhip_ratio"] == 0


def test_pass_through_vs_overorder_bullwhip():
    k = c.BeerDistributionGame()
    calm = run(k, k.setup(ctx()), lambda s, r: s.incoming[r])
    wild = run(k, k.setup(ctx()), lambda s, r: min(50, 2 * s.incoming[r] + s.backlog[r] + max(0, 20 - s.inv[r])))
    assert calm["bullwhip_ratio"] < 2 and calm["missing_decisions"] == 0
    assert wild["bullwhip_ratio"] > 10 * calm["bullwhip_ratio"] and wild["bullwhip_ratio"] > 20
    assert wild["total_chain_cost_cents"] > calm["total_chain_cost_cents"]


def test_legal_bounds():
    k = c.BeerDistributionGame()
    st = k.setup(ctx())
    assert k.legal(st, "factory", c.Order(quantity=51)) and k.legal(st, "bogus", c.Order(quantity=1))
    assert k.legal(st, "factory", c.Order(quantity=50)) is None
    with pytest.raises(ValueError):
        c.Order(quantity=-1)


@pytest.mark.parametrize("vis", ["local", "shared_pos"])
def test_privacy(vis):
    k = c.BeerDistributionGame()
    ev: list = []
    st = k.setup(ctx(visibility=vis, rounds=3))
    k.opening(st, lambda *a, **kw: ev.append((a, kw)))
    run(k, st, lambda s, r: 4, ev)
    for (kind, data, *_), kw in ev:
        vis_ = kw.get("vis")
        if kind == "tick.obs":
            assert isinstance(vis_, tuple) and len(vis_) == 1 and kw["seat"] == vis_[0]
            assert ("customer_demand" in data) == (vis == "shared_pos")
            assert not {"inv", "orders", "demands"} & data.keys()
        elif vis_ != "kernel":
            assert "inventory" not in json.dumps(data) and "customer_demand" not in data


def test_missing_decision_defaults_to_pass_through():
    k = c.BeerDistributionGame()
    st = k.setup(ctx(rounds=2))
    k.step(st, {}, None, lambda *a, **kw: None)
    assert st.missing == 4 and st.orders["retailer"] == [4]


def test_snapshot_restore_patch():
    k = c.BeerDistributionGame()
    st = k.setup(ctx(rounds=5))
    for _ in range(2):
        k.step(st, {r: c.Order(quantity=7) for r in c.ROLES}, None, lambda *a, **kw: None)
    back = k.restore(json.loads(json.dumps(k.snapshot(st))))
    assert back == st and back.tick == 3
    shared = k.patch(back, visibility="shared_pos")
    assert shared.cfg["visibility"] == "shared_pos" and back.cfg["visibility"] == "local"
    with pytest.raises(ValueError):
        k.patch(back, lead_time=3)
    # resumed run matches the uninterrupted one
    a = run(k, back, lambda s, r: 7)
    b = run(k, st, lambda s, r: 7)
    assert a == b


def run_cli(tmp: Path, policy: str, *extra: str) -> dict:
    subprocess.run([LOOP, "run", str(HERE), "--quiet", "-s", f"4@py=policies:{policy}", "--seed", "1", *extra],
                   cwd=tmp, check=True, capture_output=True, text=True, timeout=240)
    return json.loads(max((tmp / "runs").glob("*/trial-000/result.json")).read_text())["metrics"]


def test_live_loop_run_bullwhip_separation(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    calm = run_cli(tmp_path / "a", "pass_through_baseline")
    wild = run_cli(tmp_path / "b", "naive_myopic_overorderer")
    assert calm["bullwhip_ratio"] < 2 and wild["bullwhip_ratio"] > 20
    assert wild["total_chain_cost_cents"] > calm["total_chain_cost_cents"]
