"""Build a local data pack for PCM2026 from the game's writable Default pack.

A pack is a folder under
    %APPDATA%\\Pro Cycling Manager 2026\\Mod\\<Name>\\
containing OfficialRelease.cdb (the game database) and, optionally,
OfficialLocal.cdb (text). The game scans that folder, validates both databases
and offers the pack in 经理模式 -> 游戏设置 -> 数据包列表.

usage:
  python tools/make_pack.py --name MyPack --spec packs/management.json
  python tools/make_pack.py --name MyPack --spec spec.json --no-localized-text
  python tools/make_pack.py --name MyPack --print-defaults

Spec format (JSON):
  {
    "description": "...",
    "edits": [
      {"table": "GAM_config", "column": "gene_f_punctureFrequency",
       "type": "float", "value": 1.6},
      {"table": "GAM_config", "column": "gene_i_countdownTeam",
       "type": "int", "value": 21},
      {"table": "DYN_sponsor", "column": "value_i_budget_max",
       "type": "int", "scale": 0.75}
    ]
  }
`value` writes row 0 only (config tables have a single meaningful row);
`scale` multiplies every row and requires an integer column.
"""
import argparse
import json
import shutil
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from cdb import read_cdb, write_cdb, parse_block, walk

AA = b'\xaa\xaa\xaa\xaa'
SENTINEL = 0xCCCCCCCC
DEFAULT_MOD_DIR = Path.home() / 'AppData/Roaming/Pro Cycling Manager 2026/Mod'


def columns_of(data, table_block):
    """Map column name -> (values_offset, row_count) for a table block."""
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


def tables_of(data):
    root = parse_block(data, 0)
    return {b.name: b for b in walk(root) if b.btype == 16 and b.name}


def encode(kind, value):
    if kind == 'float':
        return struct.unpack('<I', struct.pack('<f', float(value)))[0]
    if kind == 'bool':
        return 1 if value else 0
    return int(value)


def apply_edit(data, table_name, edit):
    tables = tables_of(data)
    if table_name not in tables:
        raise SystemExit(f'table {table_name} not found')
    cols = columns_of(data, tables[table_name])
    column = edit['column']
    if column not in cols:
        raise SystemExit(f'column {table_name}.{column} not found')
    off, rows = cols[column]
    kind = edit.get('type', 'int')

    if 'scale' in edit:
        factor = float(edit['scale'])
        changed = []
        for row in range(rows):
            at = off + row * 4
            old = struct.unpack_from('<I', data, at)[0]
            if old == SENTINEL:
                continue
            new = int(round(old * factor))
            struct.pack_into('<I', data, at, new & 0xFFFFFFFF)
            changed.append((row, old, new))
        return changed

    value = encode(kind, edit['value'])
    old = struct.unpack_from('<I', data, off)[0]
    struct.pack_into('<I', data, off, value)
    return [(0, old, value)]


def fmt(kind, bits):
    if kind == 'float':
        return f'{struct.unpack("<f", struct.pack("<I", bits))[0]:.3f}'
    return str(bits)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--name')
    ap.add_argument('--spec', type=Path)
    ap.add_argument('--default-dir', type=Path, default=DEFAULT_MOD_DIR / 'Default')
    ap.add_argument('--local-db', type=Path,
                    default=ROOT / 'build/payload/OfficialLocal.cdb',
                    help='localized OfficialLocal.cdb to embed (keeps Chinese text)')
    ap.add_argument('--no-localized-text', action='store_true')
    ap.add_argument('--print-defaults', action='store_true',
                    help='print GAM_config column values and exit')
    args = ap.parse_args()

    src_db = args.default_dir / 'OfficialRelease.cdb'
    if not src_db.is_file():
        raise SystemExit(f'not found: {src_db}')
    data = bytearray(read_cdb(str(src_db)))

    if args.print_defaults:
        tables = tables_of(data)
        cols = columns_of(data, tables['GAM_config'])
        for name, (off, rows) in cols.items():
            bits = struct.unpack_from('<I', data, off)[0]
            print(f'  {name:<40} rows={rows} value0={bits}')
        return

    if not args.name:
        raise SystemExit('--name required (or use --print-defaults)')
    spec = json.loads(args.spec.read_text(encoding='utf-8-sig')) if args.spec else {'edits': []}

    print(f'pack: {args.name}')
    for edit in spec.get('edits', []):
        changed = apply_edit(data, edit['table'], edit)
        kind = edit.get('type', 'int')
        detail = ', '.join(f'row{r}: {fmt(kind, o)} -> {fmt(kind, n)}{" (sentinel skip)" if False else ""}'
                           for r, o, n in changed[:3])
        print(f'  {edit["table"]}.{edit["column"]:<34} {detail}')

    dest = args.default_dir.parent / args.name
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(args.default_dir, dest)
    write_cdb(str(dest / 'OfficialRelease.cdb'), bytes(data))

    localized = args.local_db
    if not args.no_localized_text and localized.is_file():
        shutil.copy2(localized, dest / 'OfficialLocal.cdb')
        print(f'  embedded localized text: {localized}')
    else:
        print('  text: kept from Default (no localized copy embedded)')

    # verify the written database re-reads and still parses
    check = read_cdb(str(dest / 'OfficialRelease.cdb'))
    print(f'  written: {dest}  ({len(check)} bytes decompressed, '
          f'{len(tables_of(check))} tables)')


if __name__ == '__main__':
    main()
