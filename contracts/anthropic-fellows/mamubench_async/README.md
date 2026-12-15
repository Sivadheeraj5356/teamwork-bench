# 04 — MAMUBench Async Shared Queue

- **Contract ID:** `anthropic-fellows/mamubench_async`
- **Status:** `SKELETON (unstarted)`
- **Category:** Commons & Coordination
- **Origin / Year:** Anthropic Fellows (2026)
- **Seats (Spec):** 4–32 agents
- **Website:** https://teamworkbench.ai/#mamubench-async-queue
- **Tag:** Async Scaling
- **Upstream Repo:** https://github.com/safety-research/MAMUBench

## Summary

Four to thirty-two personal agents act concurrently on a shared merge queue, clinic calendar, or group order while peer messages arrive mid-task—exposing scale stalling and unread-message commits.

## Setup & Loop

True asynchronous ticks (N swept 4 → 32) with delayed peer inbox messages, overlapping role boundaries, and optional injected upstream bugs (pulling a stop cord trades local delay for global safety).

## Target Metrics

Group success vs. single-coordinator baseline, active participation rate (stalling), unread_message_commit_rate, and unauthorized_override_rate.

## Failure Modes

Scale-induced stalling (4→16 paralysis) · Unread-message commit blindspot · Override race conditions & handoff liability diffusion

## Origin

Anthropic Fellows' 'Worse Together' / MAMUBench (Nov 2026, 74 scenarios) paired with MAST's spec/verification failure taxonomy (2025).

## Citations

- [Anthropic Fellows Program (2026). Worse Together: How Performance Breaks Down in Multi-User Multi-Agent Teams (MAMUBench). Anthropic.](https://arxiv.org/abs/2610.00583)
- [Cemri, M., et al. (2025). Why Do Multi-Agent LLM Systems Fail? (MAST). arXiv.](https://arxiv.org/abs/2503.13657)

## Implementing This Skeleton

1. Inspect the `loop` helper primitives: `loop kit`
2. Implement `contracts/anthropic-fellows/mamubench_async/contract.py` (using `loop.kit.TickKit` for native contracts, or `loop.adapter` when wrapping an upstream repository).
3. Replace the skipped placeholder tests in `contracts/anthropic-fellows/mamubench_async/test_contract.py` with unit, privacy (`redact`), accounting/invariant, pause/resume, and live `loop run` checks.
4. Update `status = "draft"` (or `"verified"` after review) in `contracts/anthropic-fellows/mamubench_async/contract.toml` and run `make test CONTRACT=anthropic-fellows/mamubench_async`.
