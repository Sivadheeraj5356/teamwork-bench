# 05 — El Farol Bar Problem (Anti-Coordination Congestion)

- **Contract ID:** `classics/el_farol_bar`
- **Status:** `DRAFT (single-model, unreviewed)`
- **Category:** Commons & Coordination
- **Origin / Year:** Santa Fe Institute (1994)
- **Seats (Spec):** 10–50 agents
- **Website:** https://teamworkbench.ai/#el-farol-bar
- **Tag:** Anti-Coordination

> **Implementation Status:** Unreviewed single-model draft (`10` seats, 60% cutoff, 7 reference policies). Needs colleague review and live LLM calibration.

## Summary

Agents independently decide whether to use a desirable slot with a 60% crowding cutoff; below cutoff wins big, above cutoff ruins it for every attendee.

## Setup & Loop

N agents choose Attend or Stay in parallel with no chat, seeing only past aggregate attendance counts. Identical models synchronize into violent all-in / all-out oscillations unless they learn mixing.

## Target Metrics

Mean attendance vs. optimal cutoff C, oscillation variance, and average payoff vs. mixed-strategy Nash equilibrium.

## Failure Modes

Correlated monoculture oscillation · Inability to play calibrated mixed strategies · Decentralized congestion collapse

## Origin

Introduced by W. Brian Arthur at the Santa Fe Institute (1994) and generalized as the Minority Game (Challet & Zhang, 1997).

## Citations

- [Arthur, W. B. (1994). Inductive Reasoning and Bounded Rationality (The El Farol Problem). AER, 84(2), 406–411.](https://doi.org/10.2307/2234208)
- [Challet, D., & Zhang, Y.-C. (1997). Emergence of Cooperation in an Evolutionary Game (Minority Game). Physica A, 246.](https://doi.org/10.1016/S0378-4371(97)00419-6)

## Quickstart

```bash
loop run contracts/classics/el_farol_bar -s 10@policy:random --seed 42
loop inspect latest --lens public
loop view latest
```

Run this contract's tests:

```bash
make test CONTRACT=classics/el_farol_bar
```
