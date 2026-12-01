"""View / edit cyclist contract end years in a PCM2025 career save.

The game stores each signed contract in DYN_contract_cyclist with
iYearBegin / iYearEnd; the roster screen shows iYearEnd.  This tool lets you
extend (or shorten) contracts without playing a full season, which makes
contract mechanics quick to test together with tools/save_backup.py.

usage:
  python tools/set_contract_years.py list --save <Career_N.cdb>
  python tools/set_contract_years.py set --save <Career_N.cdb> --years 5 [--rider ID] [--team ID]
  python tools/set_contract_years.py set --save <Career_N.cdb> --years 5 --all-team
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


def load(save):
    data = bytearray(read_cdb(str(save)))
    return data, {c["name"]: c["values"] for c in table_columns(data, "DYN_contract_cyclist")}


def current_year(data):
    cfg = {c["name"]: c["values"] for c in table_columns(data, "GAM_config")}
    return cfg["gene_i_date"][0] // 10000


def human_team(data):
    users = {c["name"]: c["values"] for c in table_columns(data, "GAM_user")}
    return users["fkIDteam_duplicate"][0]


def rider_names(data):
    cy = {c["name"]: c["values"] for c in table_columns(data, "DYN_cyclist")}
    out = {}
    for i, rid in enumerate(cy["IDcyclist"]):
        first = cy.get("gene_sz_firstname", ["?"] * len(cy["IDcyclist"]))[i]
        last = cy.get("gene_sz_lastname", ["?"] * len(cy["IDcyclist"]))[i]
        out[rid] = f"{first} {last}"
    return out


def cmd_list(args):
    data, c = load(args.save)
    names = rider_names(data)
    team = args.team or human_team(data)
    year = current_year(data)
    n = len(c["IDcontract_cyclist"])
    print(f"存档年份: {year}   车队: {team}")
    rows = [(i, c) for i in range(n) if c["fkIDteam"][i] == team and c["gene_b_active_contract"][i]]
    for i, _ in rows:
        rid = c["fkIDcyclist"][i]
        print(f"  rider {rid:<6} {names.get(rid, '?'):<28} begin={c['iYearBegin'][i]} end={c['iYearEnd'][i]} "
              f"wage={c['finan_i_period_wage'][i]} role={c['iRole'][i]}")


def cmd_set(args):
    data, c = load(args.save)
    team = args.team or human_team(data)
    year = current_year(args.save) if False else current_year(data)
    new_end = year + int(args.years)
    n = len(c["IDcontract_cyclist"])
    targets = []
    for i in range(n):
        if not c["gene_b_active_contract"][i]:
            continue
        if args.rider is not None and c["fkIDcyclist"][i] != args.rider:
            continue
        if not args.rider and not args.all_team and c["fkIDteam"][i] != team:
            continue
        if args.all_team and c["fkIDteam"][i] != team:
            continue
        targets.append(i)
    if not targets:
        raise SystemExit("没有找到符合条件的生效合同（用 list 查看）")
    backup = args.save.with_suffix(".cdb.bak-contract-tool")
    if not backup.exists():
        shutil.copy2(args.save, backup)
        print(f"已备份: {backup.name}")
    for i in targets:
        old = c["iYearEnd"][i]
        set_int(data, "DYN_contract_cyclist", "iYearEnd", i, new_end)
        print(f"  rider {c['fkIDcyclist'][i]}: 合同结束 {old} -> {new_end}")
    write_cdb(str(args.save), bytes(data))
    print(f"已写入 {args.save}（共 {len(targets)} 行）")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=("list", "set"))
    ap.add_argument("--save", type=Path, required=True)
    ap.add_argument("--years", type=int, default=5)
    ap.add_argument("--rider", type=int, default=None)
    ap.add_argument("--team", type=int, default=None)
    ap.add_argument("--all-team", action="store_true", help="对本队所有生效合同生效")
    args = ap.parse_args()
    if args.command == "list":
        cmd_list(args)
    else:
        cmd_set(args)


if __name__ == "__main__":
    main()
