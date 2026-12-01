"""Append one row to a CDB table (re-parsing between every insertion).

Layout facts (verified on PCM2026 saves):
  * a type-17 block holds the row count in its first u32,
  * every column has a type-34 array with row_count+1 entries; the last one is
    a 0xCCCCCCCC sentinel that must stay,
  * string columns also carry a type-35 blob of NUL-terminated strings; their
    type-34 entries are the byte lengths (NUL included).

Appending: insert one u32 before each column's sentinel, append the string to
the string blobs, and bump the row count. Because every insert shifts the
following bytes, the file is re-parsed before each single insertion so block
offsets and ancestor chains are always current.
"""
import argparse
import json
import struct
import sys
import shutil
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from cdb import read_cdb, write_cdb, parse_block, walk


def find_table(root, name):
    for b in walk(root):
        if b.btype == 16 and b.name == name:
            return b
    raise SystemExit(f'table {name} not found')


def chain(root, target_start):
    def rec(blk, path):
        path = path + [blk]
        if blk.start == target_start:
            return path
        for c in blk.children:
            r = rec(c, path)
            if r:
                return r
        return None
    p = rec(root, [])
    assert p, f'chain to {target_start:#x} not found'
    return p


def field_parts(data, table_name, column):
    root = parse_block(bytes(data), 0)
    table = find_table(root, table_name)
    container = next(c for c in table.children if c.btype == 18)
    f = next(c for c in container.children if c.btype == 32 and c.name == column)
    lengths = next(g for g in f.children if g.btype == 34)
    blob = next((g for g in f.children if g.btype == 35), None)
    meta17 = next(c for c in table.children if c.btype == 17)
    return root, meta17, f, lengths, blob


def insert_and_grow(data, pos, raw, block_start):
    """Insert raw at pos and grow the block at block_start plus its ancestors."""
    data[pos:pos] = raw
    root = parse_block(bytes(data), 0)
    path = chain(root, block_start)
    for anc in path:
        cur = struct.unpack_from('<I', data, anc.start + 4)[0]
        struct.pack_into('<I', data, anc.start + 4, cur + len(raw))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cdb', type=Path)
    ap.add_argument('--table', required=True)
    ap.add_argument('--values', type=Path, required=True)
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()

    data = bytearray(read_cdb(str(args.cdb)))
    root = parse_block(bytes(data), 0)
    table = find_table(root, args.table)
    meta17 = next(c for c in table.children if c.btype == 17)
    rows = struct.unpack_from('<I', data, meta17.payload_off)[0]
    container = next(c for c in table.children if c.btype == 18)
    columns = {c.name: c for c in container.children if c.btype == 32 and c.name}

    values = json.loads(args.values.read_text(encoding='utf-8-sig'))
    missing = set(columns) - set(values)
    assert not missing, f'columns without a value: {sorted(missing)}'
    print(f'{args.table}: rows={rows} -> {rows + 1} (new row index {rows})')

    # 1) strings first (they grow the blobs), then every column gets its value
    for name, value in values.items():
        root, meta17, f, lengths, blob = field_parts(data, args.table, name)
        if blob is None:
            continue
        old_size = struct.unpack_from('<I', data, blob.payload_off)[0]
        pos = blob.payload_off + 4 + old_size
        text = str(value).encode('utf-8') + b'\x00'
        pad = (-len(text)) % 4
        raw = text + b'\x00' * pad
        data[pos:pos] = raw
        # blob internal size counts the string bytes only
        struct.pack_into('<I', data, blob.payload_off, old_size + len(text))
        # blob block size and ancestors grow by the padded amount
        root = parse_block(bytes(data), 0)
        path = chain(root, blob.start)
        for anc in path:
            cur = struct.unpack_from('<I', data, anc.start + 4)[0]
            struct.pack_into('<I', data, anc.start + 4, cur + len(raw))
        print(f'   {name} (str) = {value!r}')

    for name, value in values.items():
        root, meta17, f, lengths, blob = field_parts(data, args.table, name)
        arr_end = lengths.payload_end - 4          # sentinel slot position
        stored = len(str(value).encode('utf-8')) + 1 if blob is not None else int(value)
        raw = struct.pack('<I', stored)
        data[arr_end:arr_end] = raw
        root = parse_block(bytes(data), 0)
        path = chain(root, lengths.start)
        for anc in path:
            cur = struct.unpack_from('<I', data, anc.start + 4)[0]
            struct.pack_into('<I', data, anc.start + 4, cur + len(raw))
        print(f'   {name} (array) = {stored}')

    # 2) row count
    root = parse_block(bytes(data), 0)
    table = find_table(root, args.table)
    meta17 = next(c for c in table.children if c.btype == 17)
    struct.pack_into('<I', data, meta17.payload_off, rows + 1)

    if args.dry_run:
        print('  dry run, file unchanged')
        return

    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    backup = args.cdb.with_name(args.cdb.name + f'.bak-{stamp}')
    shutil.copy2(args.cdb, backup)
    write_cdb(str(args.cdb), bytes(data))
    print(f'  backup: {backup.name}')
    print(f'  written: {args.cdb}')

    check = read_cdb(str(args.cdb))
    r2 = parse_block(check, 0)
    t2 = find_table(r2, args.table)
    m2 = next(c for c in t2.children if c.btype == 17)
    n2 = struct.unpack_from('<I', check, m2.payload_off)[0]
    root_size = struct.unpack_from('<I', check, 4)[0]
    print(f'  re-read: rows={n2}  root={root_size}  file={len(check)}')
    assert n2 == rows + 1
    assert root_size == len(check), 'root size does not match file length'


if __name__ == '__main__':
    main()
