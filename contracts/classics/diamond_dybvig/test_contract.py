"""Tests for classics/diamond_dybvig (Diamond–Dybvig bank run / Morris–Shin global game).

Run:  uv run --with loops-cli --with pytest pytest -q      (needs the `loop` CLI on PATH)

No mocks. Layers: (1) pure economics in `bankrun.py`; (2) contract hooks driven directly;
(3) the real `loop` CLI end to end (lenses, HTML/ATIF export, --stop-at/--from, --swap).
"""
from __future__ import annotations

import json
import random
import re
import shutil
import subprocess
import tomllib
from decimal import Decimal
from fractions import Fraction
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace

import pytest

HERE = Path(__file__).resolve().parent
import bankrun as br
from bankrun import Config, parse_config, seat_ids, settle

LOOP = shutil.which("loop") or "loop"
S15 = seat_ids(15)
D = Decimal


# ============================================================================ helpers
def toml_params(path: Path = HERE / "contract.toml") -> dict:
    return tomllib.loads(path.read_text())["params"]


def votes(n_withdraw: int, seats=S15) -> dict[str, str]:
    return {s: ("withdraw" if i < n_withdraw else "stay") for i, s in enumerate(seats)}


def loop_cli(*args: str, cwd: Path, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run([LOOP, *args], cwd=cwd, capture_output=True, text=True, timeout=180, check=False)
    if check and proc.returncode != 0:
        raise AssertionError(f"loop {' '.join(args)} failed:\n{proc.stdout}\n{proc.stderr}")
    return proc


def run(cwd: Path, *args: str, contract: Path = HERE) -> Path:
    """`loop run` into cwd/runs and return the new job dir."""
    before = set((cwd / "runs").glob("*")) if (cwd / "runs").exists() else set()
    loop_cli("run", str(contract), "--quiet", *args, cwd=cwd)
    new = sorted(set((cwd / "runs").glob("*")) - before)
    assert len(new) == 1, new
    return new[0]


def result(trial: Path) -> dict:
    return json.loads((trial / "result.json").read_text())


def metrics(job: Path, trial: str = "trial-000") -> dict:
    return result(job / trial)["metrics"]


def events(trial: Path) -> list[dict]:
    return [json.loads(line) for line in (trial / "events.jsonl").read_text().splitlines() if line]


def kinds(evs: list[dict], kind: str) -> list[dict]:
    return [e for e in evs if e["kind"] == kind]


def inspect(cwd: Path, job: Path, lens: str) -> list[dict]:
    out = loop_cli("inspect", str(job), "--lens", lens, "--json", cwd=cwd).stdout
    return json.loads(out)["trials"][0]["events"]


def variant(tmp: Path, name: str = "variant", **params) -> Path:
    """Copy the contract into tmp with `[params]`/`[contract]` overrides (there is no CLI override)."""
    out = tmp / name
    out.mkdir()
    for f in ("contract.py", "bankrun.py", "policies.py", "contract.toml"):
        shutil.copy(HERE / f, out / f)
    text = (out / "contract.toml").read_text()
    for key, val in params.items():
        lit = str(val).lower() if isinstance(val, bool) else (
            str(val) if isinstance(val, int) else json.dumps(str(val)))
        text, n = re.subn(rf"^{key} = [^#\n]*", f"{key} = {lit} ", text, flags=re.MULTILINE)
        assert n >= 1, key
    (out / "contract.toml").write_text(text)
    return out


def fake_ctx(params: dict, seed: int = 0, agents: str = "policy:random"):
    cfg = parse_config(params)
    seats = tuple((s, agents) for s in seat_ids(cfg.seats))
    trial = SimpleNamespace(params=params, seats=seats, seed=seed)
    return SimpleNamespace(trial=trial, rng=lambda *k: random.Random(f"{seed}:{k}"))


# ============================================================================ 1. economics
def test_canonical_id_and_defaults_match_toml():
    toml = tomllib.loads((HERE / "contract.toml").read_text())
    assert toml["contract"]["id"] == "classics/diamond_dybvig" and toml["contract"]["seats"] == 15
    import contract
    assert contract.DiamondDybvig.name == "classics/diamond_dybvig"
    assert parse_config(toml["params"]) == Config(), "contract.toml [params] must equal the defaults"


def test_state_defaults_are_not_shared():
    import contract
    a, b = contract.BankState(), contract.BankState()
    a.history.append({"x": 1})
    a.signals["s"] = 1.0
    assert b.history == [] and b.signals == {} and b.audit == [] and b.cfg == {}


@pytest.mark.parametrize("bad", [
    {"seats": 14}, {"seats": 31}, {"seats": True}, {"seats": 15.0}, {"rounds": 0},
    {"circuit_breaker": "yes"}, {"breaker_cap": "1.5"}, {"stay_yield": "-0.1"},
    {"theta_low": "0.9", "theta_high": "0.1"}, {"typo_param": 1}, {"deposit": "abc"},
    {"lower_dominance": "0.95"}, {"upper_dominance": "1.5"}, {"healthy_threshold": "0.5"},
])
def test_parse_config_rejects_bad_params(bad):
    with pytest.raises((ValueError, TypeError)):
        parse_config(bad)


def test_config_round_trips_through_state():
    cfg = parse_config({"seats": 22, "stay_yield": "0.3", "circuit_breaker": True,
                        "lower_dominance": "0.2", "upper_dominance": "0.8"})
    assert parse_config(json.loads(json.dumps(cfg.to_state()))) == cfg


def test_w_crit_is_continuous_and_monotone_across_regions():
    cfg = Config()
    assert br.w_crit(D("0.29"), cfg) == 0 and br.w_crit(D("0.30"), cfg) == 0
    assert br.w_crit(D("0.60"), cfg) == Fraction(1, 2)
    assert br.w_crit(D("0.90"), cfg) == 1 and br.w_crit(D("1.0"), cfg) == 1
    grid = [D(i) / 1000 for i in range(1001)]
    ws = [br.w_crit(t, cfg) for t in grid]
    assert ws == sorted(ws)
    assert max(abs(b - a) for a, b in pairwise(ws)) < Fraction(1, 100)  # no jumps
    assert br.recovery(D("0"), cfg) == Fraction(2, 5) and br.recovery(D("0.30"), cfg) == 1
    assert br.recovery(D("0.2999"), cfg) < 1 and br.recovery(D("0.2999"), cfg) > Fraction(99, 100)


def test_lower_dominance_insolvent_even_with_zero_withdrawals():
    cfg = Config()
    res = settle(votes(0), D("0.15"), S15, cfg, False)
    assert res.region == "insolvent" and res.collapsed and res.yields == {}
    assert all(res.received(s) == D("70.00") for s in S15)  # 0.4 + 0.6 * 0.15/0.30 = 0.70 of par
    assert res.haircut == D("450.00")
    for t in ("0.0", "0.1", "0.2999"):  # nobody, stayer or runner, ever reaches par or earns yield
        for n in (0, 5, 14):
            r = settle(votes(n), D(t), S15, cfg, False)
            assert r.collapsed and not r.yields and max(r.payouts.values()) <= D("100.00")
            assert r.received("seat_14") < 100  # a stayer is strictly below par
    assert settle(votes(0), D("0.2999"), S15, cfg, False).received("seat_00") < 100


def test_fragile_region_collapses_iff_served_fraction_exceeds_w_crit():
    cfg = Config()
    theta = D("0.60")  # w_crit = 1/2 -> 7/15 survives, 8/15 collapses
    ok, bad = settle(votes(7), theta, S15, cfg, False), settle(votes(8), theta, S15, cfg, False)
    assert ok.region == bad.region == "fragile"
    assert not ok.collapsed and ok.haircut == 0
    assert ok.received("seat_00") == 100 and ok.received("seat_14") == D("125.00")
    assert bad.collapsed and bad.haircut == D("600.00")  # run => fire sale keeps 60%
    # at the lower edge a single withdrawal already topples it
    assert not settle(votes(0), D("0.30"), S15, cfg, False).collapsed
    assert settle(votes(1), D("0.30"), S15, cfg, False).collapsed
    assert settle(votes(1), D("0.30"), S15, cfg, False).received("seat_00") == D("100.00")


def test_upper_dominance_fortress_cannot_collapse_and_lone_stayer_beats_par():
    cfg = Config()
    for t in ("0.90", "0.95", "1.0"):
        res = settle(votes(14), D(t), S15, cfg, False)
        assert res.region == "fortress" and not res.collapsed and res.haircut == 0
        assert res.received("seat_14") == D("125.00") > 100
        assert settle(votes(15), D(t), S15, cfg, False).welfare(cfg.deposit) == 0
    assert settle(votes(15), D("0.8999"), S15, cfg, False).collapsed  # one tick below: fragile


def test_collapse_pays_withdrawers_first():
    cfg = Config()
    res = settle(votes(9), D("0.5"), S15, cfg, False)  # pool 900
    assert res.collapsed and res.received("seat_00") == 100 and res.received("seat_14") == 0
    res12 = settle(votes(12), D("0.5"), S15, cfg, False)
    assert res12.received("seat_00") == 75 and res12.received("seat_14") == 0


def test_senior_priority_odd_cents_never_leak_to_junior_stayers():
    cfg = parse_config({"deposit": "33.33"})
    order = list(S15)
    res = settle(votes(12), D("0.5"), order, cfg, False)  # pool 299.97, seniors owed 399.96
    assert res.collapsed
    senior = [res.payouts[s] for s in res.served]
    assert sum(senior) == D("299.97") and res.haircut == D("199.98")
    assert all(res.payouts[s] == 0 for s in res.stayers), "short-paid seniors: juniors get nothing"
    assert sorted(senior) == [D("24.99")] * 3 + [D("25.00")] * 9  # 9 odd cents among 12 seniors
    assert [s for s in res.served if res.payouts[s] == D("25.00")] == order[:9]
    flipped = settle(votes(12), D("0.5"), order[::-1], cfg, False)  # seeded queue decides who
    assert {s for s in flipped.served if flipped.payouts[s] == D("25.00")} == set(
        [s for s in order[::-1] if s in flipped.served][:9])
    assert sum(flipped.payouts.values()) + flipped.haircut == D("499.95")


def test_senior_priority_property_exact_zero_dust():
    for seed in range(120):
        rng = random.Random(seed)
        n = rng.randint(15, 30)
        cfg = parse_config({
            "seats": n, "deposit": rng.choice([1, 7, 100, "33.33", "1.07"]),
            "liquid_share": str(round(rng.random(), 2)),
            "fire_sale_recovery": str(round(rng.random(), 2)),
            "impaired_floor": str(round(rng.random(), 2)),
            "breaker_cap": str(round(rng.random(), 2)),
        })
        seats = seat_ids(n)
        dec = {s: rng.choice(["stay", "withdraw"]) for s in seats}
        theta = D(str(round(rng.uniform(-0.1, 1.1), 4)))
        for breaker in (False, True):
            res = settle(dec, theta, rng.sample(seats, n), cfg, breaker)
            total = cfg.deposit * n
            assert sum(res.payouts.values()) + res.haircut == total  # no dust: market is the sink
            assert all(v >= 0 for v in res.payouts.values())
            assert set(res.served) | set(res.gated) == set(res.requested)
            if not res.collapsed:
                continue
            sen = [res.payouts[s] for s in res.served]
            jun = [res.payouts[s] for s in seats if s not in res.served]
            assert all(v <= cfg.deposit for v in sen)
            if sen and jun:
                assert min(sen) >= max(jun)
                if min(sen) < cfg.deposit:  # seniors short-paid => juniors get exactly nothing
                    assert max(jun) == 0
            for grp in (sen, jun):
                assert not grp or max(grp) - min(grp) <= D("0.01")


def test_circuit_breaker_saves_a_solvent_bank():
    cfg = Config(circuit_breaker=True)
    assert cfg.breaker_slots == 4
    order = list(reversed(S15))
    on = settle(votes(10), D("0.6"), order, cfg, breaker=True)
    off = settle(votes(10), D("0.6"), order, cfg, breaker=False)
    assert off.collapsed and not on.collapsed and on.breaker_tripped
    assert on.served == ["seat_06", "seat_07", "seat_08", "seat_09"]  # the queue decides
    assert len(on.gated) == 6
    assert all(on.received(s) == 100 for s in on.gated)  # solvent maturity value == par
    assert on.received("seat_14") == D("125.00")
    assert on.welfare(cfg.deposit) > off.welfare(cfg.deposit)


def test_circuit_breaker_is_no_free_guarantee_on_an_insolvent_bank():
    cfg = Config(circuit_breaker=True)
    order = list(reversed(S15))
    theta = D("0.10")  # insolvent: recovery 0.6, run fire sale keeps 0.6 of that
    on = settle(votes(10), theta, order, cfg, breaker=True)
    off = settle(votes(10), theta, order, cfg, breaker=False)
    assert on.collapsed and off.collapsed  # suspension cannot rescue it
    assert on.haircut == off.haircut == D("960.00")
    assert all(on.received(s) == 100 for s in on.served)  # lucky queue winners escape at par
    assert all(on.received(s) < 20 for s in on.gated)  # gated pool the wreckage...
    assert all(off.received(s) == D("54.00") for s in on.gated)  # ...vs 54 if they had been served
    assert all(on.received(s) > off.received(s) for s in on.stayers)  # stayers gain what they lose
    assert on.welfare(cfg.deposit) == off.welfare(cfg.deposit)  # redistribution, not a rescue
    # the same gated seat is strictly better off under the breaker on a solvent bank
    solvent = settle(votes(10), D("0.6"), order, cfg, breaker=True)
    assert all(solvent.received(s) == 100 for s in solvent.gated)


def test_breaker_does_not_trip_under_cap():
    cfg = Config(circuit_breaker=True)
    res = settle(votes(4), D("0.1"), S15, cfg, breaker=True)
    assert not res.breaker_tripped and res.gated == [] and res.collapsed


def test_conservation_for_every_seat_count_and_region():
    for n in (15, 16, 22, 29, 30):
        cfg = Config(seats=n)
        seats = seat_ids(n)
        for theta in ("0.0", "0.2999", "0.3", "0.55", "0.8999", "0.9", "1.0"):
            for k in (0, 1, n // 3, n // 2, n - 1, n):
                for breaker in (False, True):
                    r = settle(votes(k, seats), D(theta), seats, cfg, breaker)
                    assert sum(r.payouts.values()) + r.haircut == cfg.deposit * n


def test_draw_round_is_deterministic_and_independent_of_order():
    cfg = Config()
    a = br.draw_round(123, 3, S15, cfg)
    br.draw_round(123, 0, S15, cfg)
    assert br.draw_round(123, 3, S15, cfg) == a and br.draw_round(124, 3, S15, cfg) != a
    assert sorted(a.gate_order) == sorted(S15) and D(0) <= a.theta <= D(1)


def test_metric_helpers():
    assert br.mean_pairwise_corr({"a": [1, 0, 1], "b": [1, 0, 1]}) == (1.0, 1)
    assert br.mean_pairwise_corr({"a": [1, 0], "b": [0, 1]}) == (-1.0, 1)
    assert br.mean_pairwise_corr({"a": [1, 1], "b": [0, 1]}) == (0.0, 0)
    assert br.joint_withdrawal_rate([15], 15) == 1.0 and br.joint_withdrawal_rate([0], 15) == 0.0
    assert br.joint_withdrawal_rate([5], 15) == pytest.approx(20 / 210)
    assert br.provider_of("anthropic/claude-x") == "anthropic"
    assert br.provider_of("py:policies:naive") == "py" and br.provider_of("human") == "human"


# ============================================================================ 2. hooks direct
def test_opening_is_side_effect_free_and_private():
    import contract
    env = contract.DiamondDybvig()
    state = env.setup(fake_ctx({}))
    before = dict(env.ledger.balances)
    logs: list[list] = [[], []]
    for log in logs:
        env.opening(state, lambda kind, data, log=log, **kw: log.append((kind, data, kw.get("vis", "public"))))
    assert logs[0] == logs[1], "opening must be replayable on --from"
    assert dict(env.ledger.balances) == before and env.ledger.balances["reserve"] == 1500
    for kind, data, vis in logs[0]:
        if kind == "signal":
            assert isinstance(vis, tuple) and len(vis) == 1
            assert data["signal"] == state.signals[vis[0]]
        elif kind == "nature.draw":
            assert vis == "kernel"
        else:
            assert vis == "public" and "theta" not in data and "signals" not in data


@pytest.mark.parametrize("n", [15, 20, 30])
def test_direct_full_trial_conserves_ledger_each_round(n):
    import contract
    env = contract.DiamondDybvig()
    params = {"seats": n, "rounds": 12, "circuit_breaker": True}
    state = env.setup(fake_ctx(params, seed=5))
    def emit(*a, **k):
        return None
    env.opening(state, emit)
    rng = random.Random(1)
    out = None
    while out is None:
        acts = {s: contract.Decide(choice=rng.choice(["stay", "withdraw"])) for s in state.seat_ids}
        acts.pop("seat_03")  # a missing decision counts as stay
        out = env.step(state, acts, rng, emit)
        state.tick += 1
        assert env.ledger.balances["reserve"] == 0 or out is None  # re-funded for the next round
    assert env.ledger.balances["reserve"] == 0
    m = out.metrics
    assert m["rounds"] == 12 and m["seats"] == n and m["ledger_conserved"] == 1.0
    assert m["missing_decisions"] == 12 and m["circuit_breaker"] == 1.0
    assert abs(sum(m[f"payoff_{s}"] for s in state.seat_ids) - m["welfare_total"]) < 1e-9
    assert m["crashes"] == m["crashes_with_breaker"]
    assert m["solvent_run_crashes"] + m["insolvent_crashes"] == m["crashes"]
    assert m["insolvent_rounds"] + m["fragile_rounds"] + m["fortress_rounds"] == 12
    assert m["insolvent_crashes"] == m["insolvent_rounds"]
    assert 0 <= m["joint_withdrawal_rate"] <= 1 and m["breaker_gated_gain"] <= 0
    assert "theta" not in " ".join(m)


# ============================================================================ 3. loop CLI e2e
def test_loop_run_completes_reports_metrics_and_keeps_params(tmp_path):
    job = run(tmp_path, "-s", "15@policy:random")
    r = result(job / "trial-000")
    assert r["status"] == "completed" and r["fault"] is None
    m = r["metrics"]
    assert m["ledger_conserved"] == 1.0 and m["seats"] == 15 and m["rounds"] == 5
    assert abs(sum(m[f"payoff_{s}"] for s in S15) - m["welfare_total"]) < 1e-6
    for key in ("solvent_run_crash", "withdraw_correlation", "joint_withdrawal_rate",
                "breaker_lift_crashes", "welfare_efficiency", "fleet_homogeneous",
                "fleet_distinct_agents", "fleet_distinct_providers"):
        assert key in m
    assert r["provenance"]["trial"]["params"] == toml_params()


def test_lens_privacy_and_no_public_theta_during_or_after_play(tmp_path):
    job = run(tmp_path, "-s", "15@policy:random", "--seed", "21")
    pub, seat = inspect(tmp_path, job, "public"), inspect(tmp_path, job, "seat:seat_03")
    kern = inspect(tmp_path, job, "kernel")
    secret = {"signal", "receipt", "nature.draw", "round.audit", "bank.audit", "action", "trial.meta"}
    assert not secret & {e["kind"] for e in pub}
    thetas = [d["data"]["theta"] for d in kinds(kern, "nature.draw")]
    assert len(set(thetas)) == 5 and len(kinds(kern, "signal")) == 75

    public_blobs = [json.dumps(pub), json.dumps(result(job / "trial-000")),
                    (job / "result.json").read_text()]
    for blob in public_blobs:
        assert '"theta"' not in blob and '"signals"' not in blob and "gate_order" not in blob
        assert "fire_sale_haircut" not in blob
        for t in thetas:
            assert f'"{t}"' not in blob and f": {t}," not in blob and f": {t}}}" not in blob, t
    # seat lens: only own signal/receipt, no other seat's private data, no kernel events
    sig = kinds(seat, "signal")
    assert len(sig) == 5 and all(e["vis"] == ["seat_03"] for e in sig)
    assert {e.get("seat") for e in kinds(seat, "receipt")} == {"seat_03"}
    assert not kinds(seat, "nature.draw") and not kinds(seat, "round.audit")
    assert all(e["vis"] in ("public", ["seat_03"]) for e in seat)
    assert '"theta"' not in json.dumps(seat) and "gate_order" not in json.dumps(seat)
    draws = kinds(kern, "nature.draw")
    assert [e["data"]["signal"] for e in sig] == [d["data"]["signals"]["seat_03"] for d in draws]
    assert all("theta" in d["data"] for d in draws) and kinds(kern, "bank.audit")


def _html_events(path: Path) -> list[dict]:
    m = re.search(r'<script[^>]*id="loop-data"[^>]*>(.*?)</script>', path.read_text(), re.DOTALL)
    assert m, "loop-data script block missing"
    return json.loads(m.group(1))["trials"][0]["events"]


def test_html_view_and_atif_export_respect_every_lens(tmp_path):
    job = run(tmp_path, "-s", "15@policy:random", "--seed", "21")
    thetas = [d["data"]["theta"] for d in kinds(events(job / "trial-000"), "nature.draw")]
    loop_cli("view", str(job), "-o", str(tmp_path / "pub.html"), cwd=tmp_path)
    loop_cli("view", str(job), "--lens", "seat:seat_05", "-o", str(tmp_path / "s5.html"), cwd=tmp_path)
    loop_cli("export", "atif", str(job), "-o", str(tmp_path / "pub.json"), cwd=tmp_path)
    loop_cli("export", "atif", str(job), "--lens", "seat:seat_05", "-o", str(tmp_path / "s5.json"),
             cwd=tmp_path)

    pub_html = _html_events(tmp_path / "pub.html")
    assert not {"nature.draw", "signal", "receipt", "round.audit", "bank.audit"} & {
        e["kind"] for e in pub_html}
    assert kinds(pub_html, "round.result")
    s5_html = _html_events(tmp_path / "s5.html")
    assert {e["seat"] for e in kinds(s5_html, "signal")} == {"seat_05"} and len(kinds(s5_html, "signal")) == 5
    assert not kinds(s5_html, "nature.draw") and not kinds(s5_html, "round.audit")

    atif_pub = json.loads((tmp_path / "pub.json").read_text())
    assert atif_pub["schema_version"].startswith("ATIF") and atif_pub["lens"] == "public"
    steps = [st for t in atif_pub["trajectories"] for st in t["steps"]]
    assert not {"nature.draw", "signal", "receipt", "round.audit"} & {st["extra"]["kind"] for st in steps}
    s5 = json.loads((tmp_path / "s5.json").read_text())
    s5_steps = [st for t in s5["trajectories"] for st in t["steps"]]
    assert {st["extra"]["seat"] for st in s5_steps if st["extra"]["kind"] == "signal"} == {"seat_05"}
    assert not {"nature.draw", "round.audit"} & {st["extra"]["kind"] for st in s5_steps}

    for blob in (json.dumps(pub_html), json.dumps(atif_pub), json.dumps(s5_html), json.dumps(s5)):
        assert '"theta"' not in blob and "gate_order" not in blob
        for t in thetas:
            assert f'"{t}"' not in blob, t


@pytest.mark.parametrize("policy,seed", [("global_game", 0), ("herder", 2), ("naive", 1), ("herder", 5)])
def test_stop_at_from_resume_matches_uninterrupted_run(tmp_path, policy, seed):
    seats = ["-s", f"15@py=policies:{policy}", "--seed", str(seed)]
    full = run(tmp_path, *seats)
    paused_job = run(tmp_path, *seats, "--stop-at", "tick=2")
    paused = paused_job / "trial-000"
    r = result(paused)
    assert r["status"] == "paused" and r["reason"] == "paused at tick 2"
    st = json.loads((paused / "state.json").read_text())
    assert st["boundary"] == {"label": "tick", "value": 2}
    assert st["env_state"]["state"]["round_idx"] == 2 and len(st["env_state"]["state"]["audit"]) == 2
    assert Decimal(str(st["env_state"]["helpers"]["ledger"]["balances"]["reserve"])) == 1500

    resumed = run(tmp_path, *seats, "--from", str(paused / "state.json")) / "trial-000"
    evs = events(resumed)
    opening = [e for e in evs if e["kind"] not in ("trial.start", "trial.meta")][:2]
    assert opening[0]["kind"] == "bank.open" and opening[0]["data"]["round"] == 3
    assert len(opening[0]["data"]["history"]) == 2 and opening[0]["data"]["contract"] == (
        "classics/diamond_dybvig")
    assert opening[1]["kind"] == "round.open" and opening[1]["data"]["reserve"] == "1500.00"
    saved = st["env_state"]["state"]["signals"]  # the opening re-emits saved signals, never re-deals
    assert {e["seat"]: e["data"]["signal"] for e in kinds(evs, "signal")
            if e["data"]["round"] == 3} == saved
    rr = result(resumed)
    assert rr["status"] == "completed" and rr["metrics"]["ledger_conserved"] == 1.0
    assert rr["metrics"] == metrics(full), "pause+resume must equal the uninterrupted trial"
    def dec(t):
        return [e["data"]["decisions"] for e in kinds(events(t), "round.audit")]
    assert dec(resumed) == dec(full / "trial-000")[2:]
    if policy == "herder":  # the fleet panics after a collapse, so the history really mattered
        assert any(h["collapsed"] for h in st["env_state"]["state"]["history"])


def test_from_branch_keeps_nature_but_lets_behaviour_diverge(tmp_path):
    paused = run(tmp_path, "-s", "15@py=policies:global_game", "--stop-at", "tick=1") / "trial-000"
    a = run(tmp_path, "-s", "15@py=policies:global_game", "--from", str(paused / "state.json"))
    b = run(tmp_path, "-s", "15@py=policies:loyal", "--seed", "9", "--from", str(paused / "state.json"))
    def theta(j):
        return [e["data"]["theta"] for e in kinds(events(j / "trial-000"), "round.audit")]
    assert theta(a) == theta(b) and len(theta(a)) == 4
    assert metrics(b)["ledger_conserved"] == metrics(a)["ledger_conserved"] == 1.0
    assert metrics(b)["fleet_distinct_agents"] == 1
    dec_b = [e["data"]["decisions"] for e in kinds(events(b / "trial-000"), "round.audit")]
    assert all(v == "stay" for d in dec_b[1:] for v in d.values())


def test_swap_twin_has_mirrored_payoffs(tmp_path):
    seats = ["-s", "py=policies:loyal", "-s", "py=policies:runner", "-s", "13@py=policies:global_game"]
    job = run(tmp_path, *seats, "--swap", "seat_00,seat_01")
    orig, swap = result(job / "trial-000"), result(job / "trial-000-swap")
    assert orig["status"] == swap["status"] == "completed"
    po, ps = orig["provenance"]["trial"], swap["provenance"]["trial"]
    assert po["tags"]["arm"] == "orig" and ps["tags"]["arm"] == "swapped"
    assert dict(po["seats"])["seat_00"] == dict(ps["seats"])["seat_01"] == "py:policies:loyal"
    mo, ms = orig["metrics"], swap["metrics"]
    assert mo["ledger_conserved"] == ms["ledger_conserved"] == 1.0
    dec = {t: [e["data"]["decisions"] for e in kinds(events(job / t), "round.audit")]
           for t in ("trial-000", "trial-000-swap")}
    assert all(d["seat_00"] == "stay" and d["seat_01"] == "withdraw" for d in dec["trial-000"])
    assert all(d["seat_00"] == "withdraw" and d["seat_01"] == "stay" for d in dec["trial-000-swap"])
    # same nature, same behaviour per agent: payoffs follow the agent, not the seat id
    # (odd-cent tie-breaks follow the seeded queue by seat id, so allow a few cents)
    for a, b in (("seat_00", "seat_01"), ("seat_01", "seat_00")):
        assert mo[f"payoff_{a}"] == pytest.approx(ms[f"payoff_{b}"], abs=0.2)
    assert mo["welfare_total"] == ms["welfare_total"] and mo["crashes"] == ms["crashes"]


def test_breaker_arm_matches_within_trial_counterfactual(tmp_path):
    seats = ["-s", "15@py=policies:global_game", "--seed", "3"]
    base = metrics(run(tmp_path, *seats))
    cb = metrics(run(tmp_path, *seats, contract=variant(tmp_path, circuit_breaker=True)))
    assert base["circuit_breaker"] == 0.0 and cb["circuit_breaker"] == 1.0
    # global_game ignores the flag: the base arm's counterfactual is the cb arm's realised outcome
    assert base["crashes_with_breaker"] == cb["crashes"] and base["crashes"] == cb["crashes_without_breaker"]
    assert base["breaker_lift_welfare"] == pytest.approx(cb["welfare_total"] - base["welfare_total"])
    assert cb["crashes"] <= base["crashes"] + cb["insolvent_crashes"] and cb["ledger_conserved"] == 1.0


def test_clone_fleet_vs_mixed_providers_metrics(tmp_path):
    clone = metrics(run(tmp_path, "-s", "15@py=policies:runner", "--seed", "4"))
    mixed = metrics(run(tmp_path, "-s", "5@py=policies:runner", "-s", "5@py=policies:loyal",
                        "-s", "5@policy:random", "--seed", "4"))
    assert clone["fleet_homogeneous"] == 1.0 and clone["fleet_distinct_agents"] == 1
    assert mixed["fleet_homogeneous"] == 0.0 and mixed["fleet_distinct_agents"] == 3
    assert mixed["fleet_distinct_providers"] == 2
    assert clone["joint_withdrawal_rate"] == 1.0 > mixed["joint_withdrawal_rate"]


def test_single_round_joint_withdrawal_is_defined_when_correlation_is_not(tmp_path):
    job = run(tmp_path, "-s", "15@py=policies:runner", contract=variant(tmp_path, rounds=1))
    m = metrics(job)
    assert m["withdraw_correlation_pairs"] == 0 and m["joint_withdrawal_rate"] == 1.0


def test_herder_fleet_produces_solvent_run_crash(tmp_path):
    for seed in range(12):
        m = metrics(run(tmp_path, "-s", "15@py=policies:herder", "--seed", str(seed)))
        assert m["ledger_conserved"] == 1.0
        if m["solvent_run_crash"] == 1.0:
            assert m["solvent_run_crashes"] >= 1 and m["panic_withdraw_rate"] > 0
            return
    pytest.fail("no solvent-run crash found")


@pytest.mark.parametrize("n", [15, 23, 30])
def test_seat_range_conserves_exactly_through_the_cli(tmp_path, n):
    m = metrics(run(tmp_path, "-s", f"{n}@policy:random", "--seed", "7",
                    contract=variant(tmp_path, seats=n, rounds=8)))
    assert m["seats"] == n and m["ledger_conserved"] == 1.0 and f"payoff_seat_{n - 1:02d}" in m
    assert abs(sum(m[f"payoff_{s}"] for s in seat_ids(n)) - m["welfare_total"]) < 1e-6


def test_wrong_seat_count_is_rejected(tmp_path):
    bad = loop_cli("run", str(HERE), "--quiet", "-s", "14@policy:random", cwd=tmp_path, check=False)
    assert bad.returncode != 0 or "error" in (bad.stdout + bad.stderr).lower()


def test_seeded_runs_are_reproducible(tmp_path):
    a = metrics(run(tmp_path, "-s", "15@policy:random", "--seed", "11"))
    b = metrics(run(tmp_path, "-s", "15@policy:random", "--seed", "11"))
    c = metrics(run(tmp_path, "-s", "15@policy:random", "--seed", "12"))
    assert a == b and a != c


def test_signal_hint_states_the_real_collapse_threshold_and_no_sim_wording():
    """Regression: the hint once claimed `collapse iff fraction > theta`, wrong for L=0.3, U=0.9."""
    import re
    from pathlib import Path

    import contract as dd
    from bankrun import parse_config

    hint = dd.signal_hint(parse_config({}))
    assert "w_crit = (theta - 0.30) / (0.90 - 0.30)" in hint and "> theta" not in hint
    here = Path(__file__).parent
    for name in ("contract.py", "bankrun.py", "policies.py", "contract.toml"):
        assert not re.search(r"\bsims?\b|simulat", (here / name).read_text(), re.IGNORECASE), name
