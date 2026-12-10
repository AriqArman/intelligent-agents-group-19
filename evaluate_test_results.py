import argparse
import csv
import json
import re
import statistics as st
from collections import defaultdict
from pathlib import Path


def clean_name(raw, strip):
    # "ALNS 1" -> "ALNS": Mable appends the company's index, which can change between runs
    return re.sub(r"\s+\d+$", "", raw) if strip else raw


def parse_run(path, strip):
    data = json.loads(path.read_text(encoding="utf-8"))
    if "company_metrics" not in data or "company_names" not in data:
        return None

    outcomes = data["global_metrics"]["auction_outcomes"]
    penalties = data["global_metrics"].get("penalty", {})
    market_total = sum(len(contracts) for auction in outcomes for contracts in auction.values())

    # Vessel keys look like "(company_id, vessel_idx)"
    active = defaultdict(int)
    for key, vm in data.get("vessel_metrics", {}).items():
        cid = re.match(r"\((\d+),", key).group(1)
        if vm.get("vessel_status_laden", 0) > 0:
            active[cid] += 1

    rows = {}
    for cid, raw in data["company_names"].items():
        m = data["company_metrics"].get(cid, {})
        contracts = [c for auction in outcomes for c in auction.get(cid, [])]
        won = len(contracts)
        fulfilled = sum(1 for c in contracts if c["fulfilled"])
        revenue = sum(c["payment"] for c in contracts if c["fulfilled"])
        cost = m.get("fuel_cost", 0.0)
        penalty = penalties.get(cid, 0.0)
        income = revenue - cost - penalty

        ballast, laden = m.get("vessel_status_ballast", 0.0), m.get("vessel_status_laden", 0.0)
        loading, unloading = m.get("vessel_status_loading", 0.0), m.get("vessel_status_unloading", 0.0)
        idle = m.get("vessel_status_idle", 0.0)
        total_time = ballast + laden + loading + unloading + idle

        rows[cid] = {
            "agent": clean_name(raw, strip),
            "is_reserve": raw.lower().startswith("reserve"),
            "income": income,
            "revenue": revenue,
            "cost": cost,
            "penalty": penalty,
            "won": won,
            "fulfilled": fulfilled,
            "failed": won - fulfilled,
            "win_share": 100 * won / market_total if market_total else 0.0,
            "income_per_trade": income / won if won else 0.0,
            "fuel": m.get("fuel_consumption", 0.0),
            "co2": m.get("co2_emissions", 0.0),
            "active_vessels": active[cid],
            "ballast_ratio": 100 * ballast / (ballast + laden) if (ballast + laden) else 0.0,
            "utilisation": 100 * (1 - idle / total_time) if total_time else 0.0,
        }
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root", nargs="?", default="outputs", help="folder searched recursively for metrics JSON")
    ap.add_argument("-o", "--output", default="summary.csv")
    ap.add_argument("--per-run", default="per_run.csv", help="also write one row per agent per file")
    ap.add_argument("--keep-index", action="store_true", help="don't strip the trailing number from company names")
    ap.add_argument("--include-reserve", action="store_true", help="rank the Reserve company too")
    args = ap.parse_args()

    runs = []  # (filename, {agent: row})
    for f in sorted(Path(args.root).rglob("*.json")):
        try:
            rows = parse_run(f, strip=not args.keep_index)
        except (KeyError, ValueError, AttributeError) as e:
            print(f"Skipping {f.name}: {e!r}")
            continue
        if rows is None:
            continue
        rows = {cid: r for cid, r in rows.items() if args.include_reserve or not r["is_reserve"]}
        # Placement within this simulation (1 = highest income)
        for place, (cid, r) in enumerate(sorted(rows.items(), key=lambda kv: kv[1]["income"], reverse=True), 1):
            r["placement"] = place
            r["file"] = f.name
        runs.append((f.name, rows))

    if not runs:
        print("No usable metrics files found.")
        return

    by_agent = defaultdict(list)
    for _, rows in runs:
        for r in rows.values():
            by_agent[r["agent"]].append(r)

    def mean(rs, k):
        return st.mean(r[k] for r in rs)

    summary = []
    for agent, rs in by_agent.items():
        inc = [r["income"] for r in rs]
        summary.append({
            "Agent": agent,
            "Runs": len(rs),
            "Avg Income": mean(rs, "income"),
            "Std Income": st.stdev(inc) if len(inc) > 1 else 0.0,
            "Best Run": max(inc),
            "Worst Run": min(inc),
            "Avg Placement (per run)": mean(rs, "placement"),
            "1st Place Finishes": sum(1 for r in rs if r["placement"] == 1),
            "Avg Revenue": mean(rs, "revenue"),
            "Avg Cost": mean(rs, "cost"),
            "Avg Penalty": mean(rs, "penalty"),
            "Avg Trades Won": mean(rs, "won"),
            "Avg Trades Fulfilled": mean(rs, "fulfilled"),
            "Avg Trades Failed": mean(rs, "failed"),
            "Avg Win Share %": mean(rs, "win_share"),
            "Avg Income per Trade": mean(rs, "income_per_trade"),
            "Avg Fuel": mean(rs, "fuel"),
            "Avg CO2": mean(rs, "co2"),
            "Avg Active Vessels": mean(rs, "active_vessels"),
            "Avg Ballast % (of moving time)": mean(rs, "ballast_ratio"),
            "Avg Fleet Utilisation %": mean(rs, "utilisation"),
        })

    summary.sort(key=lambda r: r["Avg Income"], reverse=True)
    for i, r in enumerate(summary, 1):
        r["Overall Placement"] = i
    cols = ["Overall Placement"] + [k for k in summary[0] if k != "Overall Placement"]

    with open(args.output, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows({k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()} for r in summary)

    run_cols = ["file", "agent", "placement", "income", "revenue", "cost", "penalty", "won", "fulfilled",
                "failed", "win_share", "income_per_trade", "fuel", "co2", "active_vessels",
                "ballast_ratio", "utilisation"]
    with open(args.per_run, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=run_cols, extrasaction="ignore")
        w.writeheader()
        for _, rows in runs:
            for r in sorted(rows.values(), key=lambda r: r["placement"]):
                w.writerow({k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()})

    print(f"{len(runs)} simulation file(s) read. Wrote {args.output} and {args.per_run}\n")
    for r in summary:
        print(f"{r['Overall Placement']}. {r['Agent']:<16} avg income {r['Avg Income']:>12.2f}  "
              f"won {r['Avg Trades Won']:.1f}  1st places {r['1st Place Finishes']}/{r['Runs']}")


if __name__ == "__main__":
    main()