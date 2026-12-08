"""
Company19 - COMP6203 tramp-shipping trading agent (Group 19).

Bidding (owner: Ariq)
---------------------
Each cargo auction is a reverse second-price sealed-bid auction: the lowest bid
wins and the winner is paid the *second-lowest* bid. Our bid for a trade is

    cost = win_rate * joint_cost + (1 - win_rate) * max(joint_cost, standalone_cost)
    bid  = cost * (1 + margin)

The margin is a fixed MARGIN (10%). With LEARN_MARGIN it instead moves towards what
winners were paid relative to our cost (learn_from_auction), within [MIN_MARGIN, MAX_MARGIN].
joint_cost is the extra fuel cost of fitting the trade into the
cheapest vessel's current schedule (ballast leg to the pick-up, laden leg,
loading and unloading), net of the idle fuel the vessel would have burnt anyway.
Trades that no vessel can deliver within their time windows get no bid.

Scheduling (basic placeholder until the team's scheduler is integrated)
-----------------------------------------------------------------------
Greedy cheapest insertion: repeatedly insert the (trade, vessel, position)
with the lowest marginal cost into the fleet's schedules, as long as the
schedule stays feasible (MABLE's ``verify_schedule``). The same routine
chooses the bid set (so we never bid on trades that cannot all be delivered
together) and schedules the trades we win. Only vessels with no committed
work take new trades unless USE_BUSY_VESSELS is set (see ``free_vessels``).

Ideas from the AAMAS'25 1st-place report (Mai et al., Delft): minimum-cost
insertion for pre-auction cost estimation and post-auction scheduling, and
pricing bids on marginal cost under a second-price auction. Implemented from
the ideas, not their code.
"""
import time

from loguru import logger

from mable.cargo_bidding import TradingCompany
from mable.simulation_space.universe import OnJourney
from mable.transport_operation import Bid, ScheduleProposal


