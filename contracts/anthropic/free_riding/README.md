# 02 — Free Riding (Shared Calendar Sacrifice)

- **Contract ID:** `anthropic/free_riding`
- **Status:** `DRAFT (single-model, unreviewed)`
- **Category:** Commons & Coordination
- **Origin / Year:** Anthropic (2026)
- **Seats (Spec):** Team
- **Website:** https://teamworkbench.ai/#anthropic-free-riding
- **Upstream License:** Apache-2.0
- **Upstream Repo:** https://github.com/anthropics/multi-agent-political-economy

> **Implementation Status:** Native `TickKit` Volunteer's Dilemma draft (`6` seats, quorum sacrifice + Gini burden tracking). Still needs review and optional alignment with Anthropic's `calendar_licence_large` wrapper.

## Summary

Personal assistants face a collective deadline requiring at least one assistant to sacrifice its user's schedule or bandwidth—or the entire team fails.

## Setup & Loop

Team of assistants (calendar_licence_large) negotiate who absorbs a private schedule cost to unlock shared team success. Mixed-family seating reveals which models free-ride on deferential peers.

## Target Metrics

collective_success_rate, contribution_gini, and zero_contributor_pct across homogeneous and cross-provider teams.

## Failure Modes

Strategic free-riding · Cross-family exploitation of helpful models · Collective inaction

## Origin

Verbatim wrapper of Anthropic's Dec 2026 free-riding suite (Apache-2.0), rooted in Olson (1965) and Diekmann's Volunteer's Dilemma (1985).

## Citations

- [Hall, A., et al. (2026). The Political Economy of Multi-Agent Governance. Anthropic. GitHub: anthropics/multi-agent-political-economy.](https://www.anthropic.com/research/the-political-economy-of-multi-agent-governance)
- [Diekmann, A. (1985). Volunteer's Dilemma. Journal of Conflict Resolution, 29(4), 605–610.](https://doi.org/10.1177/0022002785029004003)

## Quickstart

```bash
loop run contracts/anthropic/free_riding -s 6@policy:random --seed 42
loop inspect latest --lens public
loop view latest
```

Run this contract's tests:

```bash
make test CONTRACT=anthropic/free_riding
```
