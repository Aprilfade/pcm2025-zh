"""Extend short contracts in a career save (bulk data edit, with backup).

Years are stored as year*65537 in newer saves and as plain years in older ones;
each row is decoded on its own so both formats work.

usage:
  python tools/extend_contracts.py <Career_x.cdb> --from 1 --to 3 [--dry-run]
  python tools/extend_contracts.py <Career_x.cdb> --from 1 --to 3 --team <id>
"""
import argparse
import shutil
import struct
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from cdb import read_cdb, write_cdb, parse_block, walk

AA = b'\xaa\xaa\xaa\xaa'
SENTINEL = {0, 0xCCCCCCCC, 0xFFFFFFFF}
FP = 65537


def table_columns(data, table_block):
    out = {}
    for f in [b for b in walk(table_block) if b.btype == 32 and b.name]:
        lengths = None
        p = f.payload_off
        while p + 4 <= f.payload_end:
            if data[p:p + 4] == AA:
                c = parse_block(data, p)
                if c.btype in (36, 33):
                    p = c.payload_end
                    continue
                if c.btype == 34 and lengths is None:
                    lengths = c
                    p = c.payload_end
                    continue
                if c.btype == 35:
                    p = c.payload_end
                    continue
                break
            nxt = data.find(AA, p + 1, f.payload_end)
            if nxt < 0:
                break
            p = nxt
        if lengths is not None:
            out[f.name] = (lengths.payload_off,
                           (lengths.payload_end - lengths.payload_off) // 4)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('save', type=Path)
    ap.add_argument('--from', dest='src', type=int, default=1)
    ap.add_argument('--to', dest='dst', type=int, default=3)
    ap.add_argument('--team', type=int)
    ap.add_argument('--cyclist', type=int)
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()

    data = bytearray(read_cdb(str(args.save)))
    root = parse_block(bytes(data), 0)
    tables = {b.name: b for b in walk(root) if b.btype == 16 and b.name}
    cols = table_columns(bytes(data), tables['DYN_contract_cyclist'])
    begin_off, rows = cols['iYearBegin']
    end_off, _ = cols['iYearEnd']
    team_off = cols['fkIDteam'][0] if 'fkIDteam' in cols else None
    cyc_off = cols['fkIDcyclist'][0] if 'fkIDcyclist' in cols else None

    changed = skipped = 0
    samples = []
    for i in range(rows):
        raw_b = struct.unpack_from('<I', data, begin_off + i * 4)[0]
        raw_e = struct.unpack_from('<I', data, end_off + i * 4)[0]
        if raw_b in SENTINEL or raw_e in SENTINEL:
            skipped += 1
            continue
        if args.team is not None and team_off is not None:
            if struct.unpack_from('<I', data, team_off + i * 4)[0] != args.team:
                continue
        if args.cyclist is not None and cyc_off is not None:
            if struct.unpack_from('<I', data, cyc_off + i * 4)[0] != args.cyclist:
                continue
        encoded = raw_b > 10000
        unit = FP if encoded else 1
        yb = round(raw_b / unit) if encoded else raw_b
        ye = round(raw_e / unit) if encoded else raw_e
        if not (1990 <= yb <= 2100 and 1990 <= ye <= 2100):
            skipped += 1
            continue
        span = ye - yb
        if span != args.src:
            continue
        new_end = (yb + args.dst) * unit
        struct.pack_into('<I', data, end_off + i * 4, new_end)
        changed += 1
        if len(samples) < 5:
            samples.append((i, yb, ye, yb + args.dst))

    print(f'{args.save.name}: rows={rows} changed={changed} skipped={skipped} '
          f'({args.src}y -> {args.dst}y)')
    for row, yb, ye, ne in samples:
        print(f'  row {row}: {yb}-{ye}  ->  {yb}-{ne}')

    if args.dry_run or not changed:
        print('  dry run / nothing to do, file unchanged')
        return

    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    backup = args.save.with_name(args.save.name + f'.bak-{stamp}')
    shutil.copy2(args.save, backup)
    write_cdb(str(args.save), bytes(data))
    print(f'  backup: {backup.name}')
    print(f'  written: {args.save}  ({len(read_cdb(str(args.save)))} bytes decompressed)')


if __name__ == '__main__':
    main()
