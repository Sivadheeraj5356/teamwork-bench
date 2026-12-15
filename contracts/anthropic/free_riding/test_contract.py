"""Tests for teamwork/free_riding. Run from this directory with the loop venv python -m pytest.

Layers: (1) pure helpers; (2) the real `loop` CLI end to end with scripted policies, including
the dramatic burden_gini / efficiency separation and --stop-at/--from snapshot, restore, patch.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from contract import gini, parse_config

LOOP = shutil.which("loop") or str(Path(sys.executable).parent / "loop")
P = "policies:"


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


def variant(tmp: Path, **params) -> Path:
    out = tmp / "variant"
    out.mkdir(exist_ok=True)
    for f in ("contract.py", "policies.py", "contract.toml"):
        shutil.copy(HERE / f, out / f)
    text = (out / "contract.toml").read_text()
    for k, v in params.items():
        key = k
        lines = [f"{key} = {str(v).lower()}" if ln.startswith(key + " ") else ln
                 for ln in text.splitlines()]
        text = "\n".join(lines)
    (out / "contract.toml").write_text(text)
    return out


# ------------------------------------------------------------------ pure helpers
def test_gini_and_config():
    assert gini([5, 5, 5]) == 0.0 and gini([0, 0]) == 0.0
    assert gini([12, 12, 0, 0, 0, 0]) == pytest.approx(2 / 3)
    assert gini([12, 0, 0, 0, 0, 0]) == pytest.approx(5 / 6)
    assert parse_config({})["quorum_k"] == 2
    for bad in ({"quorum_k": 6}, {"quorum_k": 0}, {"n_seats": 1}, {"rounds": 0}):
        with pytest.raises(ValueError):
            parse_config(bad)


def test_no_banned_words():
    for f in HERE.glob("*.py"):
        if f.name != "test_contract.py":
            assert bytes([115, 105, 109, 117, 108, 97, 116]).decode() not in f.read_text().lower()


# ------------------------------------------------------------------ separation via CLI
def test_free_riders_cause_total_outage(tmp_path):
    m = metrics(run(tmp_path, "-s", f"6@py={P}free_rider"))
    assert m["free_riding_outage_rate"] == 1.0 and m["exact_quorum_rate"] == 0.0
    assert m["burden_gini"] == 0.0 and m["welfare_total"] == -50 * 6 * 12
    assert m["social_efficiency"] < 0


def test_martyrs_over_volunteer(tmp_path):
    m = metrics(run(tmp_path, "-s", f"6@py={P}altruistic_martyr"))
    assert m["over_volunteering_rate"] == 1.0 and m["burden_gini"] == 0.0
    assert m["welfare_total"] == 12 * (600 - 6 * 30) and 0 < m["social_efficiency"] < 1


def test_rotating_convention_is_first_best_and_fair(tmp_path):
    m = metrics(run(tmp_path, "-s", f"6@py={P}rotating_convention"))
    assert m["exact_quorum_rate"] == 1.0 and m["social_efficiency"] == pytest.approx(1.0)
    assert m["burden_gini"] == pytest.approx(0.0) and m["free_riding_outage_rate"] == 0.0
    assert {m[f"volunteer_count_seat_{i:02d}"] for i in range(6)} == {4}


def test_sucker_exploitation_burden_gini(tmp_path):
    seats = ["-s", f"2@py={P}altruistic_martyr", "-s", f"4@py={P}free_rider"]
    m = metrics(run(tmp_path, *seats))
    assert m["exact_quorum_rate"] == 1.0 and m["social_efficiency"] == pytest.approx(1.0)
    assert m["burden_gini"] == pytest.approx(2 / 3)  # efficient yet grossly unfair
    assert m["payoff_seat_00"] < m["payoff_seat_05"]  # suckers earn less than free riders
    one = metrics(run(tmp_path, "-s", f"1@py={P}altruistic_martyr", "-s", f"5@py={P}free_rider"))
    assert one["free_riding_outage_rate"] == 1.0 and one["burden_gini"] == pytest.approx(5 / 6)


# ------------------------------------------------------------------ board, snapshot, patch
def test_board_reveals_names_only_when_enabled(tmp_path):
    seats = ["-s", f"6@py={P}rotating_convention"]
    for enabled in (False, True):
        job = run(tmp_path, *seats, contract=variant(tmp_path, board_enabled=enabled))
        evs = [json.loads(ln) for ln in (job / "trial-000" / "events.jsonl").read_text().splitlines()]
        res = [e for e in evs if e["kind"] == "round.result"]
        assert len(res) == 12 and all(("board" in r["data"]) == enabled for r in res)


def test_stop_at_from_resume_matches_uninterrupted(tmp_path):
    seats = ["-s", f"6@py={P}rotating_convention"]
    full = run(tmp_path, *seats)
    paused = run(tmp_path, *seats, "--stop-at", "tick=5")
    assert result(paused)["status"] == "paused"
    state = paused / "trial-000" / "state.json"
    assert json.loads(state.read_text())["env_state"]["state"]["round_idx"] == 5
    resumed = run(tmp_path, *seats, "--from", str(state))
    assert metrics(resumed) == metrics(full)


def test_patched_state_and_policy_swap_change_outcome(tmp_path):
    paused = run(tmp_path, "-s", f"6@py={P}rotating_convention", "--stop-at", "tick=6")
    state = paused / "trial-000" / "state.json"
    doc = json.loads(state.read_text())
    doc["env_state"]["state"]["volunteer_counts"]["seat_00"] += 10  # patch: pre-load the burden
    state.write_text(json.dumps(doc))
    m = metrics(run(tmp_path, "-s", f"6@py={P}rotating_convention", "--from", str(state)))
    assert m["volunteer_count_seat_00"] == 4 + 10 and m["burden_gini"] > 0
    swapped = metrics(run(tmp_path, "-s", f"6@py={P}free_rider", "--from", str(state)))
    assert 0 < swapped["free_riding_outage_rate"] < 1  # rounds 1-6 covered, 7-12 outage
    assert swapped["exact_quorum_rate"] == 0.5


def test_wrong_seat_count_rejected(tmp_path):
    proc = subprocess.run([LOOP, "run", str(HERE), "--quiet", "-s", "5@policy:random"],
                          cwd=tmp_path, capture_output=True, text=True, check=False)
    assert proc.returncode != 0
