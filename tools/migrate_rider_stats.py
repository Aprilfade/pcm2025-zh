"""Copy rider stats / contracts from an old career save into the migrated new save.

The roster migration matches riders by name; this tool then copies the numeric
rider profile (ability, potential, characteristics, limits, birth date, size,
weight, nationality, rider type, palmares counters) and the contract data
(years 2025..contract_end, wage, role) from the old career row to the new one.

usage:
  python tools/migrate_rider_stats.py --old <China1.cdb> --new <Career_2.cdb> [--contract-end 2099] [--dry-run]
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

SENT = {0xCCCCCCCC, 0xFFFFFFFF}

COPY_COLUMNS = [
    "gene_i_birthdate", "gene_f_popularity", "gene_f_popularity_max",
    "value_f_potentiel", "value_f_current_ability",
    "gene_i_size", "gene_i_weight", "fkIDregion", "fkIDtype_rider", "fkIDtga_skin",
    "value_f_capital", "value_i_yearneopro",
    "gene_i_nb_total_victory", "gene_i_nb_tdf", "gene_i_nb_giro", "gene_i_nb_vuelta",
    "gene_i_nb_sanremo", "gene_i_nb_flandres", "gene_i_nb_roubaix",
    "gene_i_nb_liege", "gene_i_nb_lombardia",
]


def load(data, table):
    return {c["name"]: c["values"] for c in table_columns(data, table)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--old", type=Path, required=True)
    ap.add_argument("--new", type=Path, required=True)
    ap.add_argument("--contract-end", type=int, default=2099)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    old_data = bytearray(read_cdb(str(args.old)))
    new_data = bytearray(read_cdb(str(args.new)))

    def team_of(data):
        usr = load(data, "GAM_user")
        return usr["fkIDteam_duplicate"][0]

    old_team, new_team = team_of(old_data), team_of(new_data)
    old_cy = load(old_data, "DYN_cyclist")
    new_cy = load(new_data, "DYN_cyclist")
    old_cc = load(old_data, "DYN_contract_cyclist")
    new_cc = load(new_data, "DYN_contract_cyclist")

    # 老队车手：名字 -> 行号
    def rows_for(cy, team):
        n = len(cy["IDcyclist"])
        out = {}
        for i in range(n):
            if cy["fkIDteam"][i] != team:
                continue
            key = (str(cy.get("gene_sz_lastname", [""] * n)[i]).strip().lower(),
                   str(cy.get("gene_sz_firstname", [""] * n)[i]).strip().lower())
            out[key] = i
        return out

    old_rows = rows_for(old_cy, old_team)
    new_rows = rows_for(new_cy, new_team)
    copied = 0
    missing = []

    contract_by_cyclist = {}
    for i in range(len(old_cc["IDcontract_cyclist"])):
        if old_cc["gene_b_active_contract"][i]:
            contract_by_cyclist[old_cc["fkIDcyclist"][i]] = i
    new_contract_by_cyclist = {}
    for i in range(len(new_cc["IDcontract_cyclist"])):
        if new_cc["gene_b_active_contract"][i]:
            new_contract_by_cyclist[new_cc["fkIDcyclist"][i]] = i

    back_cols = [c for c in COPY_COLUMNS if c in old_cy and c in new_cy]
    charac = [c for c in old_cy if c.startswith(("charac_i_", "limit_i_")) and c in new_cy]
    cols = back_cols + charac

    for key, oi in old_rows.items():
        ni = new_rows.get(key)
        if ni is None:
            missing.append(key)
            continue
        # 数值继承
        for col in cols:
            v = old_cy[col][oi]
            if isinstance(v, int) and v not in SENT:
                set_int(new_data, "DYN_cyclist", col, ni, v)
        # 合同继承：按车手 ID 找新车手的生效合同行
        old_rid = old_cy["IDcyclist"][oi]
        new_rid = new_cy["IDcyclist"][ni]
        old_ci = contract_by_cyclist.get(old_rid)
        new_ci = new_contract_by_cyclist.get(new_rid)
        if new_ci is not None:
            if old_ci is not None:
                set_int(new_data, "DYN_contract_cyclist", "finan_i_period_wage", new_ci,
                        old_cc["finan_i_period_wage"][old_ci])
                set_int(new_data, "DYN_contract_cyclist", "iRole", new_ci,
                        old_cc["iRole"][old_ci])
            set_int(new_data, "DYN_contract_cyclist", "iYearBegin", new_ci, 2025)
            set_int(new_data, "DYN_contract_cyclist", "iYearEnd", new_ci, args.contract_end)
            set_int(new_data, "DYN_contract_cyclist", "fkIDteam", new_ci, new_team)
            set_int(new_data, "DYN_contract_cyclist", "gene_b_active_contract", new_ci, 1)
        copied += 1

    print(f"继承数值/合同的队员: {copied} 人")
    if missing:
        print(f"未匹配: {len(missing)} 人 {missing[:5]}")
    if args.dry_run:
        print("dry run: 未修改")
        return
    backup = args.new.with_suffix(".cdb.bak-stats")
    if not backup.exists():
        shutil.copy2(args.new, backup)
    write_cdb(str(args.new), bytes(new_data))
    print(f"已写入 {args.new}（备份 {backup.name}）")


if __name__ == "__main__":
    main()
