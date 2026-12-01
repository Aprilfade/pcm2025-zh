"""Edit a career save (CDB) with a backup, then verify it re-reads.

Career saves live at
    %APPDATA%\\Pro Cycling Manager 2026\\Cloud\\<steamid>\\Career_N.cdb
and are ordinary CDB files, so the same reader/writer used for the game
database works here.

usage:
  python tools/edit_save.py --save <Career_2.cdb> --print
  python tools/edit_save.py --save <Career_2.cdb> --spec packs/save-v1.json
  python tools/edit_save.py --save <Career_2.cdb> --spec ... --dry-run

Every write first copies the save to <save>.bak-<timestamp>. Writes are
verified by reading the file back and comparing the edited columns.
"""
import argparse
import json
import shutil
import struct
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from cdb import read_cdb, write_cdb, parse_block, walk

AA = b'\xaa\xaa\xaa\xaa'
SENTINEL = 0xCCCCCCCC


def tables_of(data):
    root = parse_block(data, 0)
    return {b.name: b for b in walk(root) if b.btype == 16 and b.name}


def columns_of(data, table_block):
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


def is_float_name(name):
    return name.startswith(('gene_f_', 'value_f_', 'game_f_', 'finan_f_'))


def show(kind, bits):
    if kind == 'float':
        return f'{struct.unpack("<f", struct.pack("<I", bits))[0]:.4f}'
    return str(bits)


def print_config(data):
    cols = columns_of(data, tables_of(data)['GAM_config'])
    for name, (off, rows) in cols.items():
        bits = struct.unpack_from('<I', data, off)[0]
        kind = 'float' if is_float_name(name) else 'int'
        print(f'  {name:<40} {show(kind, bits):>12}')


def apply(data, table, edit):
    tables = tables_of(data)
    if table not in tables:
        raise SystemExit(f'table {table} missing')
    cols = columns_of(data, tables[table])
    column = edit['column']
    if column not in cols:
        raise SystemExit(f'column {table}.{column} missing')
    off, rows = cols[column]
    row = int(edit.get('row', 0))
    if not 0 <= row < rows:
        raise SystemExit(f'row {row} out of range for {table}.{column} ({rows} rows)')
    kind = edit.get('type') or ('float' if is_float_name(column) else 'int')
    value = edit['value']
    encoded = (struct.unpack('<I', struct.pack('<f', float(value)))[0]
               if kind == 'float' else (1 if value is True else 0 if value is False else int(value)))
    at = off + row * 4
    old = struct.unpack_from('<I', data, at)[0]
    struct.pack_into('<I', data, at, encoded)
    return kind, old, encoded, row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--save', type=Path, required=True)
    ap.add_argument('--spec', type=Path)
    ap.add_argument('--print', action='store_true')
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()

    if not args.save.is_file():
        raise SystemExit(f'not found: {args.save}')
    data = bytearray(read_cdb(str(args.save)))

    if args.print or not args.spec:
        print(f'{args.save.name}: {len(data)} bytes decompressed')
        print_config(data)
        return

    spec = json.loads(args.spec.read_text(encoding='utf-8-sig'))
    print(f'{args.save.name}  <- {args.spec.name}')
    planned = []
    for edit in spec.get('edits', []):
        kind, old, new, row = apply(data, edit['table'], edit)
        print(f'  {edit["table"]}.{edit["column"]:<34} row={row:<5} '
              f'{show(kind, old):>10} -> {show(kind, new):>10}')
        planned.append((edit['table'], edit['column'], kind, new, row))

    if args.dry_run:
        print('  dry run: nothing written')
        return

    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    backup = args.save.with_name(args.save.name + f'.bak-{stamp}')
    shutil.copy2(args.save, backup)
    print(f'  backup: {backup.name}')

    write_cdb(str(args.save), bytes(data))
    check = read_cdb(str(args.save))
    names = tables_of(check)
    ok = True
    for table, column, kind, expected, row in planned:
        off, _ = columns_of(check, names[table])[column]
        got = struct.unpack_from('<I', check, off + row * 4)[0]
        if got != expected:
            ok = False
            print(f'  MISMATCH {table}.{column}: want {expected:#x} got {got:#x}')
    print(f'  written and re-read: {"OK" if ok else "FAILED"}'
          f'  ({len(check)} bytes decompressed)')


if __name__ == '__main__':
    main()
