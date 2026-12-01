"""Boost AI riders' attributes in a career save (single-player difficulty tuning).

usage:
  python tools/boost_ai.py <Career_x.cdb> --player-team 265 --delta 6 [--cap 85] [--dry-run]
  python tools/boost_ai.py <Career_x.cdb> --player-team 265 --top 40      (only best N riders)

Attributes live in DYN_cyclist.charac_i_* as plain ints. The game clamps the
effective value at 85, so values above --cap are pointless.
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
ATTRS = ['plain', 'mountain', 'medium_mountain', 'downhilling', 'cobble',
         'timetrial', 'prologue', 'sprint', 'acceleration', 'endurance',
         'resistance', 'recuperation', 'hill', 'baroudeur']
SENTINEL = 0xCCCCCCCC


def columns(data, table_block):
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
    ap.add_argument('--player-team', type=int, required=True)
    ap.add_argument('--delta', type=int, default=6)
    ap.add_argument('--cap', type=int, default=85)
    ap.add_argument('--top', type=int, help='only boost the N strongest AI riders')
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()

    data = bytearray(read_cdb(str(args.save)))
    root = parse_block(bytes(data), 0)
    tables = {b.name: b for b in walk(root) if b.btype == 16 and b.name}
    cols = columns(bytes(data), tables['DYN_cyclist'])
    _, rows = cols['charac_i_plain']
    team_off = cols['fkIDteam'][0]

    ai_rows = [i for i in range(rows)
               if struct.unpack_from('<I', data, team_off + i * 4)[0] != args.player_team]
    if args.top:
        def score(i):
            total = 0
            for a in ATTRS:
                v = struct.unpack_from('<I', data, cols[f'charac_i_{a}'][0] + i * 4)[0]
                if v < SENTINEL and v < 200:
                    total += v
            return total
        ai_rows.sort(key=score, reverse=True)
        ai_rows = ai_rows[:args.top]

    changed = 0
    before_sum = after_sum = 0
    count = 0
    for i in ai_rows:
        touched = False
        for a in ATTRS:
            off = cols[f'charac_i_{a}'][0] + i * 4
            v = struct.unpack_from('<I', data, off)[0]
            if v >= SENTINEL or v >= 200:
                continue
            before_sum += v
            new = min(args.cap, v + args.delta)
            if new != v:
                struct.pack_into('<I', data, off, new)
                touched = True
            after_sum += new
            count += 1
        if touched:
            changed += 1

    print(f'{args.save.name}: AI riders={len(ai_rows)} boosted={changed} '
          f'values={count} delta=+{args.delta} cap={args.cap}')
    if count:
        print(f'  average attribute: {before_sum / count:.1f} -> {after_sum / count:.1f}')

    if args.dry_run or not changed:
        print('  dry run / nothing to do, file unchanged')
        return

    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    backup = args.save.with_name(args.save.name + f'.bak-{stamp}')
    shutil.copy2(args.save, backup)
    write_cdb(str(args.save), bytes(data))
    print(f'  backup: {backup.name}')
    print(f'  written: {args.save}')


if __name__ == '__main__':
    main()
