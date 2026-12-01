"""Contract-length statistics from a career save.

Years are stored as fixed point (year * 65536), so length = round(end - begin).

usage: python tools/contract_stats.py <Career_x.cdb> [top]
"""
import struct
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from cdb import read_cdb, parse_block, walk

AA = b'\xaa\xaa\xaa\xaa'
SENTINEL = 0xCCCCCCCC
MAX_YEAR = 2100


def table_columns(data, table_block):
    out = {}
    for f in [b for b in walk(table_block) if b.btype == 32 and b.name]:
        lengths = blob = None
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
                if c.btype == 35 and blob is None:
                    blob = c
                    p = c.payload_end
                    continue
                break
            nxt = data.find(AA, p + 1, f.payload_end)
            if nxt < 0:
                break
            p = nxt
        entry = {}
        if lengths is not None:
            n = (lengths.payload_end - lengths.payload_off) // 4
            entry['vals'] = list(struct.unpack_from(f'<{n}I', data, lengths.payload_off))
        if blob is not None:
            size = struct.unpack_from('<I', data, blob.payload_off)[0]
            raw = data[blob.payload_off + 4: blob.payload_off + 4 + size]
            entry['strings'] = [s.decode('utf-8', 'replace') for s in raw.split(b'\x00') if s]
        out[f.name] = entry
    return out


def main():
    data = read_cdb(sys.argv[1])
    root = parse_block(data, 0)
    tables = {b.name: b for b in walk(root) if b.btype == 16 and b.name}
    con = table_columns(data, tables['DYN_contract_cyclist'])
    begin = con['iYearBegin']['vals']
    end = con['iYearEnd']['vals']
    active = con.get('gene_b_active_contract', {}).get('vals')

    lengths = Counter()
    skipped = 0
    for i in range(min(len(begin), len(end))):
        b, e = begin[i], end[i]
        if b in (SENTINEL, 0, 0xFFFFFFFF) or e in (SENTINEL, 0, 0xFFFFFFFF):
            skipped += 1
            continue
        if e < b or b < 1990 or e > MAX_YEAR:
            skipped += 1
            continue
        years = int(e - b)
        if not 1 <= years <= 10:
            skipped += 1
            continue
        lengths[years] += 1

    total = sum(lengths.values())
    print(f'{Path(sys.argv[1]).name}: {len(begin)} contract rows, {total} usable, {skipped} skipped')
    print(f'{"years":>6}{"count":>8}{"share":>9}')
    for y in sorted(lengths):
        print(f'{y:>6}{lengths[y]:>8}{lengths[y] / total * 100:>8.1f}%')
    if total:
        avg = sum(y * n for y, n in lengths.items()) / total
        print(f'\nmean length: {avg:.2f} years')
        short = sum(n for y, n in lengths.items() if y <= 2)
        long_ = sum(n for y, n in lengths.items() if y >= 4)
        print(f'<=2y: {short / total * 100:.1f}%   >=4y: {long_ / total * 100:.1f}%')


if __name__ == '__main__':
    main()
