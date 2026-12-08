from mable.examples import environment, fleets
from group19 import Company19

if __name__ == '__main__':
    specifications_builder = environment.get_specification_builder(environment_files_path=".")
    fleet = fleets.example_fleet_1()
    specifications_builder.add_company(Company19.Data(Company19, fleet, "Group 19"))
    sim = environment.generate_simulation(specifications_builder)
    sim.run()
