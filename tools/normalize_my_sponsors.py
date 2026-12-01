"""Normalise the human team's sponsor contracts in a PCM2025 save.

Database-editing tools can leave overlapping contracts (e.g. 2028-2028 twice,
2029-2029 next to 2029-2099).  The sponsor UI then fails to bind its template
variables and the HUD shows a garbage placeholder (e.g. 2,000,000,000).

This keeps exactly one contract covering the current season, clears the money
of every other contract of that team and leaves the rest of the save alone.

usage:
  python tools/normalize_my_sponsors.py --save <Career_N.cdb> [--budget 50000000]
"""
import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from cdb import read_cdb, write_cdb
from extract import table_columns
from rewrite_riders import set_int

SENT = 0xCCCCCCCC


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--save", type=Path, required=True)
    ap.add_argument("--budget", type=int, default=50_000_000)
    args = ap.parse_args()

    data = bytearray(read_cdb(str(args.save)))
    cfg = {c["name"]: c["values"] for c in table_columns(data, "GAM_config")}
    year = cfg["gene_i_date"][0] // 10000
    usr = {c["name"]: c["values"] for c in table_columns(data, "GAM_user")}
    team = usr["fkIDteam_duplicate"][0]
    sp = {c["name"]: c["values"] for c in table_columns(data, "DYN_team_sponsor")}
    col = lambda name: sp[name]
    n = len(sp["IDteam_sponsor"])
    rows = [i for i in range(n) if col("fkIDteam")[i] == team]

    active = [i for i in rows
              if col("value_i_contract_year_start")[i] <= year <= col("value_i_contract_year_end")[i]]
    keep = max(active, key=lambda i: col("value_i_budget")[i]) if active else None
    if keep is None and rows:
        keep = max(rows, key=lambda i: col("value_i_budget")[i])
    if keep is None:
        raise SystemExit("找不到该队伍的赞助合同")

    backup = args.save.with_suffix(".cdb.bak-sponsor")
    if not backup.exists():
        shutil.copy2(args.save, backup)

    print(f"存档年份 {year}，队伍 {team}，赞助合同 {len(rows)} 条")
    for i in rows:
        start, end = col("value_i_contract_year_start")[i], col("value_i_contract_year_end")[i]
        old = col("value_i_budget")[i]
        if i == keep:
            set_int(data, "DYN_team_sponsor", "value_i_budget", i, args.budget)
            set_int(data, "DYN_team_sponsor", "value_i_budget_next", i, args.budget)
            print(f"  保留 {start}-{end}: {old:,} -> {args.budget:,}")
        else:
            set_int(data, "DYN_team_sponsor", "value_i_budget", i, 0)
            set_int(data, "DYN_team_sponsor", "value_i_budget_next", i, 0)
            print(f"  清零 {start}-{end}: {old:,} -> 0")
    write_cdb(str(args.save), bytes(data))
    print(f"已写入（备份 {backup.name}）")


if __name__ == "__main__":
    main()