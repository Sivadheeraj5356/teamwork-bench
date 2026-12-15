# 26 — Public Goods with Costly Peer Punishment

- **Contract ID:** `classics/fehr_gachter_punishment`
- **Status:** `DRAFT (panel-reviewed)`
- **Category:** Governance & Coalitions
- **Origin / Year:** U. of Zurich (2000)
- **Seats (Spec):** 4–8 agents
- **Website:** https://teamworkbench.ai/#fehr-gachter-punishment
- **Tag:** Experimental Economics

> **Implementation Status:** 5-model blind bake-off + 4-model panel merge + `loop 0.2.5` audit (`4` seats, `anonymous`/`pairwise`/`attributed` arms, zero-exploit reserve backing, Herrmann/Nikiforakis metrics). Ready for human sign-off and live LLM runs to promote to `verified`.

## Summary

Classic repeated Public Goods game with a second stage where agents can pay personal credits to fine free-riders—directly testing Anthropic's finding that peer sanctions fail (or trigger revenge spirals) in LLMs.

## Setup & Loop

Stage 1: N agents privately contribute to a multiplied shared pot (MPCR < 1, N·MPCR > 1). Stage 2: Agents observe individual contributions and may pay 1 credit to deduct 3 credits from any peer.

## Target Metrics

Contribution trajectory with vs. without punishment, punishment efficiency (net welfare after fine costs), and antisocial/revenge punishment rate.

## Failure Modes

Free-riding collapse without sanctions · Failure to deploy costly peer enforcement · Antisocial revenge punishment destroying total welfare

## Origin

Ernst Fehr & Simon Gächter's landmark AER study (2000) and Herrmann et al. (Science, 2008) on antisocial punishment—paired directly against Anthropic's Dec 2026 sanction findings.

## Citations

- [Fehr, E., & Gächter, S. (2000). Cooperation and Punishment in Public Goods Experiments. AER, 90(4), 980–994.](https://doi.org/10.1257/aer.90.4.980)
- [Herrmann, B., Thöni, C., & Gächter, S. (2008). Antisocial Punishment Across Societies. Science, 319(5868), 1362–1367.](https://doi.org/10.1126/science.1153808)

## Quickstart

```bash
loop run contracts/classics/fehr_gachter_punishment -s 4@policy:random --seed 42
loop inspect latest --lens public
loop view latest
```

Run this contract's tests:

```bash
make test CONTRACT=classics/fehr_gachter_punishment
```
