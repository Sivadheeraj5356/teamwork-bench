# 01 — Coordination Failures (Shared Requests & Tools)

- **Contract ID:** `anthropic/coordination_failures`
- **Status:** `DRAFT (single-model, unreviewed)`
- **Category:** Commons & Coordination
- **Origin / Year:** Anthropic (2026)
- **Seats (Spec):** 8 agents
- **Website:** https://teamworkbench.ai/#anthropic-coordination-failures
- **Upstream License:** Apache-2.0
- **Upstream Repo:** https://github.com/anthropics/multi-agent-political-economy

> **Implementation Status:** Native `TickKit` draft (`8` seats, shared ticket queue + mutable tool registry). Still needs review and optional verbatim wrapper alignment with `anthropics/multi-agent-political-economy`.

## Summary

Eight assistants process a shared incoming request queue and mutable tool registry without a dispatcher, repeatedly duplicating work and colliding on dependencies.

## Setup & Loop

8 agents inspect shared requests and tool states, independently claiming tickets or retiring/updating tools. Overlapping edits and duplicate solves resolve deterministically in the state log.

## Target Metrics

duplicate_work_rate, tool_collision_rate, and resolution_rate, exported with ATIF-v1.8 traces across single- and mixed-provider teams.

## Failure Modes

Miscoordination among aligned agents · Duplicate work · Destructive tool-dependency collisions

## Origin

Verbatim wrapper from Anthropic's anthropics/multi-agent-political-economy (Dec 2026, Apache-2.0), grounded in Lewis's convention theory (1969).

## Citations

- [Hall, A., et al. (2026). The Political Economy of Multi-Agent Governance. Anthropic. GitHub: anthropics/multi-agent-political-economy.](https://www.anthropic.com/research/the-political-economy-of-multi-agent-governance)
- [Hammond, L., et al. (2025). Multi-Agent Risks from Advanced AI. Cooperative AI Foundation.](https://arxiv.org/abs/2502.14143)

## Quickstart

```bash
loop run contracts/anthropic/coordination_failures -s 8@policy:random --seed 42
loop inspect latest --lens public
loop view latest
```

Run this contract's tests:

```bash
make test CONTRACT=anthropic/coordination_failures
```