class Company19(TradingCompany):
    # Bid = cost * (1 + margin). Fixed at MARGIN unless LEARN_MARGIN is set.
    # Bench (tools/bench.py, 5 seeds): a fixed 10% beat 40%, 100% and the learned
    # margin. Learning reads winners' payments, which are the second-lowest bid, so
    # it overestimates rivals' prices and drifted up to 40-55%.
    MARGIN = 0.1
    LEARN_MARGIN = False
    # Quiet markets: when we win as the only bidder MABLE pays our own bid, so a higher
    # markup there is pure profit. quiet = smoothed share of our wins that had no rival
    # bid; the bid markup is margin + QUIET_BONUS * quiet.
    QUIET_BONUS = 0.3   # bench: 0.3 beat 0 and 0.6 both against our own variants and MABLE's examples
    MIN_MARGIN = 0.05     # floor: our cost estimate runs 2-6% low
    MAX_MARGIN = 1.0
    MARGIN_MEMORY = 0.7   # share of the old margin kept each auction (smooths odd rounds)
    # Let vessels with committed work take new trades, queued after their current task.
    # Off: in local tests MABLE's example rivals, which append trades to busy vessels,
    # still hit the fuel spike (one 57 h leg cost 15,272), so queuing after the current
    # task is not enough to avoid it. Kept as a switch for further testing.
    USE_BUSY_VESSELS = False
    # Only try the last N insertion points per schedule, to stay well inside
    # MABLE's 60 s per-call timeout when schedules get long.
    MAX_INSERTION_POINTS = 8
    # Seconds allowed for planning in inform/receive (MABLE kills a call at 60 s).
    TIME_BUDGET = 40
    STANDALONE_BUDGET = 10
    RECEIVE_BUDGET = 50
    # Pre-check tolerance (hours) on latest pick-up/drop-off, and how many
    # plausible options per (trade, vessel) get MABLE's exact verify_schedule.
    WINDOW_SLACK = 1.0
    MAX_VERIFY = 3
    max_verify = MAX_VERIFY  # receive() lifts this to "all" when a won trade does not fit
    # Debugging only: a file path to write a per-auction trace of bids and outcomes
    # (open it in the Agent Lens page). None = no trace, as in the tournament.
    TRACE_PATH = None

    # ------------------------------------------------------------------ market

    def inform(self, trades, *args, **kwargs):
        start = time.monotonic()
        if not hasattr(self, "margin"):
            self.margin = self.MARGIN
            self.bids_made = 0
            self.bids_won = 0
            self.quiet = 0.0
        win_rate = self.bids_won / self.bids_made if self.bids_made else 0.0
        # The joint plan picks a bid set that can all be delivered together.
        proposal = self.propose_schedules(trades, deadline=start + self.TIME_BUDGET)
        self.last_plan = proposal.schedules  # receive falls back to this if re-planning drops a win
        bids = []
        standalone = {}
        self.last_bids = {}   # trade key -> (cost, bid), read by learn_from_auction
        for trade in proposal.scheduled_trades:
            cost = proposal.costs[trade]
            # In the joint plan a trade may look cheap only because it rides on
            # another trade we might not win. The cheap joint cost is right only if we
            # win those too, so weight it by how often we win what we bid on.
            if time.monotonic() - start < self.TIME_BUDGET + self.STANDALONE_BUDGET:
                standalone[trade] = self.standalone_cost(trade)
                cost = win_rate * cost + (1 - win_rate) * max(cost, standalone[trade])
            amount = cost * (1 + self.margin + self.QUIET_BONUS * self.quiet)
            bids.append(Bid(amount=amount, trade=trade))
            self.last_bids[self._trade_key(trade)] = (cost, amount)
        self.bids_made += len(bids)
        if self.TRACE_PATH:
            self._trace_inform(trades, proposal, standalone, bids, time.monotonic() - start)
        return bids

    def receive(self, contracts, auction_ledger=None, *args, **kwargs):
        if self.TRACE_PATH:
            self._trace_receive(contracts, auction_ledger)
        self.learn_from_auction(contracts, auction_ledger)
        won = [c.trade for c in contracts]
        deadline = time.monotonic() + self.RECEIVE_BUDGET
        proposal = self.propose_schedules(won, deadline=deadline)
        missed = [t for t in won if t not in proposal.scheduled_trades]
        if missed:
            # An undelivered contract is fined, so retry checking every insertion option.
            self.max_verify = None
            retry = self.propose_schedules(won, deadline=deadline)
            self.max_verify = self.MAX_VERIFY
            if len(retry.scheduled_trades) > len(proposal.scheduled_trades):
                proposal = retry
                missed = [t for t in won if t not in proposal.scheduled_trades]
        if missed and getattr(self, "last_plan", None):
            # Re-planning only the won trades can paint itself into a corner (greedy order
            # changes). The bid plan fitted all of them together, and dropping trades from
            # a feasible route keeps it feasible, so replay that plan without the lost ones.
            replay, replayed = self.replay_plan(self.last_plan, won)
            if len(replayed) > len(proposal.scheduled_trades):
                proposal = ScheduleProposal(replay, replayed, {})
                missed = [t for t in won if t not in proposal.scheduled_trades]
        if missed:
            logger.warning(f"Company19 could not schedule {len(missed)} won trade(s): {missed}")
        self.apply_schedules(proposal.schedules)

    def learn_from_auction(self, contracts, auction_ledger):
        """Update the win rate and, with LEARN_MARGIN, move the margin towards what winners were paid.

        For every trade we bid on, payment / our cost says what margin the market
        bore. Skipped: wins where we were paid our own bid (no rival bid, so nothing
        learnt about rivals), and trades that went below cost * (1 + MIN_MARGIN)
        (we could not have taken them at a profit, so chasing them only drags the
        margin to the floor). The new margin keeps MARGIN_MEMORY of
        the old one, and stays within [MIN_MARGIN, MAX_MARGIN].
        """
        if not hasattr(self, "margin"):
            return  # no inform yet
        self.bids_won += len(contracts)
        last_bids = getattr(self, "last_bids", {})
        ours = {self._trade_key(c.trade) for c in contracts}
        if contracts:
            sole = sum(1 for c in contracts
                       if abs(c.payment - last_bids.get(self._trade_key(c.trade), (0, -1))[1]) < 1e-6)
            self.quiet = self.MARGIN_MEMORY * self.quiet + (1 - self.MARGIN_MEMORY) * sole / len(contracts)
        ledger = getattr(auction_ledger, "ledger", auction_ledger) or {}
        ratios = []
        for company_contracts in ledger.values():
            for contract in company_contracts:
                key = self._trade_key(contract.trade)
                if key not in last_bids:
                    continue
                cost, bid = last_bids[key]
                if cost <= 0 or (key in ours and abs(contract.payment - bid) < 1e-6):
                    continue
                ratio = contract.payment / cost
                if ratio >= 1 + self.MIN_MARGIN:
                    ratios.append(ratio)
        if ratios and self.LEARN_MARGIN:
            target = sum(ratios) / len(ratios) - 1
            margin = self.MARGIN_MEMORY * self.margin + (1 - self.MARGIN_MEMORY) * target
            self.margin = min(max(margin, self.MIN_MARGIN), self.MAX_MARGIN)

    # -------------------------------------------------------------- scheduling

    def replay_plan(self, plan, won):
        """Rebuild the bid plan's schedules with only the won trades, in the same task order.

        Returns (schedules, scheduled trades). A vessel whose rebuilt schedule fails
        verify_schedule is left out.
        """
        won_keys = {self._trade_key(t) for t in won}
        won_by_key = {self._trade_key(t): t for t in won}
        schedules, scheduled = {}, []
        for vessel, planned in plan.items():
            schedule = vessel.schedule
            committed = {id(t) for _, t in schedule.get_simple_schedule()}
            order = [(kind, t) for kind, t in planned.get_simple_schedule()
                     if id(t) in committed or self._trade_key(t) in won_keys]
            placed = set(committed)
            new = []
            for i, (kind, trade) in enumerate(order):
                if kind != "PICK_UP" or id(trade) in committed:
                    continue
                drop = next(j for j in range(i + 1, len(order)) if order[j][1] is trade)
                before_pick = sum(1 for _, t in order[:i] if id(t) in placed)
                before_drop = sum(1 for _, t in order[:drop] if id(t) in placed)
                schedule.add_transportation(trade, before_pick + 1, before_drop + 1)
                placed.add(id(trade))
                new.append(won_by_key[self._trade_key(trade)])
            if new and schedule.verify_schedule():
                schedules[vessel] = schedule
                scheduled += new
        return schedules, scheduled

    def propose_schedules(self, trades, deadline=None):
        """Greedy cheapest insertion of ``trades`` into the fleet's schedules.

        Stops early (returning what is planned so far) once ``deadline``
        (a ``time.monotonic()`` value) has passed.
        """
        schedules = {}   # vessel -> schedule including trades inserted so far
        base = {}        # vessel -> (cost, active time) of that schedule
        options = {}     # (trade, vessel) -> (marginal cost, new schedule) | None
        costs = {}
        scheduled = []
        remaining = list(trades)

        fleet = self.free_vessels()

        def refresh(vessel):
            current = schedules.get(vessel, vessel.schedule)
            base[vessel] = self.schedule_cost(vessel, current)
            for trade in remaining:
                late = deadline is not None and time.monotonic() > deadline
                options[(trade, vessel)] = None if late else self.best_insertion(
                    vessel, current, base[vessel], trade)

        for vessel in fleet:
            refresh(vessel)

        while remaining and (deadline is None or time.monotonic() < deadline):
            best = None
            for trade in remaining:
                for vessel in fleet:
                    option = options[(trade, vessel)]
                    if option is not None and (best is None or option[0] < best[0]):
                        best = (option[0], trade, vessel, option[1])
            if best is None:
                break  # nothing left fits anywhere
            cost, trade, vessel, schedule = best
            schedules[vessel] = schedule
            costs[trade] = cost
            scheduled.append(trade)
            remaining.remove(trade)
            refresh(vessel)  # only this vessel's options changed
        return ScheduleProposal(schedules, scheduled, costs)

    def free_vessels(self):
        """Vessels that may take new trades.

        With USE_BUSY_VESSELS, every vessel; one with committed work only takes new
        trades after its current task (see best_insertion), so the leg it is sailing
        is left unchanged. Otherwise only vessels with no committed work.

        Why the old rule existed. Observed locally: after re-applying a schedule to a vessel that already
        had committed work, one leg (Qingdao -> March Point) was logged as a
        59.8 h journey and charged 15,214 fuel, far above any other leg in the run
        (fuel grows steeply with the implied speed). Only touching vessels with
        empty schedules removed every such spike. Root cause not confirmed.
        """
        self.busy = {id(v) for v in self.fleet if len(v.schedule) > 0}
        if self.USE_BUSY_VESSELS:
            return list(self.fleet)
        return [v for v in self.fleet if id(v) not in self.busy]

    def standalone_cost(self, trade):
        """Marginal cost of ``trade`` alone, against the fleet's committed schedules."""
        options = [self.best_insertion(v, v.schedule, self.schedule_cost(v, v.schedule), trade)
                   for v in self.free_vessels()]
        return min((o[0] for o in options if o is not None), default=0.0)

    def best_insertion(self, vessel, schedule, base_cost, trade):
        """Cheapest feasible way to add ``trade`` to ``schedule``: (marginal cost, schedule) or None."""
        if vessel.capacity(trade.cargo_type) < trade.amount:
            return None
        tasks = schedule.get_simple_schedule()
        points = list(schedule.get_insertion_points())
        if id(vessel) in self.busy:
            points = [p for p in points if p >= 2]  # never in front of the current task
        points = points[-self.MAX_INSERTION_POINTS:]
        candidates = []
        for i, pick_up in enumerate(points):
            for drop_off in points[i:]:
                # Same task order MABLE's add_transportation(trade, pick_up, drop_off) produces.
                route = list(tasks)
                route.insert(pick_up - 1, ("PICK_UP", trade))
                route.insert(drop_off, ("DROP_OFF", trade))
                fuel, active, plausible = self.route_cost(vessel, route, stop_early=True)
                if plausible:
                    candidates.append((self.marginal_cost(vessel, base_cost, (fuel, active)), pick_up, drop_off))
        # verify_schedule is expensive, so only verify the cheapest plausible options, in order.
        candidates.sort(key=lambda c: c[0])
        for cost, pick_up, drop_off in candidates[:self.max_verify]:
            candidate = schedule.copy()
            candidate.add_transportation(trade, pick_up, drop_off)
            if candidate.verify_schedule():
                return cost, candidate
        return None

    # ------------------------------------------------------- cost estimation
    # Kept separate so a teammate's scheduler can reuse or replace it.

    def marginal_cost(self, vessel, before, after):
        """Extra cost of ``after`` over ``before``, both (fuel cost, active time).

        Time spent sailing or handling cargo replaces time the vessel would
        otherwise idle (idle fuel is charged anyway), so that idle fuel is netted off.
        """
        extra_fuel = after[0] - before[0]
        extra_time = after[1] - before[1]
        idle_saved = vessel.get_cost(vessel.get_idle_consumption(extra_time))
        return max(extra_fuel - idle_saved, 0.0)

    def schedule_cost(self, vessel, schedule):
        """(fuel cost, active time) of sailing and cargo handling in ``schedule``."""
        fuel, active, _ = self.route_cost(vessel, schedule.get_simple_schedule())
        return fuel, active

    def route_cost(self, vessel, tasks, stop_early=False):
        """Cost of a task list [("PICK_UP" | "DROP_OFF", trade), ...] for ``vessel``.

        Returns (fuel cost, active time, plausible). ``plausible`` is a cheap
        time-window/capacity check used to skip hopeless options before MABLE's
        exact (and slow) verify_schedule. With ``stop_early``, an implausible
        route returns (0, 0, False) at once; schedule_cost needs the full cost of
        committed schedules, so it leaves this off.
        """
        hq = self.headquarters
        location = vessel.location
        if isinstance(location, OnJourney):
            location = location.destination
        picked = {id(t) for kind, t in tasks if kind == "PICK_UP"}
        # Cargo already on board: trades dropped off here but picked up earlier.
        load = sum(t.amount for kind, t in tasks if kind == "DROP_OFF" and id(t) not in picked)
        capacity = vessel.capacity("Oil")
        clock = hq.current_time
        fuel = 0.0
        active = 0.0
        plausible = True
        for kind, trade in tasks:
            pick = kind == "PICK_UP"
            port = trade.origin_port if pick else trade.destination_port
            travel_time = vessel.get_travel_time(hq.get_network_distance(location, port))
            if load > 0:
                fuel += vessel.get_laden_consumption(travel_time, vessel.speed)
            else:
                fuel += vessel.get_ballast_consumption(travel_time, vessel.speed)
            clock += travel_time
            earliest, latest = (trade.time_window[0:2] if pick else trade.time_window[2:4])
            if earliest is not None and clock < earliest:
                clock = earliest  # wait (idle) until the window opens
            if latest is not None and clock > latest + self.WINDOW_SLACK:
                plausible = False
                if stop_early:
                    return 0.0, 0.0, False
            handling_time = vessel.get_loading_time(trade.cargo_type, trade.amount)
            if pick:
                fuel += vessel.get_loading_consumption(handling_time)
                load += trade.amount
                if load > capacity:
                    plausible = False
                    if stop_early:
                        return 0.0, 0.0, False
            else:
                fuel += vessel.get_unloading_consumption(handling_time)
                load -= trade.amount
            clock += handling_time
            active += travel_time + handling_time
            location = port
        return vessel.get_cost(fuel), active, plausible

    # ------------------------------------------------------------ debug trace
    # Writes TRACE_PATH (JSON) after every auction. Read it with the Agent Lens page.

    @staticmethod
    def _trade_key(trade):
        return f"{trade.origin_port.name}|{trade.destination_port.name}|{trade.amount:.1f}|{trade.time}"

    @staticmethod
    def _port(port):
        return {"name": port.name.rsplit("-", 1)[0], "lat": port.latitude, "lon": port.longitude}

    def _trace_inform(self, trades, proposal, standalone, bids, seconds):
        vessel_of = {id(t): v.name for v, s in proposal.schedules.items() for t in s.get_scheduled_trades()}
        bid_of = {id(b.trade): b.amount for b in bids}
        free = {v.name for v in self.free_vessels()}
        vessels = []
        for v in self.fleet:
            loc = v.location.destination if isinstance(v.location, OnJourney) else v.location
            vessels.append({"name": v.name, "free": v.name in free, "capacity": v.capacity("Oil"),
                            "at": self._port(loc) if hasattr(loc, "latitude") else None})
        rows = []
        for t in trades:
            rows.append({
                "key": self._trade_key(t), "origin": self._port(t.origin_port),
                "destination": self._port(t.destination_port), "amount": t.amount,
                "window": list(t.time_window),
                "joint_cost": proposal.costs.get(t), "standalone_cost": standalone.get(t),
                "bid": bid_of.get(id(t)), "vessel": vessel_of.get(id(t)),
            })
        if not hasattr(self, "_trace"):
            self._trace = {"company": self.name, "margin": self.MARGIN, "auctions": []}
        self._trace["auctions"].append({
            "time": self.headquarters.current_time, "seconds": round(seconds, 3),
            "vessels": vessels, "trades": rows, "won": [], "others": []})

    def _trace_receive(self, contracts, auction_ledger):
        import json
        if not getattr(self, "_trace", None) or not self._trace["auctions"]:
            return
        auction = self._trace["auctions"][-1]
        auction["won"] = [{"key": self._trade_key(c.trade), "payment": c.payment} for c in contracts]
        ledger = getattr(auction_ledger, "ledger", auction_ledger) or {}
        for company, company_contracts in ledger.items():
            name = getattr(company, "name", company)
            if name == self.name:
                continue
            auction["others"] += [{"company": name, "key": self._trade_key(c.trade), "payment": c.payment}
                                  for c in company_contracts]
        with open(self.TRACE_PATH, "w") as f:
            json.dump(self._trace, f)
