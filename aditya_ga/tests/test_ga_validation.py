import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aditya_ga.genetic_algorithm_economic import GeneticAlgorithm


# Valid configuration
ga = GeneticAlgorithm(
    population_size=20,
    generations=20,
    mutation_rate=0.1,
    elite_size=2
)

print("Valid configuration:", "PASSED")


# Invalid configurations
invalid_configs = [
    {"population_size": 1},
    {"generations": 0},
    {"mutation_rate": -0.1},
    {"mutation_rate": 1.1},
    {"elite_size": 21, "population_size": 20},
]

for config in invalid_configs:
    try:
        GeneticAlgorithm(**config)
        print("FAILED:", config)

    except ValueError:
        print("PASSED:", config)