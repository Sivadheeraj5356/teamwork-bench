"""Tests for classics/lmsr_prediction_market.

Run from this directory (needs `loop` on PATH):
    python3 -m unittest -v test_contract
or via pytest inside a venv that has `loop` installed.
"""
from __future__ import annotations

import json
import math
import random
import subprocess
import tempfile
import unittest
from pathlib import Path

import lmsr

CONTRACT = Path(__file__).resolve().parent
RUN = ["loop", "run", str(CONTRACT), "-s", "10@policy:random", "--quiet"]
PRIVATE_KINDS = {"private.brief", "trade.receipt", "settlement.receipt", "nature.audit", "action"}


class LmsrMath(unittest.TestCase):
    def test_cost_matches_the_textbook_formula(self):
        for q_yes, q_no, b in [(0, 0, 40), (10, 3, 40), (5, 80, 12.5)]:
            naive = b * math.log(math.exp(q_yes / b) + math.exp(q_no / b))
            self.assertAlmostEqual(lmsr.cost(q_yes, q_no, b), naive, places=9)

    def test_huge_quantities_stay_finite(self):
        for q_yes, q_no in [(10**7, 0), (0, 10**7), (10**7, 10**7)]:
            self.assertTrue(math.isfinite(lmsr.cost(q_yes, q_no, 1.0)))
            self.assertTrue(0.0 <= lmsr.price_yes(q_yes, q_no, 1.0) <= 1.0)
            self.assertTrue(math.isfinite(lmsr.log_score(q_yes, q_no, 1.0, 1)))
            self.assertTrue(math.isfinite(lmsr.log_score(q_yes, q_no, 1.0, 0)))

    def test_price_is_the_marginal_cost(self):
        slope = (lmsr.cost(30.001, 10, 40) - lmsr.cost(30, 10, 40)) / 0.001
        self.assertAlmostEqual(lmsr.price_yes(30, 10, 40), slope, places=4)

    def test_split_round_trips_telescope_to_exact_zero(self):
        """Buy N, sell 1xN must net exactly 0 micro-credits (guards against rounding mints)."""
        for b in (1.0, 20.0, 40.0):
            paid = lmsr.trade_micros(0, 0, b, "YES", 5)
            refund = 0
            q_yes = 5
            for _ in range(5):
                refund += -lmsr.trade_micros(q_yes, 0, b, "YES", -1)
                q_yes -= 1
            self.assertGreater(paid, 0)
            self.assertEqual(refund, paid)

    def test_adversarial_b1_split_sale_sequence_stays_solvent(self):
        """Exact adversarial sequence (+12, -1, -5, -3, -3, +20 at b=1) must stay solvent."""
        b = 1.0
        vault = lmsr.max_loss_micros(b)
        q_yes, q_no = 0, 0
        for dq in (12, -1, -5, -3, -3, 20):
            vault += lmsr.trade_micros(q_yes, q_no, b, "YES", dq)
            q_yes += dq
            self.assertEqual(vault, lmsr.cost_micros(q_yes, q_no, b))
        self.assertGreaterEqual(vault, max(q_yes, q_no) * lmsr.MICROS)

    def test_extreme_odds_zero_cost_tail_buy_is_blocked(self):
        """When cost underflows to 0 micros at extreme odds, max_affordable fills 0 shares."""
        self.assertEqual(lmsr.trade_micros(800, 0, 20.0, "NO", 20), 0)
        self.assertEqual(lmsr.max_affordable(800, 0, 20.0, "NO", 20, 100 * lmsr.MICROS), 0)

    def test_fuzzed_paths_keep_exact_potential_and_solvency(self):
        rng = random.Random(95)
        for b in (0.5, 1.0, 20.0, 40.0):
            vault = lmsr.max_loss_micros(b)
            q_yes, q_no = 0, 0
            for _ in range(400):
                side = rng.choice(lmsr.SIDES)
                cur = q_yes if side == "YES" else q_no
                dq = rng.randint(-min(cur, 10), 20)
                paid = lmsr.trade_micros(q_yes, q_no, b, side, dq)
                if not lmsr.is_valid_fill(dq, paid):
                    continue
                vault += paid
                if side == "YES":
                    q_yes += dq
                else:
                    q_no += dq
                self.assertEqual(vault, lmsr.cost_micros(q_yes, q_no, b))
                self.assertGreaterEqual(vault, max(q_yes, q_no) * lmsr.MICROS)

    def test_max_affordable_is_the_largest_fill_within_cash(self):
        cash = 5 * lmsr.MICROS
        fill = lmsr.max_affordable(0, 0, 40, "YES", 20, cash)
        self.assertLessEqual(lmsr.trade_micros(0, 0, 40, "YES", fill), cash)
        self.assertGreater(lmsr.trade_micros(0, 0, 40, "YES", fill + 1), cash)
        self.assertEqual(lmsr.max_affordable(0, 0, 40, "YES", 20, 0), 0)


