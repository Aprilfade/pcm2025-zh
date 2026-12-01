"""Print team sponsor budgets from a career save.

usage: python tools/dump_budgets.py <Career_x.cdb> [top]
"""
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from cdb import read_cdb, parse_block, walk

AA = b'\xaa\xaa\xaa\xaa'
SENTINEL = {0xCCCCCCCC, 0xFFFFFFFF}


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
        entry = dict(vals=None, strings=None)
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
    path = Path(sys.argv[1])
    top = int(sys.argv[2]) if len(sys.argv) > 2 else 20
    data = read_cdb(str(path))
    root = parse_block(data, 0)
    tables = {b.name: b for b in walk(root) if b.btype == 16 and b.name}

    teams = table_columns(data, tables['DYN_team'])
    sponsors = table_columns(data, tables['DYN_team_sponsor'])
    sponsor_master = table_columns(data, tables['DYN_sponsor'])

    team_name = {}
    for tid, name in zip(teams['IDteam']['vals'], teams['gene_sz_name']['strings'] or []):
        team_name[tid] = name

    budgets = {}
    rows = sponsors['IDteam_sponsor']['vals']
    for i in range(len(rows)):
        tid = sponsors['fkIDteam']['vals'][i]
        val = sponsors['value_i_budget']['vals'][i]
        if val in SENTINEL:
            continue
        budgets[tid] = budgets.get(tid, 0) + val

    print(f'{path.name}: {len(budgets)} teams with a sponsor budget')
    ranked = sorted(budgets.items(), key=lambda kv: -kv[1])
    print(f'{"team":<34}{"budget":>14}')
    for tid, total in ranked[:top]:
        print(f'{team_name.get(tid, "#" + str(tid)):<34}{total:>14,}')
    if ranked:
        values = [v for _, v in ranked]
        print(f'\nmax={max(values):,}  min={min(values):,}  over-cap(12M)={sum(1 for v in values if v > 12_000_000)}')
    cap = sponsor_master['value_i_budget_max']['vals']
    real = sorted(v for v in cap if v not in SENTINEL)
    if real:
        print(f'sponsor cap column: {len(real)} real values, max={max(real):,}')


if __name__ == '__main__':
    main()
