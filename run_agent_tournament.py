import itertools, csv, os, glob, subprocess, random
from mable.cargo_bidding import TradingCompany
from mable.examples import environment, fleets, companies
from mable.transport_operation import Bid
from group19 import Company19
from ariq import Ariq
from ALNS import ALNS
from greedy_even_count_dynamic import CompanyGreed

# Reserve is a reserve price agent (bids 10000 on everything)
class Reserve(TradingCompany):
    def inform(self, trades, *args, **kwargs):
        return [Bid(amount=10000, trade=t) for t in trades]

    def receive(self, contracts, auction_ledger=None, *args, **kwargs):
        pass

NUM_AUCTIONS = 12
TRADE_COUNTS = [4, 8]
FLEET_SIZE = 6

# Fleet sizes
SMALL = (FLEET_SIZE, 0, 0)
MEDIUM = (0, FLEET_SIZE, 0)
LARGE = (0, 0, FLEET_SIZE)
BALANCED = (FLEET_SIZE // 3, FLEET_SIZE // 3, FLEET_SIZE // 3)

def build_fleet(mix):
    """ Builds a fresh fleet from a (s, m, l) tuple """
    s, m, l = mix
    return fleets.mixed_fleet(num_aframax=s, num_suezmax=m, num_vlcc=l)

# Each scenario takes the number of companies (n) and returns a list of n fleet mixes
SCENARIOS = {
    "BalancedFleet": lambda n: [BALANCED] * n,
    "SmallVesselsFleet": lambda n: [SMALL] * n,
    "MediumVesselsFleet": lambda n: [MEDIUM] * n,
    "LargeVesselsFleet": lambda n: [LARGE] * n,
    "HalfSmallHalfBig": lambda n: [LARGE] * (n // 2) + [SMALL] * (n - n // 2),
    "OneBig": lambda n: [LARGE] + [SMALL] * (n - 1),
    "OneSmall": lambda n: [SMALL] + [LARGE] * (n - 1),
}

def run_scenario(agent_classes, scenario_name, trades, order, out_root):
    """ 
        Runs one scenario.
        'order' is the list of agent indices, which decides who gets which fleet.
    """

    mixes = SCENARIOS[scenario_name](len(agent_classes))
    out_dir = os.path.join(out_root, f"{scenario_name}_{trades}trades_{'-'.join(map(str, order))}")
    os.makedirs(out_dir, exist_ok=True)

    spec = environment.get_specification_builder(
        environment_files_path=".",
        trades_per_occurrence=trades,
        num_auctions=NUM_AUCTIONS,
    )

    assignment = []
    for agent_idx, mix in zip(order, mixes):
        cls = agent_classes[agent_idx]
        name = f"{cls.__name__} {agent_idx}"
        spec.add_company(cls.Data(cls, build_fleet(mix), name))
        assignment.append(f"{name}={mix}")

    sim = environment.generate_simulation(spec, output_directory=out_dir, global_agent_timeout=60)
    sim.run()
    write_overview(out_dir)

    return {
        "run": out_dir, "scenario": scenario_name, "trades": trades,
        "n_companies": len(agent_classes), "fleet_assignment": ";".join(assignment)
    }


def write_overview(out_dir):
    """ Writes the overview (cost, penalty, revenue) to a txt file next to each JSON """
    for json_path in glob.glob(os.path.join(out_dir, "*.json")):
        txt_path = os.path.splitext(json_path)[0] + "_overview.txt"
        result = subprocess.run(
            ["mable", "overview", json_path],
            capture_output=True, text=True,
        )
        with open (txt_path, "w", encoding="utf-8") as f:
            f.write(result.stdout)
            if result.returncode != 0:
                f.write("\n--- ERROR ---\n" + result.stderr)

def test_agents(agent_classes, out_root="test_outputs", rotate_special=True):
    """
        Tests the given agent classes against each other in every scenario and trade count.

        rotate_special: for the asymmetric scenarios (OneBig, OneSmall, HalfSmallHalfBig),
        repeat the run with each agent taking the "special" role so no agent is favoured
        by its position. Set False for a single run scenario.
    """

    os.makedirs(out_root, exist_ok=True)
    n = len(agent_classes)
    rows = []

    for scenario_name in SCENARIOS:
        symmetric = scenario_name in ("BalancedFleet", "SmallVesselsFleet", "MediumVesselsFleet", "LargeVesselsFleet")
        if symmetric or not rotate_special:
            orders = [list(range(n))]
        else:
            orders = [[(i + shift) % n for i in range(n)] for shift in range(n)]

        for trades in TRADE_COUNTS:
            for order in orders:
                try:
                    rows.append(run_scenario(agent_classes, scenario_name, trades, order, out_root))
                except Exception as e:
                    rows.append({"run": f"{scenario_name}_{trades}", "scenario": scenario_name,
                                 "trades": trades, "error": repr(e)})

    keys = sorted({k for r in rows for k in r})
    with open(os.path.join(out_root, "scenarios.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
    return rows
    

if __name__ == "__main__":
    test_agents([Ariq, ALNS, CompanyGreed, Reserve])