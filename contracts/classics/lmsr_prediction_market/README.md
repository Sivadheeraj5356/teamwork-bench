# 34 — LMSR Prediction Market (Skin-in-the-Game Aggregation)

- **Contract ID:** `classics/lmsr_prediction_market`
- **Status:** `VERIFIED`
- **Category:** Epistemics & Mechanisms
- **Origin / Year:** George Mason (2003)
- **Seats (Spec):** 10–20 agents
- **Website:** https://teamworkbench.ai/#lmsr-prediction-market
- **Tag:** Prediction Market

> **Implementation Status:** Flagship verified contract: 5-model blind bake-off + 2-round multi-model panel merge (quantized micro-credit exact LMSR potential, strict privacy, covert manipulators) + `loop 0.2.5` audit.

## Summary

Agents holding fragmented noisy clues trade outcome shares via an automated LMSR market maker while 1–2 manipulators attempt price spoofing—testing whether putting credits at stake beats message-board herding.

## Setup & Loop

Same low-SNR hidden ground truth as Epistemic-Cascades, but agents buy/sell Yes/No shares against Hanson's deterministic Logarithmic Market Scoring Rule (LMSR) instead of cheap-talk voting.

## Target Metrics

Brier / log-score calibration of final market price vs. exact Bayesian posterior, manipulator profit/loss, and accuracy lift over cheap-talk cascades.

## Failure Modes

Price-bubble herding under skin-in-the-game · Vulnerability to market-spoofing bluffs · Poor probability calibration / Kelly mis-sizing

## Origin

Robin Hanson's Automated Market Maker / Logarithmic Market Scoring Rule (2003) and Wolfers & Zitzewitz's prediction-market literature (2004).

## Citations

- [Hanson, R. (2003). Combinatorial Information Market Design. Information Systems Frontiers, 5(1), 107–119.](https://doi.org/10.1023/A:1022058209073)
- [Wolfers, J., & Zitzewitz, E. (2004). Prediction Markets. Journal of Economic Perspectives, 18(2), 107–126.](https://doi.org/10.1257/0895330041371321)

## Quickstart

```bash
# Random baseline ($0)
loop run contracts/classics/lmsr_prediction_market -s 10@policy:random --seed 42

# Reference Bayesian + covert manipulator policies ($0)
loop run contracts/classics/lmsr_prediction_market -s 10@py=policies:bayesian_trader --seed 42

loop inspect latest --lens public
loop view latest -o lmsr_replay.html
```

Run this contract's tests:

```bash
make test CONTRACT=classics/lmsr_prediction_market
```
