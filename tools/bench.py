"""
Bench: plays our bot against stronger opponents over several seeds and reports
average rank and income per bot, like the tournament does.

Line-ups (every company gets the same fleet):
  (--lineup all runs team and markups)
  team     New (ariq_company/group19.py), Old (submitted version), Greedy (George, george_greedy/greedy.py)
  markups  New, and the old bot with a fixed 10%, 40% and 100% markup
  tune     New at 5%, 10% and 20% markup, and New without the win-rate cost blend
  quiet    New, New with QUIET_BONUS=0.9, and the old bot at 10% and 40%
  examples / examples-quiet   New (or New quiet) against MABLE's example rivals

MABLE always uses seed 0 for trade generation; the bench patches it so each seed
gives a different set of trades. Old and Greedy are read from git (OLD_REF,
GREEDY_REF) into tools/.bench_cache, so nothing is copied into the repo.

Usage:  python tools/bench.py [--lineup team|markups|tune|quiet|examples|examples-quiet|all] [--seeds 1 2 3] [--trades 15] [--ships 4] [--jobs 3]
Writes runs/bench.md (table) and runs/bench/<lineup>_s<seed>/result.json.
"""
import argparse
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(REPO, "tools", ".bench_cache")
OLD_REF = "d401c0d:group19.py"  # submitted to the preliminary tournament
GREEDY_REF = "HEAD:george_greedy/"  # the committed copy on the current branch
LINEUPS = {
    "team": ["New", "Old", "Greedy"],
    "markups": ["New", "Old m=0.1", "Old m=0.4", "Old m=1.0"],
    "tune": ["New m=0.05", "New m=0.1", "New m=0.2", "New no-blend"],
    "quiet": ["New", "New quiet", "Old m=0.1", "Old m=0.4"],
    "examples": ["New", "MyArchEnemy", "TheScheduler"],
    "examples-quiet": ["New quiet", "MyArchEnemy", "TheScheduler"],
    "quiet-sizes": ["New", "New quiet=0.3", "New quiet=0.6", "Old m=0.1"],
    "examples-q03": ["New quiet=0.3", "MyArchEnemy", "TheScheduler"],
    "examples-q06": ["New quiet=0.6", "MyArchEnemy", "TheScheduler"],
}


def fetch_bots():
    os.makedirs(CACHE, exist_ok=True)
    files = {"group19_old.py": OLD_REF,
             "greedy.py": GREEDY_REF + "greedy.py",
             "print_to_file.py": GREEDY_REF + "print_to_file.py"}
    for name, ref in files.items():
        source = subprocess.run(["git", "show", ref], cwd=REPO, capture_output=True, check=True).stdout
        with open(os.path.join(CACHE, name), "wb") as f:
            f.write(source)


def bot_class(label):
    if label.startswith("New"):
        from group19 import Company19
        if label == "New":
            return Company19
        if label == "New no-blend":  # win rate stays 0, so bids use max(joint, alone) as before
            def learn_from_auction(self, *args):
                Company19.learn_from_auction(self, *args)
                self.bids_won = 0
            return type("NewNoBlend", (Company19,), {"learn_from_auction": learn_from_auction})
        if label.startswith("New quiet"):  # "New quiet" = bonus 0.9, "New quiet=0.4" = bonus 0.4
            bonus = float(label.split("=")[1]) if "=" in label else 0.9
            return type("NewQuiet" + str(bonus).replace(".", "_"), (Company19,), {"QUIET_BONUS": bonus})
        margin = float(label.split("=")[1])
        return type("New" + str(margin).replace(".", "_"), (Company19,), {"MARGIN": margin})
    if label.startswith("Old"):
        from group19_old import Company19
        margin = float(label.split("=")[1]) if "=" in label else Company19.MARGIN
        return type("Old" + str(margin).replace(".", "_"), (Company19,), {"MARGIN": margin})
    if label in ("MyArchEnemy", "TheScheduler"):
        from mable.examples import companies
        return getattr(companies, label)
    if label == "Greedy":
        from greedy import CompanyGreed
        return CompanyGreed
    raise ValueError(label)


