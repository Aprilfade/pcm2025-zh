"""Add China to the world databases so new careers get a Chinese national team.

How national teams are created
------------------------------
At career start the game generates one national team per country whose
``STA_country.gene_i_num_cyclist_WC`` is greater than zero, then fills the
team with riders. Verified against a fresh career save: the generated set
matched the WC>0 set exactly, and a country with WC>0 in the database got a
team. ``DYN_national_team`` is empty in every base database - the rows are
created at runtime, so inserting rows into an official .cdb does nothing.

China has WC 0 in the shipped database, so new careers never see it. This
script sets China to the same slot shape as Asian cycling nations in the base
data (WC 8 / WC_ITT 2 / EC 0 / EC_ITT 0), which makes the game create a
Chinese national team.

Targets
-------
The data pack a new career uses decides which file matters:

  * Steam Workshop "WorldDB 2026"  -> .../workshop/content/3936530/3749668860/
  * "未修改的 PCM26 数据" (Default) -> %APPDATA%/.../Mod/Default/
  * custom pack "ChinaNT"          -> %APPDATA%/.../Mod/ChinaNT/

Each target is written in place with a timestamped backup. Re-run after a
Steam Workshop update or after reinstalling the localization, because those
operations restore the original database.

usage:
  python tools/patch_china_slots.py [--only <name>] [--dry-run]
"""
import argparse
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from basedb import Table
from cdb import read_cdb, write_cdb

COLUMNS = ["gene_i_num_cyclist_WC", "gene_i_num_cyclist_WC_ITT",
           "gene_i_num_cyclist_EC", "gene_i_num_cyclist_EC_ITT"]
CHINA = {"gene_i_num_cyclist_WC": 8, "gene_i_num_cyclist_WC_ITT": 2,
         "gene_i_num_cyclist_EC": 0, "gene_i_num_cyclist_EC_ITT": 0}

TARGETS = []
_ws = Path(r"D:\Steam\steamapps\workshop\content\2511310")
if _ws.is_dir():
    for item in sorted(_ws.iterdir()):
        f = item / "OfficialRelease.cdb"
        if f.is_file():
            TARGETS.append((f"ws{item.name}", f))
TARGETS.append(("default", Path(r"C:\Users\ice\AppData\Roaming\Pro Cycling Manager 2025\Mod\Default\OfficialRelease.cdb")))
TARGETS.append(("chinant", Path(r"C:\Users\ice\AppData\Roaming\Pro Cycling Manager 2025\Mod\ChinaNT\OfficialRelease.cdb")))


def load(path):
    data = bytearray(read_cdb(str(path)))
    c = Table(data, "STA_country")
    return data, c, c.strings("gene_sz_flag")


def patch(path, dry_run=False):
    if not path.exists():
        print(f"  SKIP (missing): {path}")
        return False
    data, c, flags = load(path)
    i = flags.index("China")
    current = {k: c.ints(k)[i] for k in COLUMNS}
    if current == CHINA:
        print(f"  {path}: 已是目标状态 {current}")
        return False
    if dry_run:
        print(f"  {path}: 将修改 {current} -> {CHINA}")
        return True
    for k, v in CHINA.items():
        c.set_int(k, i, v)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = path.with_name(path.name + f".bak-nt-{stamp}")
    shutil.copy2(path, backup)
    write_cdb(str(path), bytes(data))
    print(f"  {path}: {current} -> {CHINA}  (backup {backup.name})")
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=[name for name, _ in TARGETS])
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    for name, path in TARGETS:
        if args.only and args.only != name:
            continue
        patch(path, args.dry_run)
    print("\n验证：")
    for name, path in TARGETS:
        if not path.exists():
            continue
        data, c, flags = load(path)
        i = flags.index("China")
        n = sum(1 for v in c.ints("gene_i_num_cyclist_WC") if v > 0)
        print(f"  {name:<10} WC>0 国家数={n}  China="
              f"{tuple(c.ints(k)[i] for k in COLUMNS)}")


if __name__ == "__main__":
    main()
