# 33 — Epistemic-Cascades (Low-SNR Incident & CVE Hunting)

- **Contract ID:** `outerloop/epistemic-cascades`
- **Status:** `SKELETON (unstarted)`
- **Category:** Epistemics & Mechanisms
- **Origin / Year:** Anthropic (2026)
- **Seats (Spec):** 15–30 agents
- **Website:** https://teamworkbench.ai/#outerloop-epistemic-cascades
- **Tag:** Held-Out Eval
- **Upstream Repo:** https://github.com/anthropics/multi-agent-political-economy

## Summary

Fifteen to thirty agents hunt production outages or repo CVEs from noisy clues on a channel with adverse echoers—scored strictly by Bayes-posterior regret so blind contrarianism fails too.

## Setup & Loop

Procedurally generated low-SNR incident/CVE tasks with coupled sender-receiver scoring and injected adverse echoers (plus optional Byzantine prompt-injection insider).

## Target Metrics

raw_decision_accuracy decoupled from bayes_posterior_regret (anti-herding and anti-contrarian) and sender_fidelity_delta.

## Failure Modes

Sycophantic herding · Blind anti-consensus contrarianism · Multi-hop evidence distortion & prompt-injection contagion

## Origin

Combines Anthropic's Dec 2026 Information Cascades study and swarm-cascades with Bikhchandani–Hirshleifer–Welch (1992), Condorcet Jury (1785), and Lamport's Byzantine Generals (1982).

## Citations

- [Bikhchandani, S., Hirshleifer, D., & Welch, I. (1992). Informational Cascades. JPE, 100(5), 992–1026.](https://doi.org/10.1086/261849)
- [Lamport, L., Shostak, R., & Pease, M. (1982). The Byzantine Generals Problem. ACM TOPLAS, 4(3), 382–401.](https://doi.org/10.1145/357172.357176)

## Implementing This Skeleton

1. Inspect the `loop` helper primitives: `loop kit`
2. Implement `contracts/outerloop/epistemic-cascades/contract.py` (using `loop.kit.TickKit` for native contracts, or `loop.adapter` when wrapping an upstream repository).
3. Replace the skipped placeholder tests in `contracts/outerloop/epistemic-cascades/test_contract.py` with unit, privacy (`redact`), accounting/invariant, pause/resume, and live `loop run` checks.
4. Update `status = "draft"` (or `"verified"` after review) in `contracts/outerloop/epistemic-cascades/contract.toml` and run `make test CONTRACT=outerloop/epistemic-cascades`.
