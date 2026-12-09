import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mable.examples import environment, fleets, companies
from mable.transportation_scheduling import TimeWindowTrade
from aditya_ga.genetic_algorithm_economic import GeneticAlgorithm


# 1. Create and initialise MABLE
builder = environment.get_specification_builder(
    trades_per_occurrence=2,
    num_auctions=2
)

fleet = fleets.mixed_fleet(
    num_suezmax=2,
    num_aframax=2,
    num_vlcc=2
)

builder.add_company(
    companies.MyArchEnemy.Data(
        companies.MyArchEnemy,
        fleet,
        "GA Multi Trade Test"
    )
)

sim = environment.generate_simulation(builder)
sim._pre_run()

vessels = sim._shipping_companies[0]._fleet
real_trades = sim._shipping.get_trades(0)

# 2. Build ten connected synthetic test routes

chosen_vessel = vessels[0]
current_port = chosen_vessel.location

destinations = []

for trade in real_trades:
    for port in [trade.origin_port, trade.destination_port]:
        if port != current_port and port not in destinations:
            destinations.append(port)

if len(destinations) < 3:
    raise ValueError("Not enough distinct ports for test trades.")

test_trades = []

cargo_amounts = [90000, 120000, 200000]

for i in range(10):
    destination = destinations[i % len(destinations)]

    test_trades.append(
        TimeWindowTrade(
            origin_port=current_port,
            destination_port=destination,
            amount=cargo_amounts[i % len(cargo_amounts)],
            cargo_type=real_trades[0].cargo_type,
            time=0,
            time_window=[0, 20000, 0, 40000]
        )
    )

    current_port = destination

print("\nTEST TRADE GENERATION")
print("Synthetic trades created:", len(test_trades))
print("Distinct destination ports:", len(destinations))

# 3. Check sequential feasibility on the chosen vessel
print("\nINDIVIDUAL SCHEDULE FEASIBILITY")

candidate = chosen_vessel.schedule.copy()

for number, trade in enumerate(test_trades, start=1):
    candidate.add_transportation(trade)
    print(
        f"After trade {number}:",
        candidate.verify_schedule(),
        "| Completion:",
        candidate.completion_time()
    )

# 4. Run the complete GA
ga = GeneticAlgorithm(
    population_size=20,
    generations=20,
    mutation_rate=0.1,
    elite_size=2,
    random_seed=42
)

schedules, scheduled, unassigned = ga.evolve(
    test_trades,
    vessels
)

evolved_fitness = ga.evaluate_fitness(
    schedules,
    scheduled,
    unassigned
)

print("\nEVOLUTIONARY GA FITNESS:", evolved_fitness)

# 5. Report results
print("\nMULTI-TRADE GA RESULTS")
print("Total trades:", len(test_trades))
print("Scheduled:", len(scheduled))
print("Unassigned:", len(unassigned))

for vessel, schedule in schedules.items():

    assigned_trades = schedule.get_scheduled_trades()

    print(
        "\nVessel:", vessel.name,
        "| Assigned trades:", len(assigned_trades),
        "| Completion:", round(schedule.completion_time(), 2),
        "| Feasible:", schedule.verify_schedule()
    )

    for trade in assigned_trades:
        print(
            "   Cargo amount:", trade.amount,
            "| Cargo type:", trade.cargo_type
        )

# 6. Compare GA against random trade orderings

import random

print("\nRANDOM ORDER BASELINE")

random_generator = random.Random(42)

random_results = []

for _ in range(100):

    order = list(range(len(test_trades)))
    random_generator.shuffle(order)

    baseline_schedules, baseline_scheduled, baseline_unassigned = (
        ga.decode_chromosome(
            order,
            test_trades,
            vessels
        )
    )

    fitness = ga.evaluate_fitness(
        baseline_schedules,
        baseline_scheduled,
        baseline_unassigned
    )

    random_results.append(fitness)

best_random_fitness = max(random_results)

average_scheduled = sum(
    fitness[0] for fitness in random_results
) / len(random_results)

print("Random sequences tested:", len(random_results))
print("Average trades scheduled:", round(average_scheduled, 2))
print("Best random fitness:", best_random_fitness)

print("\nGA OPTIMISATION COMPARISON")
print("Evolutionary GA fitness:", evolved_fitness)
print("Best random fitness:", best_random_fitness)

if evolved_fitness > best_random_fitness:
    print("Result: GA OUTPERFORMED THE RANDOM BASELINE")
elif evolved_fitness == best_random_fitness:
    print("Result: GA MATCHED THE RANDOM BASELINE")
else:
    print("Result: GA DID NOT OUTPERFORM THE RANDOM BASELINE")