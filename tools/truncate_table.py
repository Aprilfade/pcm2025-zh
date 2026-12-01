"""Truncate a CDB table to zero rows (used to clear the in-game inbox).

Every column keeps exactly one 0xCCCCCCCC sentinel slot, string/list blobs
become empty and the row count in the type-17 block goes to 0. Tables are
truncated from the highest offset downwards, and each column is rewritten as a
whole so no leftover bytes can break the 4-byte block alignment.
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

SENTINEL = 0xCCCCCCCC


def chain_to(root, start):
    def rec(blk, path):
        path = path + [blk]
        if blk.start == start:
            return path
        for c in blk.children:
            r = rec(c, path)
            if r:
                return r
        return None
    p = rec(root, [])
    assert p, "chain not found"
    return p


def grow(data, block_start, delta):
    if not delta:
        return
    root = parse_block(bytes(data), 0)
    for anc in chain_to(root, block_start):
        cur = struct.unpack_from('<I', data, anc.start + 4)[0]
        struct.pack_into('<I', data, anc.start + 4, cur + delta)


def table_block(data, name):
    root = parse_block(bytes(data), 0)
    return next(b for b in walk(root) if b.btype == 16 and b.name == name)


def truncate(data, name):
    tbl = table_block(data, name)
    meta17 = next(c for c in tbl.children if c.btype == 17)
    rows = struct.unpack_from('<I', data, meta17.payload_off)[0]
    container = next(c for c in tbl.children if c.btype == 18)
    field_names = [f.name for f in container.children if f.btype == 32 and f.name]
    print(f'{name}: rows={rows} columns={len(field_names)}')

    # one value per column -> sentinel only; blobs emptied; reverse order keeps offsets valid
    for fname in reversed(field_names):
        tbl = table_block(data, name)
        container = next(c for c in tbl.children if c.btype == 18)
        f = next(x for x in container.children if x.btype == 32 and x.name == fname)
        lengths = next((g for g in f.children if g.btype == 34), None)
        blob = next((g for g in f.children if g.btype == 35), None)

        if blob is not None:
            old_len = blob.payload_end - blob.payload_off
            new_payload = struct.pack('<I', 0)
            data[blob.payload_off:blob.payload_end] = new_payload
            grow(data, blob.start, len(new_payload) - old_len)

        tbl = table_block(data, name)
        container = next(c for c in tbl.children if c.btype == 18)
        f = next(x for x in container.children if x.btype == 32 and x.name == fname)
        lengths = next(g for g in f.children if g.btype == 34)
        old_len = lengths.payload_end - lengths.payload_off
        data[lengths.payload_off:lengths.payload_end] = struct.pack('<I', SENTINEL)
        grow(data, lengths.start, 4 - old_len)

    tbl = table_block(data, name)
    meta17 = next(c for c in tbl.children if c.btype == 17)
    struct.pack_into('<I', data, meta17.payload_off, 0)
    print(f'  -> 0 rows')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('save', type=Path)
    ap.add_argument('--tables', nargs='+', default=['DYN_news', 'DYN_news_tag'])
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()

    data = bytearray(read_cdb(str(args.save)))
    # truncate the table that sits later in the file first
    order = sorted(args.tables, key=lambda t: table_block(data, t).start, reverse=True)
    print('order:', order)

    for name in order:
        truncate(data, name)

    if args.dry_run:
        print('dry run, file unchanged')
        return

    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    backup = args.save.with_name(args.save.name + f'.bak-{stamp}')
    shutil.copy2(args.save, backup)
    write_cdb(str(args.save), bytes(data))
    print('backup:', backup.name)
    print('written:', args.save)

    check = read_cdb(str(args.save))
    root = parse_block(check, 0)
    tables = [b for b in walk(root) if b.btype == 16 and b.name]
    root_size = struct.unpack_from('<I', check, 4)[0]
    print(f'verify: tables={len(tables)} root={root_size} file={len(check)} ok={root_size == len(check)}')
    for name in order:
        tbl = next(b for b in walk(root) if b.btype == 16 and b.name == name)
        m = next(c for c in tbl.children if c.btype == 17)
        print(f'  {name}: rows={struct.unpack_from("<I", check, m.payload_off)[0]}')


if __name__ == '__main__':
    main()
