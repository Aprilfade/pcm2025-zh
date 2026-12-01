"""Boost the strongest riders of one country so it qualifies for national teams.

The game builds national teams from country strength = sum of its five best
riders' current ability; countries below roughly 380 never get a team. This
script raises that country's top riders' attributes and ability so it enters
the pool.

usage: python tools/boost_country.py <cdb> --country 25 --riders 8 --delta 18 [--dry-run]
"""
import argparse
import struct
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from cdb import read_cdb, write_cdb
from extract import table_columns

ATTRS = ['plain', 'mountain', 'medium_mountain', 'downhilling', 'cobble',
         'timetrial', 'prologue', 'sprint', 'acceleration', 'endurance',
         'resistance', 'recuperation', 'hill', 'baroudeur']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cdb', type=Path)
    ap.add_argument('--country', type=int, required=True)
    ap.add_argument('--riders', type=int, default=8)
    ap.add_argument('--delta', type=int, default=18)
    ap.add_argument('--ability', type=float, default=80.0)
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()

    raw = read_cdb(str(args.cdb))
    cols = {c['name']: c['values'] for c in table_columns(raw, 'DYN_cyclist')}
    reg = {c['name']: c['values'] for c in table_columns(raw, 'STA_region')}
    region_country = {reg['IDregion'][i]: reg['fkIDcountry'][i] for i in range(len(reg['IDregion']))}

    def ability(i):
        bits = cols['value_f_current_ability'][i]
        return struct.unpack('<f', struct.pack('<I', bits))[0]

    riders = []
    for i, r in enumerate(cols['fkIDregion']):
        if region_country.get(r) == args.country:
            riders.append((ability(i), i))
    riders.sort(reverse=True)
    picked = riders[:args.riders]
    print(f'{args.cdb.name}: found {len(riders)} riders from country {args.country}, '
          f'boosting top {len(picked)}')
    for a, i in picked:
        print(f'   row {i:<6} ability {a:5.1f}')

    # locate columns physically: re-read with raw offsets
    import cdb as cdbmod
    data = bytearray(raw)
    # build column offsets by walking the table ourselves
    from cdb import parse_block, walk
    AA = b'\xaa\xaa\xaa\xaa'
    root = parse_block(bytes(data), 0)
    table = None
    for b in walk(root):
        if b.btype == 16 and b.name == 'DYN_cyclist':
            table = b
            break
    offsets = {}
    for f in [b for b in walk(table) if b.btype == 32 and b.name]:
        lengths = None
        p = f.payload_off
        while p + 4 <= f.payload_end:
            if data[p:p + 4] == AA:
                c = parse_block(bytes(data), p)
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
            offsets[f.name] = lengths.payload_off

    changed = 0
    for a, i in picked:
        for attr in ATTRS:
            off = offsets[f'charac_i_{attr}'] + i * 4
            v = struct.unpack_from('<I', data, off)[0]
            if v >= 200:
                continue
            new = min(85, v + args.delta)
            if new != v:
                struct.pack_into('<I', data, off, new)
                changed += 1
        off = offsets['value_f_current_ability'] + i * 4
        struct.pack_into('<I', data, off, struct.unpack('<I', struct.pack('<f', args.ability))[0])
        changed += 1

    print(f'  changed {changed} values (delta=+{args.delta}, ability={args.ability})')
    if args.dry_run or not changed:
        print('  dry run, file unchanged')
        return
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    backup = args.cdb.with_name(args.cdb.name + f'.bak-{stamp}')
    shutil.copy2(args.cdb, backup)
    write_cdb(str(args.cdb), bytes(data))
    print(f'  backup: {backup.name}')
    print(f'  written: {args.cdb}')


if __name__ == '__main__':
    main()
