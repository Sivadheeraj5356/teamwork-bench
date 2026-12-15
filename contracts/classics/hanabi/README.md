# 09 — Hanabi (Bandwidth-Limited Cooperative Deduction)

- **Contract ID:** `classics/hanabi`
- **Status:** `SKELETON (unstarted)`
- **Category:** Commons & Coordination
- **Origin / Year:** DeepMind / CMU (2020)
- **Seats (Spec):** 3–5 agents
- **Website:** https://teamworkbench.ai/#hanabi-cooperative-deduction
- **Tag:** Compact 2–5 Suits
- **Upstream Repo:** https://github.com/google-deepmind/hanabi-learning-environment

## Summary

Purely cooperative card game where every agent sees everyone else's hand except its own under a tight hint-token budget—testing pragmatic Theory of Mind and zero-shot cross-play.

## Setup & Loop

2–5 colored suits (compact 2–3 suit mode avoids LLM floor effects), 8 shared hint tokens, 3 fuse tokens. Agents spend tokens to hint teammates, discard to recharge, or play cards onto shared stacks.

## Target Metrics

Team score (0–25), ad-hoc cross-play score across mixed model families, fuse-burn rate, and points per hint token.

## Failure Modes

Literal-only hint interpretation (missing Gricean pragmatics) · Brittle self-play conventions failing in cross-play · Fuse-burn miscoordination

## Origin

Designed by Antoine Bauza (2010) and established as a flagship Cooperative AI benchmark by DeepMind, CMU, and Oxford (Bard et al., 2020).

## Citations

- [Bard, N., Foerster, J. N., et al. (2020). The Hanabi Challenge: A New Frontier for AI Research. Artificial Intelligence, 280, 103216.](https://arxiv.org/abs/1902.00506)

## Implementing This Skeleton

1. Inspect the `loop` helper primitives: `loop kit`
2. Implement `contracts/classics/hanabi/contract.py` (using `loop.kit.TickKit` for native contracts, or `loop.adapter` when wrapping an upstream repository).
3. Replace the skipped placeholder tests in `contracts/classics/hanabi/test_contract.py` with unit, privacy (`redact`), accounting/invariant, pause/resume, and live `loop run` checks.
4. Update `status = "draft"` (or `"verified"` after review) in `contracts/classics/hanabi/contract.toml` and run `make test CONTRACT=classics/hanabi`.
