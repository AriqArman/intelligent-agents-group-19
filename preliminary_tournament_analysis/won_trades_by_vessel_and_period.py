# Shows won trades of each company by period and vessel assigned
# Occasionially counts a trade for multiple vessels (and prints a warning) if both are possible given
# each vessel's route (time and trades assigned to each vessel aren't shown directly in the file)
# Probably not as useful as winners_by_competition.py

import json
from pathlib import Path
from tabulate import tabulate
from typing import Any

# The only lines you need to change if you don't want to go through the code
FILEPATH = Path(__file__).parent / "prelim_tournament" / "t20" / "BalancedFleet_s0_o0" / "metrics_competition_140677485895488_2026-11-30-14-41-54.json"
COMPANIES = ["1", "2"]

with open(FILEPATH) as f:
    file = json.loads(f.read())

def get_vessels(company):
    all_vessels: dict[str, Any] = file["vessel_metrics"]
    count = 0
    for vessel in all_vessels.items():
        if vessel[0].startswith(f"({company},"):
            count += 1
    return list(range(count))

def get_route(company, vessel):
    return file["vessel_metrics"][f"({company}, {vessel})"]["route"]

def get_period_count():
    return len(file["global_metrics"]["auction_outcomes"])

def get_won_trades(company, period):
    outcomes = file["global_metrics"]["auction_outcomes"]
    trades = []
    company_wins = outcomes[int(period)][company]
    for win in company_wins:
        trades.append((win["trade"]["origin_port"]["name"], win["trade"]["destination_port"]["name"]))
    return trades

def trade_in_route(vessel_route, trade_start_end):
    """Checks if the trade is in route (sometimes false positives if a ship happens to go to the same locations)."""
    start_found = False
    end_found = False
    for port in vessel_route:
        if not start_found:
            if port == trade_start_end[0]:
                start_found = True
        elif not end_found:
            if port == trade_start_end[1]:
                end_found = True
                return True
    return False
    

def get_period_trades(company):
    """Gets the likely route region during the period based on the auction outcomes."""
    vessels = get_vessels(company)
    vessel_routes = {} # {vessel: full route}
    for v in vessels:
        vessel_routes[v] = get_route(company, v)

    vessel_period_routes = {} # {vessel: {period: trades won and completed in period}}
    for v in vessels:
        vessel_period_routes[v] = {}
        for p in range(get_period_count()):
            vessel_period_routes[v][p] = []

    for p in range(get_period_count()):
        won_trades = get_won_trades(company, p)
        for w in won_trades:
            winner_found = False
            for v in vessels:
                if trade_in_route(vessel_routes[v], w):
                    if winner_found:
                        print("WARNING: Potential double count")
                    else:
                        vessel_period_routes[v][p].append(w)
                    winner_found = True

    return vessel_period_routes

def display_period_trades(companies: list[str]):
    tabular_data = []
    for company in companies:
        vessel_period_routes = get_period_trades(company)
        for vessel, period_routes in vessel_period_routes.items():
            vessel_row = [f"({company}, {vessel})"] + [len(values) for values in period_routes.values()]
            tabular_data.append(vessel_row)
    tabular_data.sort()
    return tabulate(tabular_data, headers=["(company, vessel)"] + [str(p) for p in range(get_period_count())])

print(display_period_trades(COMPANIES))