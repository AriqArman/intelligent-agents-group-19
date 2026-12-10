
import random


class GeneticAlgorithm:
    """Optimise trade ordering and vessel assignments."""

    def __init__(
        self,
        population_size=50,
        generations=100,
        mutation_rate=0.1,
        elite_size=2,
        random_seed=42
    ):
        # Validate GA parameters
        if population_size < 2:
            raise ValueError("Population size must be at least 2.")

        if generations < 1:
            raise ValueError("Generations must be at least 1.")

        if not 0 <= mutation_rate <= 1:
            raise ValueError("Mutation rate must be between 0 and 1.")

        if not 0 <= elite_size <= population_size:
            raise ValueError(
                "Elite size must be between 0 and population size."
            )

        # Store GA parameters
        self.population_size = population_size
        self.generations = generations
        self.mutation_rate = mutation_rate
        self.elite_size = elite_size

        self.random = random.Random(random_seed)

    def estimate_schedule_cost(self, schedule, vessel):
        """Estimate the complete fuel and monetary cost of a schedule."""

        current_port = vessel.location
        current_time = schedule._time_schedule_head
        cargo_onboard = {
    cargo_type: vessel.current_load(cargo_type)
    for cargo_type in vessel.loadable_cargo_types()
}

        total_fuel = 0

        for event_type, trade in schedule.get_simple_schedule():

            if event_type == "PICK_UP":
                next_port = trade.origin_port
                earliest_event = trade.earliest_pickup_clean
            else:
                next_port = trade.destination_port
                earliest_event = trade.earliest_drop_off_clean

            distance = schedule._engine.world.network.get_distance(
                current_port,
                next_port
            )

            travel_time = vessel.get_travel_time(distance)

            if sum(cargo_onboard.values()) > 1e-9:
                fuel = vessel.get_laden_consumption(
                    travel_time, vessel.speed
                )
            else:
                fuel = vessel.get_ballast_consumption(
                    travel_time, vessel.speed
                )

            total_fuel += fuel
            current_time += travel_time

            waiting_time = max(earliest_event - current_time, 0)

            idle_fuel = vessel.get_idle_consumption(waiting_time)
            total_fuel += idle_fuel
            current_time += waiting_time

            transfer_time = vessel.get_loading_time(
                trade.cargo_type,
                trade.amount
            )

            if event_type == "PICK_UP":
                total_fuel += vessel.get_loading_consumption(
                    transfer_time
                )

                cargo_onboard[trade.cargo_type] = (
                    cargo_onboard.get(trade.cargo_type, 0)
                     + trade.amount
                )

            else:
                total_fuel += vessel.get_unloading_consumption(
                    transfer_time
                )

                cargo_onboard[trade.cargo_type] = (
                    cargo_onboard.get(trade.cargo_type, 0)
                    - trade.amount
                )

            current_time += transfer_time
            current_port = next_port

        monetary_cost = vessel.get_cost(total_fuel)

        return monetary_cost

    def create_chromosome(self, number_of_trades):
        """Create one random ordering of trade indices."""

        chromosome = list(range(number_of_trades))
        self.random.shuffle(chromosome)

        return chromosome

    def create_population(self, number_of_trades):
        """Generate the initial population."""

        return [
            self.create_chromosome(number_of_trades)
            for _ in range(self.population_size)
        ]

    def decode_chromosome(self, chromosome, trades, vessels):
        """Convert a trade ordering into feasible vessel schedules."""

        schedules = {}
        scheduled_trades = []
        unassigned_trades = []

        for trade_index in chromosome:
            trade = trades[trade_index]

            best_vessel = None
            best_schedule = None
            best_completion_time = float("inf")

            for vessel in vessels:
                current_schedule = schedules.get(
                    vessel, vessel.schedule
                )

                candidate_schedule = current_schedule.copy()
                candidate_schedule.add_transportation(trade)

                if candidate_schedule.verify_schedule():
                    completion = candidate_schedule.completion_time()

                    if completion < best_completion_time:
                        best_completion_time = completion
                        best_vessel = vessel
                        best_schedule = candidate_schedule

            if best_vessel is not None:
                schedules[best_vessel] = best_schedule
                scheduled_trades.append(trade)
            else:
                unassigned_trades.append(trade)

        return schedules, scheduled_trades, unassigned_trades

    def evaluate_fitness(self, schedules, scheduled_trades, unassigned_trades):
        """Evaluate solutions using scheduled trades and operating costs."""

        scheduled_count = len(scheduled_trades)

        total_operating_cost = sum(
            self.estimate_schedule_cost(schedule, vessel)
            for vessel, schedule in schedules.items()
        )

        total_completion_time = sum(
            schedule.completion_time()
            for schedule in schedules.values()
        )

        fitness = (
            scheduled_count,
            -total_operating_cost,
            -total_completion_time
        )

        return fitness

    def select_parent(self, population, fitness_scores, tournament_size=3):
        """Select a parent using tournament selection."""

        participants = self.random.sample(
            range(len(population)),
            min(tournament_size, len(population))
        )

        winner = max(
            participants,
            key=lambda index: fitness_scores[index]
        )

        return population[winner][:]

    def order_crossover(self, parent1, parent2):
        """Create a child using Order Crossover (OX)."""

        size = len(parent1)

        if size != len(parent2):
            raise ValueError("Parents must have equal lengths.")

        if size < 2:
            return parent1[:]

        start, end = sorted(
            self.random.sample(range(size), 2)
        )

        child = [None] * size
        child[start:end + 1] = parent1[start:end + 1]

        remaining = [
            gene for gene in parent2
            if gene not in child
        ]

        positions = (
            list(range(end + 1, size))
            + list(range(0, start))
        )

        for position, gene in zip(positions, remaining):
            child[position] = gene

        return child

    def mutate(self, chromosome):
        """Apply swap mutation with a defined mutation probability."""

        mutated_chromosome = chromosome[:]

        if (
            len(mutated_chromosome) >= 2
            and self.random.random() < self.mutation_rate
        ):
            position1, position2 = self.random.sample(
                range(len(mutated_chromosome)), 2
            )

            mutated_chromosome[position1], mutated_chromosome[position2] = (
                mutated_chromosome[position2],
                mutated_chromosome[position1]
            )

        return mutated_chromosome

    def evolve(self, trades, vessels):
        """Run the genetic algorithm and return the best solution."""

        number_of_trades = len(trades)

        if number_of_trades == 0:
            return {}, [], []

        if self.population_size < 1:
            raise ValueError("Population size must be at least 1.")

        if not 0 <= self.elite_size <= self.population_size:
            raise ValueError("Elite size must be between 0 and population size.")

        population = self.create_population(number_of_trades)

        best_chromosome = None
        best_fitness = None

        for generation in range(self.generations):

            evaluated_population = []

            for chromosome in population:
                schedules, scheduled, unassigned = self.decode_chromosome(
                    chromosome, trades, vessels
                )

                fitness = self.evaluate_fitness(
                    schedules, scheduled, unassigned
                )

                evaluated_population.append((fitness, chromosome))

                if best_fitness is None or fitness > best_fitness:
                    best_fitness = fitness
                    best_chromosome = chromosome[:]

            evaluated_population.sort(
                key=lambda item: item[0],
                reverse=True
            )

            ranked_population = [
                chromosome
                for _, chromosome in evaluated_population
            ]

            fitness_scores = [
                fitness
                for fitness, _ in evaluated_population
            ]

            next_population = [
                chromosome[:]
                for chromosome in ranked_population[:self.elite_size]
            ]

            while len(next_population) < self.population_size:

                parent1 = self.select_parent(
                    ranked_population,
                    fitness_scores
                )

                parent2 = self.select_parent(
                    ranked_population,
                    fitness_scores
                )

                child = self.order_crossover(parent1, parent2)
                child = self.mutate(child)

                next_population.append(child)

            population = next_population

        return self.decode_chromosome(
            best_chromosome, trades, vessels
        )
