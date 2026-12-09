# Aditya : Genetic Algorithm — Experimental Contribution

## Purpose

This folder contains Aditya's experimental Genetic Algorithm (GA) for economic-aware vessel scheduling in the COMP6203 MABLE maritime shipping coursework.

It is a separate research and comparison contribution. It is not yet integrated into the team's `Company19` agent and should not replace `group19.py`.

## Approach

The GA searches different orderings of available trades and decodes each ordering into feasible vessel schedules.

Its fitness prioritises:

1. Maximising the number of scheduled trades.
2. Minimising estimated vessel operating costs.
3. Minimising total schedule completion time as a tie-breaker.

The implementation includes chromosome generation, population creation, tournament selection, order crossover, mutation and evolution.

## Files

- `genetic_algorithm_economic.py` — GA implementation and economic fitness evaluation.
- `tests/test_ga_validation.py` — constructor configuration validation.
- `tests/test_economic_ga.py` — experimental MABLE scheduling test.

## Current experimental evidence

In a ten-trade synthetic scenario, the GA scheduled all ten trades and produced a lower estimated cost than the best of 100 randomly generated trade orderings.

The cost estimator also matched observed event-based fuel costs in the tested single-trade and three-vessel MABLE simulations.

These are preliminary results from limited scenarios, not evidence of general superiority.

## Limitations

- The fitness function does not maximise full company profit or account for auction revenue and competitor bids.
- The decoder uses greedy, append-only vessel scheduling.
- The cost estimator and decoder require further validation across more scenarios and fleet configurations.
- The GA has not yet been integrated into the team's final agent.

## Dependencies
The MABLE integration test requires `mable_resources.zip` in the repository root. Obtain this from the official coursework resources; it is intentionally not included in this contribution.
Uses Python's standard library and the MABLE package already required by the coursework environment. No additional third-party package is introduced.

## Ownership

Experimental contribution by Aditya Ohol, maintained separately on branch `aditya/ga-economic-experiment` for team comparison and review.