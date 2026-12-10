import os
import math
import inspect
import random
import traceback
import time
import csv

from mable.cargo_bidding import TradingCompany
from mable.examples import environment, fleets
from mable.transport_operation import ScheduleProposal, Bid


class ALNS(TradingCompany):
    
    # Could be overriden but isn't necessary at this time
    def pre_inform(self, trades, time):
        pass

    def inform(self, trades, *args, **kwargs):
        t0 = time.perf_counter()

        proposal = self.propose_schedules(trades)
        self._estimates = getattr(self, "_estimates", {})
        self._n_bids = getattr(self, "_n_bids", 0)
        bids = []

        for trade in proposal.scheduled_trades:
            cost = proposal.costs.get(trade, 0)
            self._estimates[trade] = cost
            self._n_bids += 1
            print(f"[bid] {trade}: estimate {cost:.2f}")
            bids.append(Bid(amount=cost * 1.1, trade=trade))

        print(f"[inform] total={time.perf_counter() - t0:.2f}s trades_in={len(trades)}")
        return bids
    
    # Used to create possible schedules
    # Pre-scheduling part
    def propose_schedules(self, trades):
        schedules = {}
        costs = {}
        scheduled_trades = []

        for current_trade in trades:
            result = self.find_lowest_cost_schedule(current_trade, schedules)
            if result is None:
                continue
            
            vessel, schedule, cost = result
            old_schedule = schedules.get(vessel, vessel.schedule)

            schedules[vessel] = schedule

            delta = self.schedule_cost(vessel, schedule) - self.schedule_cost(vessel, old_schedule)

            costs[current_trade] = cost
            scheduled_trades.append(current_trade)

        schedules = self.alns(schedules)
        
        return ScheduleProposal(schedules, scheduled_trades, costs)

    def alns(self, schedules, max_iter=200, cooling=0.98):
        t_start = time.perf_counter()

        current = {v: schedules.get(v, v.schedule) for v in self._fleet}
        target = self.n_new(current)
        if target == 0:
            return current

        BIG = 1e6  # penalty per trade lost
        score = lambda s: self.solution_cost(s) + BIG * (target - self.n_new(s))

        best, cur_score = current, score(current)
        best_score = cur_score
        T = max(0.05 * cur_score, 1.0)

        greedy_score = score(current)

        for _ in range(max_iter):
            q = random.randint(1, min(3, target))
            partial, removed = self.random_removal(current, q)
            candidate = self.greedy_repair(partial, removed)
            cand_score = score(candidate)

            delta = cand_score - cur_score
            if delta < 0 or random.random() < math.exp(-delta / T):
                current, cur_score = candidate, cand_score
                if cur_score < best_score:
                    best, best_score = current, cur_score
            T *= cooling

        print(f"[alns] greedy={greedy_score:.2f} alns={best_score:.2f} "
              f"gain={greedy_score - best_score:.2f}")

        elapsed = time.perf_counter() - t_start
        self.log_timing(vessels=len(self._fleet), trades=target, iters=max_iter,
                seconds=round(elapsed, 3), greedy=round(greedy_score, 2),
                alns=round(best_score, 2))
        
        return best

    def n_new(self, sol):
        return sum(len(set(s.get_scheduled_trades()) - set(v.schedule.get_scheduled_trades()))
                   for v, s in sol.items())

    def best_insertion(self, vessel, schedule, trade):
        old_cost = self.schedule_cost(vessel, schedule)
        points = schedule.get_insertion_points()
        best = None
        lowest = math.inf

        for k in range(len(points)):
            for idx_drop in points[k:]:
                candidate = schedule.copy()
                candidate.add_transportation(trade, points[k], idx_drop)
                if not candidate.verify_schedule():
                    continue
                delta = self.schedule_cost(vessel, candidate) - old_cost
                if delta < lowest:
                    lowest, best = delta, candidate
        return None if best is None else (best, lowest)

    # Finds and returns a vessel, schedule and cost for a given trade which has the lowest schedule cost
    def find_lowest_cost_schedule(self, current_trade, schedules):
        lowest = math.inf
        best = None

        for vessel in self._fleet:
            current = schedules.get(vessel, vessel.schedule)
            result = self.best_insertion(vessel, current, current_trade)

            if result and result[1] < lowest:
                best, lowest = (vessel, result[0], result[1]), result[1]

        return best

    # Returns the cost of an entire schedule
    def schedule_cost(self, vessel, schedule):
        stops = schedule.get_simple_schedule()
        pos = vessel.location
        total, active_time = 0.0, 0.0
        onboard = 0

        for kind, trade in stops:
            target = trade.origin_port if kind == 'PICK_UP' else trade.destination_port

            if pos != target:
                distance = self.headquarters.get_network_distance(pos, target)
                t = vessel.get_travel_time(distance)
                if onboard > 0:
                    total += vessel.get_laden_consumption(t, vessel.speed)
                else:
                    total += vessel.get_ballast_consumption(t, vessel.speed)
                
                active_time += t

            load_time = vessel.get_loading_time(trade.cargo_type, trade.amount)
            if kind == 'PICK_UP':
                total += vessel.get_loading_consumption(load_time)
                onboard += 1
            else:
                total += vessel.get_unloading_consumption(load_time)
                onboard -= 1

            active_time += load_time
            pos = target

        return total # - vessel.get_idle_consumption(active_time)

    def solution_cost(self, solution):
        return sum(self.schedule_cost(v, s) for v, s in solution.items())

    # Calculates the cost of a vessel to carry out a specified trade given its current schedule
    def calculate_marginal_cost(self, vessel, schedule, trade):
        start_port = self.get_last_port(vessel, schedule)

        # Ballast leg
        if start_port == trade.origin_port:
            ballast_cost = 0
        else:
            ballast_distance = self.headquarters.get_network_distance(start_port, trade.origin_port)
            ballast_time = vessel.get_travel_time(ballast_distance)
            ballast_cost = vessel.get_ballast_consumption(ballast_time, vessel.speed)

        # Loading and unloading
        loading_time = vessel.get_loading_time(trade.cargo_type, trade.amount)
        loading_costs = vessel.get_loading_consumption(loading_time)
        unloading_costs = vessel.get_unloading_consumption(loading_time)

        # Travelling
        travel_distance = self.headquarters.get_network_distance(trade.origin_port, trade.destination_port)
        travel_time = vessel.get_travel_time(travel_distance)
        travel_cost = vessel.get_laden_consumption(travel_time, vessel.speed)
        cost = ballast_cost + loading_costs + unloading_costs + travel_cost
        
        return cost

    def remove_trade(self, vessel, schedule, trade):
        committed = set(vessel.schedule.get_scheduled_trades())
        kept = [t for kind, t in schedule.get_simple_schedule()
                if kind == 'PICK_UP' and t != trade and t not in committed]
        rebuilt = vessel.schedule.copy()

        for t in kept:
            result = self.best_insertion(vessel, rebuilt, t)
            if result is None:
                return None
            rebuilt = result[0]
        return rebuilt

    def random_removal(self, solution, q):
        partial = dict(solution)
        assigned = []

        for v, s in solution.items():
            committed = set(v.schedule.get_scheduled_trades())
            assigned += [(v, t) for t in s.get_scheduled_trades() if t not in committed]

        removed = []
        for vessel, trade in random.sample(assigned, min(q, len(assigned))):
            rebuilt = self.remove_trade(vessel, partial[vessel], trade)
            if rebuilt is not None:
                partial[vessel] = rebuilt
                removed.append(trade)

        return partial, removed

    def greedy_repair(self, partial, removed):
        solution = dict(partial)

        for trade in removed:
            result = self.find_lowest_cost_schedule(trade, solution)
            if result is None:
                continue
            vessel, schedule, _ = result
            solution[vessel] = schedule
        return solution

    # Gets the last port of a given schedule
    def get_last_port(self, vessel, schedule):
        stops = schedule.get_simple_schedule()
        if stops:
            kind, trade = stops[-1]
            return trade.destination_port
        return vessel.location


    def receive(self, contracts, auction_ledger=None, *args, **kwargs):
        print(f"[receive] won {len(contracts)} contracts")
        super().receive(contracts, auction_ledger, *args, **kwargs)

    def log_timing(self, **row):
        path = "outputs/timings.csv"
        new = not os.path.exists(path)
        with open(path, "a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=row.keys())
            if new:
                w.writeheader()
            w.writerow(row)



def make_fleet(size):
    fleet = []
    while len(fleet) < size:
        fleet += fleets.example_fleet_1()
    return fleet[:size]

if __name__ == '__main__':
    os.makedirs("outputs", exist_ok=True)
    # print(inspect.getsource(TradingCompany.inform))

    specifications_builder = environment.get_specification_builder(
            environment_files_path=".",
            trades_per_occurrence=15,
            num_auctions=12,
        )

    fleet = make_fleet(9)
    specifications_builder.add_company(ALNS.Data(ALNS, fleet, "ALNS"))
    sim = environment.generate_simulation(specifications_builder, output_directory="outputs")
    sim.run()