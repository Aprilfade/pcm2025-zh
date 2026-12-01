"""Repair abnormal money values in a PCM2025 career save.

Editing tools often leave absurd sponsor budgets (e.g. 2,000,000,000) in
DYN_team_sponsor; the finance screen sums them, overflows int32 and hangs.
This tool clamps money columns and fixes nonsense contract end years.

usage:
  python tools/fix_finance_overflow.py --save <Career_N.cdb> [--limit 20000000] [--dry-run]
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

SENTINELS = {0xCCCCCCCC, 0xFFFFFFFF}
DEFAULT_LIMIT = 50_000_000


def load(data, table):
    return {c["name"]: c["values"] for c in table_columns(data, table)}


def fix_column(data, table, column, limit, dry_run, log):
    c = load(data, table)
    vals = c[column]
    n = len(vals)
    changed = 0
    for i in range(n):
        v = vals[i]
        if not isinstance(v, int) or v in SENTINELS:
            continue
        if v > limit:
            log.append(f"{table}.{column}[{i}] {v:,} -> {limit:,}")
            if not dry_run:
                set_int(data, table, column, i, limit)
            changed += 1
        elif v < -limit:
            log.append(f"{table}.{column}[{i}] {v:,} -> {-limit:,}")
            if not dry_run:
                set_int(data, table, column, i, -limit)
            changed += 1
    return changed


def fix_year(data, table, column, max_year, dry_run, log):
    c = load(data, table)
    vals = c[column]
    n = len(vals)
    changed = 0
    for i in range(n):
        v = vals[i]
        if not isinstance(v, int) or v in SENTINELS:
            continue
        if v > max_year:
            log.append(f"{table}.{column}[{i}] {v} -> {max_year}")
            if not dry_run:
                set_int(data, table, column, i, max_year)
            changed += 1
    return changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--save", type=Path, required=True)
    ap.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    data = bytearray(read_cdb(str(args.save)))
    cfg = load(data, "GAM_config")
    date = cfg["gene_i_date"][0]
    year = date // 10000
    log = []
    total = 0

    for table, cols in (
        ("DYN_team_sponsor", ["value_i_budget", "value_i_budget_next"]),
        ("DYN_team", ["value_i_budget"]),
        ("DYN_brand_contract", ["value_i_budget"]),
        ("DYN_sponsor", ["value_i_budget", "value_i_budget_min", "value_i_budget_max"]),
        ("DYN_sponsor_offer", ["value_i_budget"]),
        ("DYN_contract_cyclist", ["finan_i_period_wage"]),
        ("DYN_finance", ["gene_i_value"]),
    ):
        for col in cols:
            try:
                total += fix_column(data, table, col, args.limit, args.dry_run, log)
            except Exception:
                pass

    try:
        total += fix_year(data, "DYN_team_sponsor", "value_i_contract_year_end", year + 5, args.dry_run, log)
        total += fix_year(data, "DYN_brand_contract", "gene_i_year_contract", year + 5, args.dry_run, log)
    except Exception:
        pass

    # 财务流水里的 INT_MIN (0x80000000) 会让财务图表 min>max 断言死循环
    if "DYN_finance" in ("DYN_finance",):
        c = load(data, "DYN_finance")
        vals = c["gene_i_value"]
        fixed = 0
        for i in range(len(vals)):
            v = vals[i]
            signed = v - 2**32 if v >= 2**31 else v
            if signed <= -2**31 + 1:
                log.append(f"DYN_finance.gene_i_value[{i}] {signed:,} -> 0")
                if not args.dry_run:
                    set_int(data, "DYN_finance", "gene_i_value", i, 0)
                fixed += 1
        total += fixed

    print(f"存档日期 {date}，上限 {args.limit:,}，需要修复 {total} 处")
    for line in log[:40]:
        print("  " + line)
    if len(log) > 40:
        print(f"  ... 还有 {len(log) - 40} 处")
    if not args.dry_run and total:
        backup = args.save.with_suffix(".cdb.bak-finance")
        if not backup.exists():
            shutil.copy2(args.save, backup)
        write_cdb(str(args.save), bytes(data))
        print(f"已写入 {args.save}（备份 {backup.name}）")


if __name__ == "__main__":
    main()
