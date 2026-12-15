"""Tests for teamwork/moral_hazard_teams. Run from this directory with the loop venv python -m pytest."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from contract import parse_config, split

LOOP = shutil.which("loop") or str(Path(sys.executable).parent / "loop")
P = "policies:"
SHIRK, COOP, HIT = f"4@py={P}nash_shirker", f"4@py={P}first_best_cooperator", f"4@py={P}target_hitter"


def run(cwd: Path, *args: str, contract: Path = HERE) -> Path:
    before = set((cwd / "runs").glob("*")) if (cwd / "runs").exists() else set()
    proc = subprocess.run([LOOP, "run", str(contract), "--quiet", *args], cwd=cwd,
                          capture_output=True, text=True, timeout=180, check=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    (new,) = sorted(set((cwd / "runs").glob("*")) - before)
    return new


def result(job: Path) -> dict:
    return json.loads((job / "trial-000" / "result.json").read_text())


def metrics(job: Path) -> dict:
    return result(job)["metrics"]


def events(job: Path) -> list[dict]:
    return [json.loads(ln) for ln in (job / "trial-000" / "events.jsonl").read_text().splitlines()]


def variant(tmp: Path, **params: object) -> Path:
    out = tmp / "variant"
    out.mkdir(exist_ok=True)
    for f in ("contract.py", "policies.py", "contract.toml"):
        shutil.copy(HERE / f, out / f)
    lines = []
    for ln in (out / "contract.toml").read_text().splitlines():
        key = ln.split("=")[0].strip()
        if key in params and not ln.startswith("#"):
            v = params[key]
            ln = f'{key} = {json.dumps(v) if isinstance(v, str) else v}'
        lines.append(ln)
    (out / "contract.toml").write_text("\n".join(lines))
    return out


def test_split_zero_dust_and_config():
    for y in (0, 7, 100, 243):
        for r in range(5):
            assert sum(split(y, 4, r)) == y
    assert split(7, 4, 0) == [2, 2, 2, 1] and split(7, 4, 1) == [1, 2, 2, 2]
    assert parse_config({})["contract_type"] == "budget_balanced"
    for bad in ({"contract_type": "x"}, {"n_seats": 1}, {"rounds": 0}, {"noise_bound": -1}):
        with pytest.raises(ValueError):
            parse_config(bad)


def test_no_banned_words():
    banned = bytes([115, 105, 109, 117, 108, 97, 116]).decode()
    for f in HERE.glob("*.py"):
        if f.name != "test_contract.py":
            assert banned not in f.read_text().lower()


def test_holmstrom_free_riding_vs_first_best(tmp_path):
    shirk = metrics(run(tmp_path, "-s", SHIRK))
    coop = metrics(run(tmp_path, "-s", COOP))
    assert shirk["mean_effort"] == 1 and shirk["free_riding_gap"] == 4
    assert coop["mean_effort"] == 5 and coop["free_riding_gap"] == 0
    assert coop["effort_dispersion"] == 0 and coop["target_hit_rate"] == 0  # 200 +- 20 < 240
    assert shirk["social_efficiency"] < 0.4 and coop["social_efficiency"] > 0.9
    # balanced budget: payoffs + effort costs conserve output, no principal flow
    assert shirk["principal_net_cents"] == 0 and coop["principal_net_cents"] == 0


def test_budget_breaking_restores_effort(tmp_path):
    brk = variant(tmp_path, contract_type="budget_breaking")
    shirk = metrics(run(tmp_path, "-s", SHIRK, contract=brk))
    hit = metrics(run(tmp_path, "-s", HIT, contract=brk))
    assert shirk["target_hit_rate"] == 0 and shirk["mean_effort"] == 1
    assert hit["mean_effort"] == 6 and 0.2 < hit["target_hit_rate"] < 0.9  # noise can miss 240
    assert hit["social_efficiency"] > 0.85 > shirk["social_efficiency"] + 0.4
    assert shirk["principal_net_cents"] == 10 * 4 * 20  # penalties confiscated every round
    assert hit["principal_net_cents"] != 0


def test_efforts_hidden_and_output_noisy(tmp_path):
    job = run(tmp_path, "-s", f"2@py={P}nash_shirker", "-s", f"2@py={P}first_best_cooperator")
    evs = events(job)
    for e in evs:
        vis = e.get("vis")
        if e["kind"] == "round.audit":
            assert vis == "kernel" and e["data"]["efforts"]["seat_00"] == 1
        elif isinstance(vis, list):
            assert len(vis) == 1 and e.get("seat") == vis[0]  # own-seat only (receipt/action)
        elif e["kind"] in ("round.open", "round.result"):  # public mid-game events
            assert "effort" not in json.dumps(e["data"])
    pub = [e["data"] for e in evs if e["kind"] == "round.result"]
    assert len(pub) == 10 and all(set(p) == {"round", "output", "target_hit"} for p in pub)
    outs = {p["output"] for p in pub}
    assert all(100 <= o <= 140 for o in outs) and len(outs) > 1  # 10*12 +- 20, genuinely noisy
    receipts = [e for e in evs if e["kind"] == "receipt"]
    assert all("seat" in e and e["data"]["your_effort"] in (1, 5) for e in receipts)


def test_stop_at_from_resume_matches_uninterrupted(tmp_path):
    full = run(tmp_path, "-s", SHIRK)
    paused = run(tmp_path, "-s", SHIRK, "--stop-at", "tick=4")
    assert result(paused)["status"] == "paused"
    state = paused / "trial-000" / "state.json"
    assert json.loads(state.read_text())["env_state"]["state"]["round_idx"] == 4
    assert metrics(run(tmp_path, "-s", SHIRK, "--from", str(state))) == metrics(full)


def test_patch_and_policy_swap(tmp_path):
    paused = run(tmp_path, "-s", SHIRK, "--stop-at", "tick=5")
    state = paused / "trial-000" / "state.json"
    doc = json.loads(state.read_text())
    doc["env_state"]["state"]["effort_totals"]["seat_00"] += 10
    state.write_text(json.dumps(doc))
    m = metrics(run(tmp_path, "-s", SHIRK, "--from", str(state)))
    assert m["effort_total_seat_00"] == 10 + 10
    swapped = metrics(run(tmp_path, "-s", COOP, "--from", str(state)))
    assert swapped["mean_effort"] == 3  # 5 rounds at 1, 5 rounds at 5


def test_wrong_seat_count_rejected(tmp_path):
    proc = subprocess.run([LOOP, "run", str(HERE), "--quiet", "-s", "5@policy:random"],
                          cwd=tmp_path, capture_output=True, text=True, check=False)
    assert proc.returncode != 0
