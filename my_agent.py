from mable.cargo_bidding import TradingCompany
from mable.transport_operation import Bid
from mable.simulation_space.universe import OnJourney


class Company19(TradingCompany):

    MARGIN = 0.4

    def inform(self, trades, *args, **kwargs):
        _, fitted = self.plan(trades)
        bids = [Bid(amount=self.trade_cost(t) * (1 + self.MARGIN), trade=t) for t in fitted]
        print(f"month: {len(trades)} offered, bidding on {len(bids)}")
        return bids

    def receive(self, contracts, auction_ledger=None, *args, **kwargs):
        schedules, _ = self.plan([c.trade for c in contracts])
        self.apply_schedules(schedules)

    def plan(self, trades):
        schedules, fitted = {}, []
        for trade in trades:
            for vessel in self.fleet:
                schedule = schedules.get(vessel, vessel.schedule).copy()
                schedule.add_transportation(trade)
                if schedule.verify_schedule():
                    self.route_cost(vessel, schedule)
                    schedules[vessel] = schedule
                    fitted.append(trade)
                    break
        return schedules, fitted

    def trade_cost(self, trade):
        hq = self.headquarters
        best = None
        for vessel in self.fleet:
            to_pickup = hq.get_network_distance(vessel.location, trade.origin_port)
            laden = hq.get_network_distance(trade.origin_port, trade.destination_port)
            t_empty = vessel.get_travel_time(to_pickup)
            t_full = vessel.get_travel_time(laden)
            t_load = vessel.get_loading_time(trade.cargo_type, trade.amount)
            fuel = (vessel.get_ballast_consumption(t_empty, vessel.speed)
                    + vessel.get_laden_consumption(t_full, vessel.speed)
                    + vessel.get_loading_consumption(t_load)
                    + vessel.get_unloading_consumption(t_load))
            cost = vessel.get_cost(fuel)
            if best is None or cost < best:
                best = cost
        return best

    def route_cost(self, vessel, schedule):
        stops = schedule.get_simple_schedule()
        hq = self.headquarters
        here = vessel.location
        if isinstance(here, OnJourney):
            here = here.destination
        print(f"-------------")
        print(f"  starts at {here.name}")
        print(f"{vessel.name} route: {len(stops)} stops")

        for kind, trade in stops:
            if kind == "PICK_UP":
                port = trade.origin_port
            else: 
                port = trade.destination_port 
            print(f"{kind} at {port.name}")
            distance = hq.get_network_distance(here, port)
            travel_time = vessel.get_travel_time(distance)
            here = port
            print(f"    {distance:.0f} away, {travel_time:.0f} hours")

        return 0
