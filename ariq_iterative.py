"""
Company19, the Group 19 trading agent for the COMP6203 MABLE coursework.

Bidding
-------
Each auction is a reverse second-price sealed-bid auction. The lowest bid wins,
and the winner is paid the second-lowest bid. A sole bidder is paid its own bid.

    cost = win_rate * joint_cost + (1 - win_rate) * max(joint_cost, standalone_cost)
    bid  = cost * (1 + MARGIN + QUIET_BONUS * quiet)

joint_cost is the extra fuel a trade adds to the cheapest vessel's schedule in the
plan for this auction. standalone_cost is the same for the trade on its own. Both
subtract the idle fuel the vessel burns anyway. quiet is the smoothed share of our
wins that had no rival bid. Trades no vessel can deliver in time get no bid.

Scheduling
----------
Greedy cheapest insertion. Each step inserts the (trade, vessel, position) with the
lowest marginal cost, if MABLE's verify_schedule accepts the result. The same routine
picks the bid set in inform and schedules the won trades in receive. Only vessels
with an empty schedule take new trades. See free_vessels for why.

The insertion approach follows the AAMAS'25 winning report (Mai et al., Delft).
The code is our own.
"""
import random
import time

from loguru import logger

from mable.cargo_bidding import TradingCompany
from mable.simulation_space.universe import OnJourney
from mable.transport_operation import Bid, ScheduleProposal


