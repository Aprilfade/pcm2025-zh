"""Give China World-Championship slots inside a career save (existing careers).

New careers take the rule from the world database, but a career keeps a
snapshot of STA_country in its own save: China has WC=0 there, so no Chinese
national team can ever be generated.  Patching the snapshot (WC=8, ITT=2)
lets the next season turn create the China national team.

usage:
  python tools/patch_china_slots_save.py --save <Career_N.cdb> [--dry-run]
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

WC, WC_ITT, EC, EC_ITT = 8, 2, 0, 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--save", type=Path, required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    data = bytearray(read_cdb(str(args.save)))
    st = {c["name"]: c["values"] for c in table_columns(data, "STA_country")}
    flags = st.get("gene_sz_flag", [None] * len(st["IDcountry"]))
    target = None
    for i, f in enumerate(flags):
        if isinstance(f, str) and f.strip().lower() == "china":
            target = i
            break
    if target is None:
        raise SystemExit("存档 STA_country 中找不到 China")
    cid = st["IDcountry"][target]
    print(f"China: IDcountry={cid} 当前 WC={st['gene_i_num_cyclist_WC'][target]} "
          f"WC_ITT={st['gene_i_num_cyclist_WC_ITT'][target]}")
    if args.dry_run:
        print("dry run: 未修改")
        return
    backup = args.save.with_suffix(".cdb.bak-chinant")
    if not backup.exists():
        shutil.copy2(args.save, backup)
        print(f"已备份: {backup.name}")
    for col, val in (("gene_i_num_cyclist_WC", WC), ("gene_i_num_cyclist_WC_ITT", WC_ITT)):
        set_int(data, "STA_country", col, target, val)
    write_cdb(str(args.save), bytes(data))
    st2 = {c["name"]: c["values"] for c in table_columns(read_cdb(str(args.save)), "STA_country")}
    print(f"已写入: WC={st2['gene_i_num_cyclist_WC'][target]} WC_ITT={st2['gene_i_num_cyclist_WC_ITT'][target]}")


if __name__ == "__main__":
    main()