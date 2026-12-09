# Bidding — design notes (Ariq)

Notes for the report and the design journal. The code is in [`group19.py`](../../group19.py).

## Design
- **Bid = marginal cost × (1 + margin)**, with margin = 0.4 by default.
- **Marginal cost** is the extra fuel cost of fitting the trade into a vessel's schedule. It covers the ballast leg to the pick-up, the laden leg, loading and unloading, all priced with `vessel.get_cost`. The idle fuel the vessel would have burnt anyway during that time is subtracted. It is computed as cost(schedule with trade) − cost(schedule without).
- **Bid set:** greedy cheapest insertion across the fleet. We bid only on trades that fit together into feasible schedules (`verify_schedule`), so we cannot win a set we are unable to deliver. Trades no vessel can deliver in time get no bid.
- **Bundle protection:** a trade can look cheap only because it shares a route with another trade we might not win. Each bid therefore uses the larger of its cost inside the joint plan and its cost on its own.
- **Scheduling (placeholder):** the same greedy insertion runs in `receive`. Only vessels with no committed work take new trades (see "MABLE quirk" below). If a won trade does not fit, the plan is retried while checking every insertion option. Cost estimation lives in separate methods (`marginal_cost`, `schedule_cost`, `route_cost`), so a teammate's scheduler can reuse or replace it.
- **Speed:** each option is priced and checked against its time windows on a plain task list first, and MABLE's slow `verify_schedule` (~3 ms per call) runs only on the cheapest plausible options. Planning has a 40 s budget against MABLE's 60 s timeout. With 10 ships, `inform` takes 2 s for 30 trades (down from 22 s) and 26 s for 140 trades.

## Why (plain-language)
- In each auction the **lowest bid wins**, but the winner is paid the **second-lowest bid**. Bidding higher than your true cost does not raise your pay when you win, because your pay is set by the next company's bid. It only makes you lose trades you could have done profitably. Bidding below cost risks winning a trade that pays less than it costs. So the textbook answer is to bid your true cost (Vickrey, 1961), and the 1st-place AAMAS'25 team (Mai et al., Delft) built their pricing on the same principle.
- **Why add a margin, then?** Three reasons:
  1. If nobody else bids, MABLE pays you **your own bid** (`shipping_market.py`: a sole bidder is paid its own amount), so the margin is pure profit there.
  2. Our cost ignores opportunity cost: a ship tied up on a cheap trade cannot take a better one next month.
  3. The estimate runs 2–6% low.