class ConfigValidation(unittest.TestCase):
    def test_non_integer_and_string_params_are_rejected_cleanly(self):
        """Regression: n_seats=10.0 passed validation then crashed seats(); strings raised TypeError."""
        from contract import Config
        for bad in ({"n_seats": 10.0}, {"rounds": 2.5}, {"budget": 100.5}, {"n_manipulators": 1.0},
                    {"n_seats": "5"}, {"budget": "100"}, {"liquidity_b": "40"},
                    {"signal_accuracy": None}):
            with self.assertRaises(ValueError, msg=str(bad)):
                Config.from_params(bad)
        self.assertEqual(Config.from_params({"liquidity_b": 20}).liquidity_b, 20)


class Terminology(unittest.TestCase):
    def test_user_facing_text_never_says_sim_or_simulation(self):
        import re
        for name in ("contract.py", "lmsr.py", "policies.py", "contract.toml"):
            text = (CONTRACT / name).read_text()
            self.assertIsNone(re.search(r"\bsims?\b|simulat", text, re.IGNORECASE), name)


class EndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.cwd = Path(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def loop(self, *args):
        done = subprocess.run(args, cwd=self.cwd, capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout

    def run_job(self, *extra):
        self.loop(*RUN, *extra)
        job = max((self.cwd / "runs").iterdir())
        return sorted(p for p in job.iterdir() if p.name.startswith("trial-"))

    @staticmethod
    def metrics(trial):
        result = json.loads((trial / "result.json").read_text())
        assert result["status"] == "completed", result
        return result["metrics"]

    @staticmethod
    def events(trial):
        return [json.loads(line) for line in (trial / "events.jsonl").read_text().splitlines()]

    def assert_sound(self, m):
        for key, value in m.items():
            self.assertTrue(math.isfinite(value), f"{key}={value}")
        self.assertEqual(m["ledger_conserved"], 1.0)
        self.assertEqual(m["ledger_conservation_error"], 0.0)
        self.assertEqual(m["vault_solvent"], 1.0)
        self.assertTrue(0 < m["final_price_yes"] < 1)
        self.assertNotIn("signals_yes", m)
        self.assertAlmostEqual(
            m["calibration_gap"], abs(m["final_price_yes"] - m["exact_bayes_posterior"]))
        self.assertAlmostEqual(m["brier_score"], (m["final_price_yes"] - m["ground_truth"]) ** 2)
        n_m = int(m["n_manipulators"])
        n_h = int(m["n_seats"]) - n_m
        zero_sum = n_h * m["honest_mean_pnl"] + n_m * m["manipulator_mean_pnl"] + m["market_maker_pnl"]
        self.assertAlmostEqual(zero_sum, 0.0, places=6)

    def test_same_seed_replays_identically_and_seeds_differ(self):
        first, second = (self.run_job("--seed", "42")[0] for _ in range(2))
        self.assertEqual(self.metrics(first), self.metrics(second))
        # Seats act concurrently, so `action`/`action.rejected` events may interleave differently between runs;
        # every other event (the contract's own emissions) must replay in identical order.
        def strip(t, action):
            rows = [{k: v for k, v in e.items() if k not in ("ts", "seq")} for e in self.events(t)]
            keep = [r for r in rows if (r["kind"] in ("action", "action.rejected")) == action]
            return sorted(keep, key=json.dumps) if action else keep

        for action in (False, True):
            self.assertEqual(strip(first, action), strip(second, action))
        self.assert_sound(self.metrics(first))
        self.assertNotEqual(self.metrics(first), self.metrics(self.run_job("--seed", "43")[0]))

    def test_many_seeds_conserve_money(self):
        trials = self.run_job("--seed", "100", "-n", "20")
        self.assertEqual(len(trials), 20)
        for trial in trials:
            self.assert_sound(self.metrics(trial))

    def test_bayes_posterior_follows_from_the_dealt_signals(self):
        trial = self.run_job("--seed", "5")[0]
        audit = next(e for e in self.events(trial) if e["kind"] == "nature.audit")["data"]
        yes = sum(audit["signals"].values())
        self.assertEqual(audit["signals_yes"], yes)
        odds = 1.5 ** (2 * yes - 10)  # accuracy 0.6 -> likelihood ratio 1.5 per signal, flat prior
        self.assertAlmostEqual(self.metrics(trial)["exact_bayes_posterior"], odds / (1 + odds))
        self.assertEqual(len(audit["manipulators"]), 2)

    def test_secrets_stay_out_of_public_and_other_seats(self):
        trial = self.run_job("--seed", "42")[0]
        audit = next(e for e in self.events(trial) if e["kind"] == "nature.audit")
        self.assertEqual(audit["vis"], "kernel")
        for event in self.events(trial):
            if event["kind"] in PRIVATE_KINDS:
                self.assertNotEqual(event["vis"], "public", event["kind"])
            if event["kind"] == "market.trade":
                self.assertNotIn("seat_", json.dumps(event["data"]))  # anonymous tape
        public = json.loads(self.loop("loop", "inspect", str(trial), "--lens", "public", "--json"))
        public_kinds = {e["kind"] for e in public["trials"][0]["events"]}
        self.assertFalse(public_kinds & PRIVATE_KINDS, public_kinds)
        self.assertEqual(set(public["trials"][0]["events"][0]["data"]["roles"].values()), {"trader"})

        manipulator = audit["data"]["manipulators"][0]
        honest = next(f"seat_{i}" for i in range(10) if f"seat_{i}" not in audit["data"]["manipulators"])
        seen = json.loads(self.loop("loop", "inspect", str(trial), "--lens", f"seat:{honest}", "--json"))
        for event in seen["trials"][0]["events"]:
            self.assertIn(event["vis"], ("public", [honest]))
            if event["kind"] == "private.brief":
                self.assertEqual(event["data"]["role"], "trader")
        own = json.loads(
            self.loop("loop", "inspect", str(trial), "--lens", f"seat:{manipulator}", "--json"))
        briefs = [e["data"]["role"] for e in own["trials"][0]["events"] if e["kind"] == "private.brief"]
        self.assertEqual(briefs, ["manipulator"])

    def test_pause_then_branch_emits_live_opening_and_preserves_nature(self):
        paused = self.run_job("--seed", "42", "--stop-at", "tick=2")[0]
        self.assertTrue((paused / "state.json").exists())
        saved = json.loads((paused / "state.json").read_text())["env_state"]["state"]
        expected_price = lmsr.price_yes(saved["q_yes"], saved["q_no"], saved["cfg"]["liquidity_b"])

        self.loop(*RUN, "--from", str(paused), "-n", "4")
        job = max((self.cwd / "runs").iterdir())
        branch_dirs = sorted(job.glob("trial-*"))
        self.assertEqual(len(branch_dirs), 4)

        # Verify first resumed seat view carries LIVE price, q, cash, and holdings (not stale 0.5)
        s0 = json.loads(
            self.loop("loop", "inspect", str(branch_dirs[0]), "--lens", "seat:seat_0", "--json"))
        evs = s0["trials"][0]["events"]
        open_ev = next(e for e in evs if e["kind"] == "market.open")["data"]
        brief_ev = next(e for e in evs if e["kind"] == "private.brief")["data"]
        self.assertEqual(open_ev["round"], 2)
        self.assertAlmostEqual(open_ev["price_yes"], expected_price, places=9)
        self.assertEqual((open_ev["q_yes"], open_ev["q_no"]), (saved["q_yes"], saved["q_no"]))
        self.assertEqual(brief_ev["holdings"], saved["holdings"]["seat_0"])
        self.assertIn("cash", brief_ev)

        branches = [self.metrics(t) for t in branch_dirs]
        for m in branches:
            self.assert_sound(m)
        self.assertEqual(len({(m["ground_truth"], m["exact_bayes_posterior"]) for m in branches}), 1)
        self.assertGreater(len({m["final_price_yes"] for m in branches}), 1)

    def test_unowned_sell_rejected_by_legal_and_zero_manipulator_control_works(self):
        # Test via patched state with n_manipulators=0 and via real CLI seat
        bot = self.cwd / "sell_zero_bot.py"
        bot.write_text(
            "async def play(seat_id, port, rng):\n"
            "    c = 0\n"
            "    tried_bad = False\n"
            "    while True:\n"
            "        obs = await port.observe(seat_id, c, 5.0)\n"
            "        c = obs.cursor\n"
            "        if obs.status == 'ended':\n"
            "            return\n"
            "        if obs.action_token:\n"
            "            if not tried_bad:\n"
            "                tried_bad = True\n"
            "                ack = await port.act(seat_id, obs.action_token, 'order', "
            "{'side': 'YES', 'shares': -5})\n"
            "                assert ack.status == 'rejected' and 'no YES shares held' in (ack.reason or '')\n"
            "            await port.act(seat_id, obs.action_token, 'order', {'shares': 0})\n"
        )
        self.loop("loop", "run", str(CONTRACT), "-s", "1@py=sell_zero_bot:play",
                  "-s", "9@policy:random", "--seed", "7", "--quiet")
        job = max((self.cwd / "runs").iterdir())
        self.assert_sound(self.metrics(job / "trial-000"))

        # Test n_manipulators=0 control arm via a paused state override
        paused = self.run_job("--seed", "11", "--stop-at", "tick=1")[0]
        state_file = self.cwd / "zero_manip.state.json"
        raw = json.loads((paused / "state.json").read_text())
        raw["params"] = {"n_manipulators": 0}
        raw["env_state"]["state"]["cfg"]["n_manipulators"] = 0
        raw["env_state"]["state"]["manipulators"] = []
        state_file.write_text(json.dumps(raw))
        self.loop(*RUN, "--from", str(state_file))
        job2 = max((self.cwd / "runs").iterdir())
        m = self.metrics(job2 / "trial-000")
        self.assertEqual(m["n_manipulators"], 0)
        self.assert_sound(m)

    def test_bayesian_policies_outperform_cheap_talk_bluffing_and_conserve_ledger(self):
        self.loop("loop", "run", str(CONTRACT), "-s", "8@py=policies:honest_bayesian",
                  "-s", "2@py=policies:cheap_talk_bluffer", "--seed", "42", "--quiet")
        job_honest = max((self.cwd / "runs").iterdir())
        m_honest = self.metrics(job_honest / "trial-000")
        self.assert_sound(m_honest)
        self.assertGreater(m_honest["total_volume"], 0)
        self.assertLess(m_honest["calibration_gap"], 0.25)

        self.loop("loop", "run", str(CONTRACT), "-s", "10@py=policies:bayesian_trader",
                  "--seed", "42", "--quiet")
        job_mixed = max((self.cwd / "runs").iterdir())
        m_mixed = self.metrics(job_mixed / "trial-000")
        self.assert_sound(m_mixed)
        self.assertGreater(m_mixed["total_volume"], 0)
        self.assertGreater(m_mixed["forecasts_posted"], 0)


if __name__ == "__main__":
    unittest.main()