def play(lineup, seed, trades, ships, out_dir):
    """One game, run in its own process (MABLE loads ~1 GB of routes per game)."""
    import random
    import numpy as np
    from loguru import logger
    sys.path[:0] = [os.path.join(REPO, "ariq_company"), REPO, CACHE]  # New is ariq_company/group19.py, not the top-level one
    logger.remove()
    os.makedirs(out_dir, exist_ok=True)
    # Keep our own warnings (e.g. a won trade left unscheduled) so a fine can be traced.
    logger.add(os.path.join(out_dir, "group19_warnings.log"), level="WARNING",
               filter=lambda r: r["name"] == "group19")
    from mable import simulation_generation
    from mable.examples import environment, fleets
    simulation_generation.ClassFactory.generate_random = staticmethod(lambda *a, **k: np.random.RandomState(seed))
    random.seed(seed)

    builder = environment.get_specification_builder(
        environment_files_path=REPO, trades_per_occurrence=trades, num_auctions=12)
    for label in LINEUPS[lineup]:
        cls = bot_class(label)
        builder.add_company(cls.Data(cls, fleets.mixed_fleet(num_suezmax=ships), label))
    os.makedirs(out_dir, exist_ok=True)
    os.chdir(REPO)  # MABLE opens precomputed_routes.pickle relative to the working directory
    environment.generate_simulation(builder, output_directory=out_dir).run()

    path = max((f for f in os.listdir(out_dir) if f.startswith("metrics_competition_")),
               key=lambda f: os.path.getmtime(os.path.join(out_dir, f)))
    data = json.load(open(os.path.join(out_dir, path)))
    outcomes = data["global_metrics"]["auction_outcomes"]
    result = {}
    for cid, name in data["company_names"].items():
        revenue = sum(c["payment"] for a in outcomes for c in a.get(cid, []))
        cost = data["company_metrics"][cid]["fuel_cost"]
        penalty = data["global_metrics"]["penalty"].get(cid, 0)
        won = sum(len(a.get(cid, [])) for a in outcomes)
        result[name] = {"won": won, "revenue": revenue, "cost": cost, "penalty": penalty,
                        "income": revenue - cost - penalty}
    ranked = sorted(result, key=lambda n: -result[n]["income"])
    for rank, name in enumerate(ranked, 1):
        result[name]["rank"] = rank
    json.dump(result, open(os.path.join(out_dir, "result.json"), "w"), indent=1)


def run_game(lineup, seed, args):
    out_dir = os.path.join(REPO, "runs", "bench", f"{lineup}_t{args.trades}_v{args.ships}_s{seed}")
    proc = subprocess.run([sys.executable, __file__, "--play", lineup, str(seed), str(args.trades),
                           str(args.ships), out_dir], capture_output=True, text=True)
    try:
        return lineup, seed, json.load(open(os.path.join(out_dir, "result.json")))
    except FileNotFoundError:
        print(f"{lineup} seed {seed} failed:\n{proc.stdout[-1500:]}{proc.stderr[-1500:]}", file=sys.stderr)
        return lineup, seed, None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--lineup", default="all", choices=["all", *LINEUPS])
    parser.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3])
    parser.add_argument("--trades", type=int, default=15)
    parser.add_argument("--ships", type=int, default=4)
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--play", nargs=5, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.play:
        lineup, seed, trades, ships, out_dir = args.play
        play(lineup, int(seed), int(trades), int(ships), out_dir)
        return

    fetch_bots()
    lineups = ["team", "markups"] if args.lineup == "all" else [args.lineup]
    games = [(l, s) for l in lineups for s in args.seeds]
    with ThreadPoolExecutor(args.jobs) as pool:
        results = list(pool.map(lambda g: run_game(*g, args), games))

    lines = [f"Bench: {args.trades} trades/auction, {args.ships} Suezmax each, 12 auctions, seeds {args.seeds}", ""]
    for lineup in lineups:
        games_ok = [r for l, s, r in results if l == lineup and r]
        lines += [f"## {lineup} ({len(games_ok)} games)", "",
                  "| bot | avg rank | avg income | avg won | total penalty | income per seed |", "|---|---|---|---|---|---|"]
        for bot in LINEUPS[lineup]:
            rows = [g[bot] for g in games_ok]
            if not rows:
                continue
            n = len(rows)
            lines.append(f"| {bot} | {sum(r['rank'] for r in rows) / n:.2f} | {sum(r['income'] for r in rows) / n:.0f} | "
                         f"{sum(r['won'] for r in rows) / n:.1f} | {sum(r['penalty'] for r in rows):.0f} | "
                         + ", ".join(f"{r['income']:.0f}" for r in rows) + " |")
        lines.append("")
    report = "\n".join(lines)
    print(report)
    os.makedirs(os.path.join(REPO, "runs"), exist_ok=True)
    with open(os.path.join(REPO, "runs", "bench.md"), "w") as f:
        f.write(report)


if __name__ == "__main__":
    main()
