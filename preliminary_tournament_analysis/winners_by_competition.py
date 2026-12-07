# Creates a table summary of each competition result and outputs it to a file (in theory could be applied to any file/folder containing metrics_competition files)
# Tables have the following columns: ["Company", "Ranking", "Income", "Vessels", "Won Trades", "Total Revenue", "Total Costs", "Penalties"]
# Averages over all competitions are added at the bottom of each file

import json
from pathlib import Path
from tabulate import tabulate

# The only variables you should need to change
# MASS = True runs on all files in DIRPATH with a name fitting metrics_competition*.json, MASS = False runs on just FILEPATH
MASS = True
DIRPATH = Path(__file__).parent / "prelim_tournament"
FILEPATH = Path(__file__).parent / "prelim_tournament" / "t20" / "BalancedFleet_s0_o0" / "metrics_competition_140677485895488_2026-11-30-14-41-54.json"
OUTPUT_PATH = Path(__file__).parent / "output.txt"

def get_companies():
    return list(file["company_names"].items())

def get_vessel_count(company):
    all_vessels = file["vessel_metrics"]
    count = 0
    for vessel in all_vessels.keys():
        if vessel.startswith(f"({company},"):
            count += 1
    return count

def get_total_cost(company):
    return file["company_metrics"][company]["fuel_cost"]

def get_total_trades_and_revenue(company):
    outcomes = file["global_metrics"]["auction_outcomes"]
    trade_count = 0
    total_revenue = 0
    for period_outcomes in outcomes:
        won_trades = period_outcomes[company]
        trade_count += len(won_trades)
        total_revenue += sum([trade["payment"] for trade in won_trades])
    return trade_count, total_revenue

def get_penalty(company):
    return file["global_metrics"]["penalty"][company]

def get_main_data():
    """Creates a list suitable for tabulate() with the following headings:\n
    ["Company", "Ranking", "Income", "Vessels", "Won Trades", "Total Revenue", "Total Costs", "Penalties"]"""
    headers = ["Company", "Ranking", "Income", "Vessels", "Won Trades", "Total Revenue", "Total Costs", "Penalties"]
    company_data = []
    for company, name in get_companies():
        vessel_count = get_vessel_count(company)
        cost = get_total_cost(company)
        trade_count, revenue = get_total_trades_and_revenue(company)
        penalties = get_penalty(company)
        income = revenue - cost - penalties
        company_data.append([name, income, vessel_count, trade_count, revenue, cost, penalties])

    sorted_data = sorted(company_data, key=lambda x: x[1], reverse=True)
    for i in range(len(company_data)):
        ranked_company = sorted_data[i][0]
        ranking = i + 1
        for row in company_data:
            if row[0] == ranked_company:
                row.insert(1, ranking)
    try:
        company_data.sort(key=lambda x: int(x[0][7:]))
    except:
        print("Company names were unexpected")

    return company_data, headers

if not MASS:
    with open(FILEPATH, "r") as f:
        file = json.loads(f.read())
    company_data, headers = get_main_data()
    with open(OUTPUT_PATH, "w") as f:
        f.write(tabulate(company_data, headers=headers))
else:
    all_data = []
    files = DIRPATH.rglob("metrics_competition*.json")
    with open(OUTPUT_PATH, "w") as f:
        f.write("") # Clears previous data
    for filepath in sorted(list(files)):
        with open(filepath, "r") as f:
            file = json.loads(f.read()) # Somewhat bad practice global variable
        company_data, headers = get_main_data()
        all_data.append(company_data)
        with open(OUTPUT_PATH, "a") as f:
            f.write(f"Competition: {filepath.parent.name}\n")
            f.write(f"{tabulate(company_data, headers=headers)}\n\n")

    # Averages over all runs
    totals = {} # {company: all header columns including company}
    headers = ["Company", "Ranking", "Income", "Vessels", "Won Trades", "Total Revenue", "Total Costs", "Penalties", "Participations"]
    for run in all_data:
        for row in run: # row is of type [all header columns excluding participations]
            company = row[0]
            if company in totals.keys():
                totals[company] = [company] + [totals[company][i] + row[i] for i in range(1, len(row))] + [totals[company][-1] + 1]
            else:
                totals[company] = row
                totals[company].append(1)

    averages = []
    for company in totals.keys():
        total_row = totals[company]
        participations = total_row[-1]
        average_row = [company] + [total_row[i] / participations for i in range(1, len(total_row) - 1)] + [participations]
        averages.append(average_row)

    with open(OUTPUT_PATH, "a") as f:
        f.write(f"Overall averages:\n")
        f.write(f"{tabulate(averages, headers=headers)}")

print("Program finished")