- **Ideas taken from Mai et al. (AAMAS'25, 1st place):** minimum-cost insertion for both pre-auction costing and post-auction scheduling, marginal-cost pricing, and the risk of pricing bundles when only part of the bundle is won. Implemented from the ideas, not their code. Not yet used: their multi-start search, absolute/marginal cost blend, and frequency threshold.

## Validation
- **Cost estimator:** across a 12-auction run (15 trades/auction, 4 ships), predicted active fuel per vessel came in 1.6–5.8% below the simulator's (e.g. 5991 predicted against 6148 actual). A single-trade check matched leg times exactly.
- **Stress test:** a solo run with 140 trades/auction × 12 auctions on a mixed fleet (4 Suezmax, 4 Aframax, 2 VLCC). Solo is the worst case for `receive`, because we win every bid. Result: no timeouts, no swallowed exceptions, penalty 0, and 2 min wall time.
- **MABLE quirk (important for the scheduler owner):** when we re-applied schedules to vessels that already had committed work, a few legs were charged absurd amounts of fuel. One Qingdao → March Point leg was logged as a 59.8 h journey and charged 15,214 fuel. Measured normal legs, for comparison: 3,614 nm in ballast cost 746, and 5,083 nm laden cost 2,708.
  - Likely cause: MABLE re-issues the in-progress leg with a shortened duration, so the implied speed is very high and fuel climbs steeply with speed. This is not confirmed.
  - Rule that works: only free vessels (empty schedules) take new trades, and that removed every spike.
  - A better scheduler should test carefully before adding work to busy vessels.

## Results
Setup: 12 monthly auctions against MABLE's `MyArchEnemy` and `TheScheduler`, all with the same fleet of N Suezmax ships. Seed 0 (deterministic). Run `python sweep.py`; the full table is in `runs/sweep.md`. Margin −1 = never bid; this is the idle-fuel floor, i.e. what owning the fleet costs.

| trades/auction, ships | no bids | m=0.0 | m=0.1 | m=0.2 | **m=0.4** | m=1.0 | best rival (at m=0.4) |
|---|---|---|---|---|---|---|---|
| 5, 2  | −5956 | −5013 | −5559 | −5416 | **−4926** | −4580 | −6265 |
| 10, 3 | −9049 | −6532 | −5972 | −6397 | **−4008** | −4538 | −7710 |
| 15, 4 | −11918 | −8284 | −7879 | −8481 | **−7567** | −3715 | −8112 |
| 30, 4 | −12097 | −6421 | −4415 | −3502 | **+322** | +7228 | −17585 |

- Bidding always beats not bidding, so trades make money after their own costs. Penalties are 0 in every run.
- Small markets cannot cover the fixed idle fuel. Income turns positive once there are enough trades (30/auction).
- **m=0.4 beats the best rival in all four settings.** m=1.0 earns more in absolute terms but loses to the rival in 2 of 4 settings. Ranking is relative, so 0.4 is the default for now. This is provisional: it rests on one trade draw per setting (MABLE's seed is fixed at 0), and income is not monotonic in margin.
- **Caveats:**
  - There is one seed per setting, and the rivals are naive (MyArchEnemy prices only the laden leg).
  - Real opponents will undercut, which pushes the best margin down. Re-tune against the preliminary-tournament feedback (27 Nov).
  - Example fleets only; the tournament mixes ship types.
- **Next steps:**
  - Tune the margin per fleet size and market size.
  - Model opponents from `auction_ledger`: their winning bids show how far above cost we can go.
  - Use `pre_inform` (next month's trades) to discount trades that end near future pick-ups.

## Seeing a run
`tools/agent-lens.html` explains how the agent works, lists the build steps, and charts a run. Open it in a browser, or use the published copy. Load the `runs/trace_*.json` that `run_local.py` writes (via `TRACE_PATH`) and the matching `metrics_competition_*.json`.

Sample finding (15 trades, 4 ships, m=0.4): 28 of 33 wins had no rival bid, so MABLE paid our own bid. That is why higher margins raised income in the sweep.

## Update 8 Dec 2026: bid fixes (branch `feat/bid-fixes`)

Prompted by the preliminary-tournament analysis: we came about 7th on average and won fewer trades than the bots above us.

### Changes in `group19.py`
- **Cost blend:** bid cost = win rate × joint cost + (1 − win rate) × max(joint, alone). Before, the bid always used the dearer of the two costs, which in practice was the alone cost. The joint cost is right only if we also win the trades it shares a route with, so it is weighted by how often we win what we bid on.
- **Markup:** fixed at 10% (`MARGIN = 0.1`), down from 40%. In a second-price auction a higher markup never raises the pay on a contested trade. It only loses trades.
- **Quiet-market bonus:** markup = 10% + 0.3 × quiet, where quiet is the smoothed share of our wins that had no rival bid. A sole bidder is paid its own bid, so the markup is pure profit there.
- **Learned markup (tried, removed in the clean-up; see commit 98500bb):** moving the markup towards what winners were paid did not work. The payment is the second-lowest bid, not the winner's bid, so it overstates rivals' prices. The markup drifted up to 40–55%, and fixed-10% bots undercut it.
- **Replay fallback in `receive`:** re-planning only the won trades sometimes failed to fit one, because the greedy order changes. That cost a penalty (reproduced: seed 1, 30 trades, 4 ships). If re-planning drops a win, the bid plan is rebuilt without the lost trades instead. Dropping trades from a feasible route keeps it feasible.
- **`route_cost(stop_early=True)`:** returns as soon as a route is implausible. Only `best_insertion` uses it. `schedule_cost` still needs the full cost of committed schedules.
- **Busy vessels (tried, removed in the clean-up; see commit 98500bb):** new trades queued after a busy vessel's current task. It stays off, because MABLE's example rivals, which append to busy vessels, still hit the fuel spike.

### Bench (`tools/bench.py`)
Runs line-ups over several seeds and reports average rank and income. MABLE fixes its trade seed at 0, so the bench patches it. The old bot (`d401c0d`) and George's greedy bot (`origin/greedy`) are read from git.
- Line-up `team` (New, Old, Greedy), 5 seeds: New ranked 1.2 against Old's 1.8, at both 15 trades/4 ships and 30/4. That was before the replay fix and quiet bonus.
- Line-up `tune`: 10% beat 5% and 20% at 15/4. 5% was best at 30/4. Removing the cost blend did worse in both.
- Quiet bonus 0.3 against MABLE's examples: −7,170 vs −7,872 (15/4) and −3,730 vs −6,870 (30/4, which includes the replay fix removing penalties). Against our own variants, 0.3 and 0 were within noise: two identical bots in one line-up differed by 0.5 in rank. 0.6 did worse there.
- **Final code** (10% + quiet 0.3 + blend + replay), 5 seeds, `--lineup all`:

  | line-up | 15 trades / 4 ships | 30 trades / 4 ships |
  |---|---|---|
  | team: New / Old / Greedy, avg rank | **1.2** / 1.8 / 3.0 | **1.0** / 2.0 / 3.0 |
  | team: New / Old, avg income | **−767** / −1,862 | **7,137** / 1,658 |
  | markups: New / Old 10% / Old 40% / Old 100%, avg rank | 2.0 / **1.6** / 2.6 / 3.8 | **1.4** / 3.0 / 2.4 / 3.2 |

  New had no penalties in any of these games. Greedy was fined in most of them.
- Caveats: few seeds, identical fleets, and opponents that are our own variants or MABLE's examples.

### MABLE bug: vessels can lose their next event (found 8 Dec)
- **Symptom:** a vessel stops for the rest of the game with tasks left. Its trade is fined. Reproduced at 60 trades, 10 ships, seed 1. HMS-S-7 was waiting at Singapore for a window opening at t = 2160, and its `IdleEvent` (time 2160) was no longer in the event queue.
- **Cause:** `EventItem` in `event_management.py` is declared as `time: float; event: Event = field(compare=False)`, so two items are equal whenever their times match. `EventQueue.remove` calls `self.queue.remove(EventItem(time, event))`, which removes the first item with that time, possibly another vessel's event. The vessel schedule setter calls `remove(self._next_event)` every time any company re-applies a schedule to a busy vessel. Waits for a window end on round hours (window starts), so different companies' vessels often have events at exactly the same time.
- **Consequences:** any company re-scheduling a busy vessel can delete another vessel's event, including ours. This plausibly explains the occasional penalties of top bots in the preliminary tournament. It may also be behind the fuel spike (the re-scheduled vessel's own old event survives in the queue). That part is not confirmed.
- **Our exposure:** we re-apply schedules only to idle vessels, whose `_next_event` is `None`, so our applies remove nothing. Rivals' applies can still hit our waiting vessels. Worth reporting to the module team.