class Company19(TradingCompany):
    # Markup on cost. 10% beat 5%, 20%, 40% and 100% in tools/bench.py.
    MARGIN = 0.1
    # Extra markup when we often win with no rival bid, since we are then paid our own bid.
    QUIET_BONUS = 0.3
    # Weight on the previous value when smoothing quiet between auctions.
    QUIET_MEMORY = 0.7
    # Insertion points tried per schedule, counted from the end. Keeps long schedules fast.
    MAX_INSERTION_POINTS = 8
    # Number of iterations for the greedy scheduling function.
    ITERATIONS = 1000
    # Planning time in seconds. MABLE stops a call after 60 s.
    TIME_BUDGET = 40
    STANDALONE_BUDGET = 10
    RECEIVE_BUDGET = 50
    # Hours a route may run past a window in the quick check before verify_schedule.
    WINDOW_SLACK = 1.0
    # Options per (trade, vessel) checked with verify_schedule, cheapest first.
    MAX_VERIFY = 3
    max_verify = MAX_VERIFY  # receive sets None to check every option when a won trade does not fit
    # File for a per-auction trace of bids and results, read by tools/agent-lens.html. None in the tournament.
    TRACE_PATH = None

    def inform(self, trades, *args, **kwargs):
        start = time.monotonic()
        if not hasattr(self, "bids_made"):
            self.bids_made = 0
            self.bids_won = 0
            self.quiet = 0.0
        win_rate = self.bids_won / self.bids_made if self.bids_made else 0.0
        proposal = self.iterative_propose_schedules(trades, deadline=start + self.TIME_BUDGET)
        self.last_plan = proposal.schedules
        bids = []
        standalone = {}
        self.last_bids = {}   # trade key -> (cost, bid)
        for trade in proposal.scheduled_trades:
            cost = proposal.costs[trade]
            # The joint cost can be low because the trade shares a route with another
            # trade we may lose. Trust it in proportion to how often we win.
            if time.monotonic() - start < self.TIME_BUDGET + self.STANDALONE_BUDGET:
                standalone[trade] = self.standalone_cost(trade)
                cost = win_rate * cost + (1 - win_rate) * max(cost, standalone[trade])
            amount = cost * (1 + self.MARGIN + self.QUIET_BONUS * self.quiet)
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
        half_deadline = time.monotonic() + self.RECEIVE_BUDGET / 2
        proposal = self.iterative_propose_schedules(won, deadline=half_deadline)
        missed = [t for t in won if t not in proposal.scheduled_trades]
        if missed:
            # Every undelivered contract is fined. Retry, checking every insertion option.
            self.max_verify = None
            retry = self.propose_schedules(won, deadline=deadline)
            self.max_verify = self.MAX_VERIFY
            if len(retry.scheduled_trades) > len(proposal.scheduled_trades):
                proposal = retry
                missed = [t for t in won if t not in proposal.scheduled_trades]
        if missed and getattr(self, "last_plan", None):
            # Planning the won trades in a new order can leave one out. The bid plan
            # held all of them, and removing the lost trades from it keeps it feasible.
            replay, replayed = self.replay_plan(self.last_plan, won)
            if len(replayed) > len(proposal.scheduled_trades):
                proposal = ScheduleProposal(replay, replayed, {})
                missed = [t for t in won if t not in proposal.scheduled_trades]
        if missed:
            logger.warning(f"Company19 could not schedule {len(missed)} won trade(s): {missed}")
        self.apply_schedules(proposal.schedules)

    def learn_from_auction(self, contracts, auction_ledger):
        """Count our wins and update quiet, the share of wins where we were paid our own bid."""
        if not hasattr(self, "bids_made"):
            return
        self.bids_won += len(contracts)
        if not contracts:
            return
        sole = sum(1 for c in contracts
                   if abs(c.payment - self.last_bids.get(self._trade_key(c.trade), (0, -1))[1]) < 1e-6)
        self.quiet = self.QUIET_MEMORY * self.quiet + (1 - self.QUIET_MEMORY) * sole / len(contracts)

    def replay_plan(self, plan, won):
        """Rebuild the bid plan with only the won trades, keeping its task order.

        Returns (schedules, scheduled trades). A vessel whose rebuilt schedule fails
        verify_schedule is dropped.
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

    def iterative_propose_schedules(self, trades, deadline=None):
        """Iteratively proposes schedules and chooses the cheapest produced schedule."""
        best_proposal = None
        best_cost = None
        trades_local = trades.copy()
        for i in range(self.ITERATIONS):
            proposal = self.propose_schedules(trades_local, deadline)
            total_cost = sum(proposal.costs.values())
            if best_cost is None or total_cost < best_cost:
                best_proposal = proposal
                best_cost = total_cost
            if deadline is not None and time.monotonic() >= deadline:
                return best_proposal
            random.shuffle(trades_local)
        return best_proposal

    def propose_schedules(self, trades, deadline=None):
        """Insert trades into the free vessels' schedules, cheapest first.

        Returns what is planned so far once deadline, a time.monotonic() value, passes.
        """
        schedules = {}   # vessel -> schedule with the trades inserted so far
        base = {}        # vessel -> (fuel cost, active time) of that schedule
        options = {}     # (trade, vessel) -> (marginal cost, new schedule), or None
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
                break
            cost, trade, vessel, schedule = best
            schedules[vessel] = schedule
            costs[trade] = cost
            scheduled.append(trade)
            remaining.remove(trade)
            refresh(vessel)  # only this vessel's options changed
        return ScheduleProposal(schedules, scheduled, costs)

    def free_vessels(self):
        """Vessels with an empty schedule.

        Giving a busy vessel a new schedule can corrupt MABLE's event queue. We saw
        a 59.8 h leg charged 15,214 fuel, against 700 to 2,700 for a normal leg, and
        vessels that stop for the rest of the game. docs/notes/bidding.md has details.
        """
        return [v for v in self.fleet if len(v.schedule) == 0]

    def standalone_cost(self, trade):
        """Marginal cost of the trade on its own, on the cheapest free vessel."""
        options = [self.best_insertion(v, v.schedule, self.schedule_cost(v, v.schedule), trade)
                   for v in self.free_vessels()]
        return min((o[0] for o in options if o is not None), default=0.0)

    def best_insertion(self, vessel, schedule, base_cost, trade):
        """Cheapest feasible way to add the trade to schedule, as (marginal cost, schedule), or None."""
        if vessel.capacity(trade.cargo_type) < trade.amount:
            return None
        tasks = schedule.get_simple_schedule()
        points = list(schedule.get_insertion_points())[-self.MAX_INSERTION_POINTS:]
        candidates = []
        for i, pick_up in enumerate(points):
            for drop_off in points[i:]:
                # The same task order MABLE's add_transportation(trade, pick_up, drop_off) builds.
                route = list(tasks)
                route.insert(pick_up - 1, ("PICK_UP", trade))
                route.insert(drop_off, ("DROP_OFF", trade))
                fuel, active, plausible = self.route_cost(vessel, route, stop_early=True)
                if plausible:
                    candidates.append((self.marginal_cost(vessel, base_cost, (fuel, active)), pick_up, drop_off))
        # verify_schedule takes about 3 ms, so check only the cheapest options.
        candidates.sort(key=lambda c: c[0])
        for cost, pick_up, drop_off in candidates[:self.max_verify]:
            candidate = schedule.copy()
            candidate.add_transportation(trade, pick_up, drop_off)
            if candidate.verify_schedule():
                return cost, candidate
        return None

    def marginal_cost(self, vessel, before, after):
        """Extra cost of after over before, both (fuel cost, active time).

        MABLE charges idle fuel for every hour a vessel is not working. Hours spent on
        the new work no longer cost idle fuel, so that fuel is subtracted.
        """
        extra_fuel = after[0] - before[0]
        extra_time = after[1] - before[1]
        idle_saved = vessel.get_cost(vessel.get_idle_consumption(extra_time))
        return max(extra_fuel - idle_saved, 0.0)

    def schedule_cost(self, vessel, schedule):
        """Fuel cost and active time of sailing and cargo handling in the schedule."""
        fuel, active, _ = self.route_cost(vessel, schedule.get_simple_schedule())
        return fuel, active

    def route_cost(self, vessel, tasks, stop_early=False):
        """Cost of a task list [("PICK_UP" or "DROP_OFF", trade), ...] for the vessel.

        Returns (fuel cost, active time, plausible). plausible is a quick check of time
        windows and capacity that skips options before the slow verify_schedule. With
        stop_early, a route that fails the check returns (0, 0, False) straight away.
        schedule_cost leaves it off because it needs the full cost.
        """
        hq = self.headquarters
        location = vessel.location
        if isinstance(location, OnJourney):
            location = location.destination
        picked = {id(t) for kind, t in tasks if kind == "PICK_UP"}
        # Cargo already on board belongs to trades with a drop-off but no pick-up in tasks.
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
                clock = earliest  # wait for the window to open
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

    # Trace output for TRACE_PATH, written after every auction.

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
