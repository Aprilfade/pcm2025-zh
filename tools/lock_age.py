"""Keep a rider at a fixed displayed age by rewriting its birth date.

PCM derives age from the birth date and the current in-game year, so the only
way to hold a rider at 18 is to move the birth year forward before each new
season. Run this after a season turnover.

usage:
  python tools/lock_age.py <save> --rider LKY --age 18
"""
import argparse
import struct
import sys
import shutil
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from cdb import read_cdb, write_cdb, parse_block, walk
from extract import table_columns


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('save', type=Path)
    ap.add_argument('--rider', required=True, help='last name to match')
    ap.add_argument('--age', type=int, default=18)
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()

    data = bytearray(read_cdb(str(args.save)))
    cols = {c['name']: c['values'] for c in table_columns(bytes(data), 'GAM_config')}
    date = cols['gene_i_date'][0]
    year = date // 10000
    target_year = year - args.age

    root = parse_block(bytes(data), 0)
    table = next(b for b in walk(root) if b.btype == 16 and b.name == 'DYN_cyclist')
    container = next(c for c in table.children if c.btype == 18)
    fields = {f.name: f for f in container.children if f.btype == 32 and f.name}

    lv = next(g for g in fields['IDcyclist'].children if g.btype == 34)
    meta17 = next(c for c in table.children if c.btype == 17)
    rows = struct.unpack_from('<I', data, meta17.payload_off)[0]
    ids = list(struct.unpack_from(f'<{rows}I', data, lv.payload_off))

    def str_col(name):
        f = fields[name]
        lv2 = next(g for g in f.children if g.btype == 34)
        blob = next(g for g in f.children if g.btype == 35)
        lens = list(struct.unpack_from(f'<{rows + 1}I', data, lv2.payload_off))
        size = struct.unpack_from('<I', data, blob.payload_off)[0]
        raw = data[blob.payload_off + 4: blob.payload_off + 4 + size]
        return lens, raw

    lens, raw = str_col('gene_sz_lastname')
    off = 0
    changed = 0
    boff = next(g for g in fields['gene_i_birthdate'].children if g.btype == 34).payload_off
    for i in range(rows):
        ln = lens[i]
        name = raw[off:off + ln - 1].decode('utf-8', 'replace') if ln else ''
        if name == args.rider:
            old = struct.unpack_from('<I', data, boff + i * 4)[0]
            month_day = old % 10000
            new = target_year * 10000 + month_day
            print(f'row {i} id={ids[i]} {name}: {old} -> {new} (year {year}, age {args.age})')
            if not args.dry_run:
                struct.pack_into('<I', data, boff + i * 4, new)
            changed += 1
        off += ln

    if not changed:
        raise SystemExit(f'no rider named {args.rider!r}')
    if args.dry_run:
        print('dry run, file unchanged')
        return

    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    backup = args.save.with_name(args.save.name + f'.bak-{stamp}')
    shutil.copy2(args.save, backup)
    write_cdb(str(args.save), bytes(data))
    print('backup:', backup.name)
    print('written:', args.save)


if __name__ == '__main__':
    main()
