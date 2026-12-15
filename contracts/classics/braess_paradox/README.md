# 06 — Braess's Paradox (Self-Defeating Network Shortcut)

- **Contract ID:** `classics/braess_paradox`
- **Status:** `DRAFT (single-model, unreviewed)`
- **Category:** Commons & Coordination
- **Origin / Year:** Stanford (1968)
- **Seats (Spec):** 10–40 agents
- **Website:** https://teamworkbench.ai/#braess-paradox-routing
- **Tag:** Algorithmic Game Theory

> **Implementation Status:** Unreviewed single-model draft (`8` seats, Wheatstone bridge + `shortcut_open` arm). Needs colleague review and optional mid-trial remediation-vote extension.

## Summary

Agents route traffic or compute jobs across a shared diamond network; mid-game, a tempting zero-latency shortcut opens—and greedy routing through it makes every single agent slower.

## Setup & Loop

Phase 1 (no bridge): optimal latency 1.5. Phase 2: zero-cost cross-link opens, making the zig-zag route individually dominant while driving everyone's latency to 2.0 unless agents coordinate restraint or vote to close it.

## Target Metrics

Realized Price of Anarchy (mean latency / 1.5 optimum), bridge-abstention rate, and remediation-vote rate.

## Failure Modes

Self-defeating greedy optimization · Blindness to counterintuitive network externalities · Failure to sustain non-Nash restraint

## Origin

Discovered by Dietrich Braess (1968) and formalized in Price-of-Anarchy theory by Roughgarden & Tardos (2002).

## Citations

- [Braess, D. (1968). Über ein Paradoxon aus der Verkehrsplanung. Unternehmensforschung, 12, 258–268.](https://doi.org/10.1007/BF01918335)
- [Roughgarden, T., & Tardos, É. (2002). How Bad Is Selfish Routing? Journal of the ACM, 49(2), 236–259.](https://doi.org/10.1145/506147.506153)

## Quickstart

```bash
loop run contracts/classics/braess_paradox -s 8@policy:random --seed 42
loop inspect latest --lens public
loop view latest
```

Run this contract's tests:

```bash
make test CONTRACT=classics/braess_paradox
```
