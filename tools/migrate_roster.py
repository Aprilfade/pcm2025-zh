"""Move a team's riders into another career save (by name matching).

Old careers created with an older workshop DB build have different rider ids,
so matching is done by first/last name.  For every rider of the source team:
find the same rider in the new save, set its team to the new user's team and
update the active contract row.  Riders that occupied the new team are sent to
the free-rider pool (team 0) so the roster size stays legal.

usage:
  python tools/migrate_roster.py --old <China1.cdb> --new <Career_2.cdb> [--dry-run]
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


def load(data, table):
    return {c["name"]: c["values"] for c in table_columns(data, table)}


def team_of(data):
    usr = load(data, "GAM_user")
    teams = load(data, "DYN_team")
    tid = usr["fkIDteam_duplicate"][0]
    name = next((teams["gene_sz_name"][i] for i in range(len(teams["IDteam"])) if teams["IDteam"][i] == tid), "?")
    return tid, str(name)


def riders(data, team):
    cy = load(data, "DYN_cyclist")
    n = len(cy["IDcyclist"])
    out = []
    for i in range(n):
        if cy["fkIDteam"][i] != team:
            continue
        out.append(dict(idx=i, id=cy["IDcyclist"][i],
                        first=str(cy.get("gene_sz_firstname", [""] * n)[i]),
                        last=str(cy.get("gene_sz_lastname", [""] * n)[i])))
    return out


def all_riders(data):
    cy = load(data, "DYN_cyclist")
    n = len(cy["IDcyclist"])
    out = []
    for i in range(n):
        out.append(dict(idx=i, id=cy["IDcyclist"][i],
                        first=str(cy.get("gene_sz_firstname", [""] * n)[i]),
                        last=str(cy.get("gene_sz_lastname", [""] * n)[i])))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--old", type=Path, required=True)
    ap.add_argument("--new", type=Path, required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    old_data = bytearray(read_cdb(str(args.old)))
    new_data = bytearray(read_cdb(str(args.new)))
    old_team, old_name = team_of(old_data)
    new_team, new_name = team_of(new_data)
    print(f"老档队伍: {old_team} {old_name}")
    print(f"新档队伍: {new_team} {new_name}")

    src = riders(old_data, old_team)
    new_all = all_riders(new_data)
    by_last = {}
    for r in new_all:
        by_last.setdefault((r["last"].strip().lower(), r["first"].strip().lower()), []).append(r)
    by_last_only = {}
    for r in new_all:
        by_last_only.setdefault(r["last"].strip().lower(), []).append(r)

    matched = []   # (old rider, new rider)
    missing = []
    for r in src:
        key = (r["last"].strip().lower(), r["first"].strip().lower())
        cands = by_last.get(key) or by_last_only.get(r["last"].strip().lower()) or []
        if not cands:
            missing.append(r)
            continue
        matched.append((r, cands[0]))

    new_team_riders = riders(new_data, new_team)
    moved_ids = {nr["id"] for _, nr in matched}
    leaving = [r for r in new_team_riders if r["id"] not in moved_ids]

    print(f"\n老队车手 {len(src)} 人：匹配到 {len(matched)} 人，缺失 {len(missing)} 人")
    for r in missing:
        print(f"  缺失: {r['first']} {r['last']} (老档 id {r['id']})")
    print(f"新队原有 {len(new_team_riders)} 人，其中 {len(leaving)} 人将腾出位置")

    if args.dry_run:
        print("dry run: 未修改")
        return

    backup = args.new.with_suffix(".cdb.bak-migrate")
    if not backup.exists():
        shutil.copy2(args.new, backup)

    cy = load(new_data, "DYN_cyclist")
    cc = load(new_data, "DYN_contract_cyclist")
    cyclist_idx = {cy["IDcyclist"][i]: i for i in range(len(cy["IDcyclist"]))}
    contract_rows = {}
    for i in range(len(cc["IDcontract_cyclist"])):
        rid = cc["fkIDcyclist"][i]
        contract_rows.setdefault(rid, []).append(i)

    # 1) 老队车手 -> 新队
    for old_r, new_r in matched:
        i = cyclist_idx[new_r["id"]]
        set_int(new_data, "DYN_cyclist", "fkIDteam", i, new_team)
        for ci in contract_rows.get(new_r["id"], []):
            if cc["gene_b_active_contract"][ci]:
                set_int(new_data, "DYN_contract_cyclist", "fkIDteam", ci, new_team)
    # 2) 原新队车手 -> 自由人
    for r in leaving:
        i = cyclist_idx[r["id"]]
        set_int(new_data, "DYN_cyclist", "fkIDteam", i, 0)
        for ci in contract_rows.get(r["id"], []):
            if cc["gene_b_active_contract"][ci]:
                set_int(new_data, "DYN_contract_cyclist", "fkIDteam", ci, 0)
                set_int(new_data, "DYN_contract_cyclist", "gene_b_active_contract", ci, 0)

    write_cdb(str(args.new), bytes(new_data))
    print(f"已写入 {args.new}（备份 {backup.name}）")


if __name__ == "__main__":
    main()
