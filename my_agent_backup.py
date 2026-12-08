from mable.cargo_bidding import TradingCompany
from mable.transport_operation import Bid
from mable.simulation_space.universe import OnJourney

class Company19(TradingCompany):

    MARGIN = .4

    def inform(self, trades, *args, **kwargs):
        _, fitted = self.plan(trades)
        # self.trade_cost(t) * (1 + self.MARGIN)
        print(f"trades = {trades}")
        bids = [Bid(amount=1000, trade=t) for t in fitted]
        print(f"month: {len(trades)} offered, bidding on {len(bids)}")
        return bids
        # no bids

    def receive(self, contracts, auction_ledger=None, *args, **kwargs):
        self.apply_schedules({})
        # nothing to plan
        won = [c.trade for c in contracts]
        schedules, _ = self.plan(won)
        # schedules = {}
        # for trade in won:
        #     for vessel in self.fleet:
        #         schedule = schedules.get(vessel, vessel.schedule).copy()
        #         schedule.add_transportation(trade)
        #         if schedule.verify_schedule():
        #             schedules[vessel] = schedule
        #             break
        #         else:
        #             print(f"could not fit {trade.origin_port.name} -> {trade.destination_port.name}")
        self.apply_schedules(schedules)

    def trade_cost(self, vessel, schedule):
        hq = self.headquarters
        here = vessel.location
        # print(f"here = {here.name if not isinstance(here, OnJourney) else 'at sea'}")
        if isinstance(here, OnJourney):
            here = here.destination
            print(f"here is on journey, using destination {here.name}")

        stops = schedule.get_simple_schedule()
        # print(f"stops = {stops}")
        
        return None


        # best = None
        # for vessel in self.fleet:
        #     to_pickup = hq.get_network_distance(vessel.location, trade.origin_port)
        #     laden = hq.get_network_distance(trade.origin_port, trade.destination_port)
        #     t_empty = vessel.get_travel_time(to_pickup)
        #     t_full = vessel.get_travel_time(laden)
        #     t_load = vessel.get_loading_time(trade.cargo_type, trade.amount)
        #     fuel = (vessel.get_ballast_consumption(t_empty, vessel.speed)
        #             + vessel.get_laden_consumption(t_full, vessel.speed)
        #             + vessel.get_loading_consumption(t_load)
        #             + vessel.get_unloading_consumption(t_load))
        #     cost = vessel.get_cost(fuel)

        #     if best is None or cost < best:
        #         best = cost
        #     return best

    def marginal_cost(self, vessel, before, after):
        """Extra cost of ``after`` over ``before``, both (fuel cost, active time).

        Time spent sailing or handling cargo replaces time the vessel would
        otherwise idle (idle fuel is charged anyway), so that idle fuel is netted off.
        """
        extra_fuel = after[0] - before[0]
        extra_time = after[1] - before[1]
        idle_saved = vessel.get_cost(vessel.get_idle_consumption(extra_time))
        return max(extra_fuel - idle_saved, 0.0)


# Price the extra cost, not the whole trip. Cost = fuel(ship's plan with the trade) − fuel(plan without it).
# A trade that starts where a ship already ends up is nearly free. (marginal_cost in group19.py)


    def plan(self, trades):
        schedules, fitted = {}, []
        for trade in trades:
            for vessel in self.fleet:
                schedule = schedules.get(vessel, vessel.schedule).copy()
                schedule.add_transportation(trade)
                if schedule.verify_schedule():
                    self.trade_cost(vessel, schedule)
                    schedules[vessel] = schedule
                    fitted.append(trade)
                    break
        return schedules, fitted
