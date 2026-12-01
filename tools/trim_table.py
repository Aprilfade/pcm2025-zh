"""Trim a CDB table down to the last N rows.

Deleting every row made DBS_CDatabaseData::Load crash (it writes through a
column pointer that is never allocated for an empty table), so this keeps a
small tail instead of going to zero.

Rebuilds each column as a whole: value/int arrays are replaced with the kept
values plus the 0xCCCCCCCC sentinel, string and list blobs are re-concatenated
from the kept rows. Block sizes are fixed up so every insert/remove keeps the
file 4-byte aligned.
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


def table_parts(data, name):
    root = parse_block(bytes(data), 0)
    table = next(b for b in walk(root) if b.btype == 16 and b.name == name)
    meta17 = next(c for c in table.children if c.btype == 17)
    rows = struct.unpack_from('<I', data, meta17.payload_off)[0]
    container = next(c for c in table.children if c.btype == 18)
    fields = {f.name: f for f in container.children if f.btype == 32 and f.name}
    return table, container, fields, rows, meta17


def read_ints(data, name, column):
    table, container, fields, rows, meta17 = table_parts(data, name)
    lv = next(g for g in fields[column].children if g.btype == 34)
    return list(struct.unpack_from(f'<{rows}I', data, lv.payload_off))


def read_strings(data, name, column):
    table, container, fields, rows, meta17 = table_parts(data, name)
    f = fields[column]
    lv = next(g for g in f.children if g.btype == 34)
    blob = next(g for g in f.children if g.btype == 35)
    lens = list(struct.unpack_from(f'<{rows + 1}I', data, lv.payload_off))[:rows]
    size = struct.unpack_from('<I', data, blob.payload_off)[0]
    raw = data[blob.payload_off + 4: blob.payload_off + 4 + size]
    out, off = [], 0
    for ln in lens:
        out.append(bytes(raw[off:off + ln - 1]) if ln else b'')
        off += ln
    return out


def read_lists(data, name, column):
    table, container, fields, rows, meta17 = table_parts(data, name)
    f = fields[column]
    lv = next(g for g in f.children if g.btype == 34)
    blob = next(g for g in f.children if g.btype == 35)
    counts = list(struct.unpack_from(f'<{rows + 1}I', data, lv.payload_off))[:rows]
    size = struct.unpack_from('<I', data, blob.payload_off)[0]
    raw = data[blob.payload_off + 4: blob.payload_off + 4 + size]
    out, off = [], 0
    for cnt in counts:
        out.append([struct.unpack_from('<I', raw, off + 4 * i)[0] for i in range(cnt)])
        off += 4 * cnt
    return out


def column_kind(data, name, column):
    table, container, fields, rows, meta17 = table_parts(data, name)
    f = fields[column]
    code = next((g for g in f.children if g.btype == 36), None)
    cv = struct.unpack_from('<I', data, code.payload_off)[0] if code else None
    blob = next((g for g in f.children if g.btype == 35), None)
    if cv == 113:
        return 'list'
    if blob is not None:
        return 'str'
    return 'int'


def replace_blob(data, name, column, payload, exact_size):
    """Replace the whole blob payload; pad so the block delta stays 4-aligned."""
    table, container, fields, rows, meta17 = table_parts(data, name)
    f = fields[column]
    blob = next(g for g in f.children if g.btype == 35)
    old_len = blob.payload_end - blob.payload_off
    new_len = 4 + len(payload)
    pad = (old_len - new_len) % 4
    body = struct.pack('<I', exact_size) + payload + b'\x00' * pad
    data[blob.payload_off:blob.payload_end] = body
    grow(data, blob.start, len(body) - old_len)


def replace_array(data, name, column, row_values):
    table, container, fields, rows, meta17 = table_parts(data, name)
    f = fields[column]
    lv = next(g for g in f.children if g.btype == 34)
    old_len = lv.payload_end - lv.payload_off
    body = struct.pack(f'<{len(row_values) + 1}I', *row_values, SENTINEL)
    data[lv.payload_off:lv.payload_end] = body
    grow(data, lv.start, len(body) - old_len)


def trim(data, name, keep):
    table, container, fields, rows, meta17 = table_parts(data, name)
    print(f'{name}: rows={rows} -> keeping {len(keep)}')
    cols = list(fields.keys())
    for fname in reversed(cols):
        kind = column_kind(data, name, fname)
        if kind == 'str':
            values = read_strings(data, name, fname)
            kept = [values[i] for i in keep]
            payload = b''.join(v + b'\x00' for v in kept)
            exact = sum(len(v) + 1 for v in kept)
            replace_blob(data, name, fname, payload, exact)
            replace_array(data, name, fname, [len(v) + 1 for v in kept])
        elif kind == 'list':
            values = read_lists(data, name, fname)
            kept = [values[i] for i in keep]
            payload = b''.join(b''.join(struct.pack('<I', x) for x in lst) for lst in kept)
            replace_blob(data, name, fname, payload, len(payload))
            replace_array(data, name, fname, [len(lst) for lst in kept])
        else:
            values = read_ints(data, name, fname)
            replace_array(data, name, fname, [values[i] for i in keep])

    table, container, fields, rows, meta17 = table_parts(data, name)
    struct.pack_into('<I', data, meta17.payload_off, len(keep))
    print(f'  -> {len(keep)} rows')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('save', type=Path)
    ap.add_argument('--tables', nargs='+', default=['DYN_news', 'DYN_news_tag'])
    ap.add_argument('--keep-last', type=int, default=20)
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()

    data = bytearray(read_cdb(str(args.save)))

    # clear the big tag table entirely? no: keep tags that belong to kept news
    news_ids = read_ints(data, 'DYN_news', 'IDnews') if 'DYN_news' in args.tables else []
    keep_news = list(range(max(0, len(news_ids) - args.keep_last), len(news_ids)))
    kept_news_ids = {news_ids[i] for i in keep_news}

    order = sorted(args.tables, key=lambda t: table_parts(data, t)[0].start, reverse=True)
    print('order:', order)

    for name in order:
        if name == 'DYN_news':
            trim(data, name, keep_news)
        elif name == 'DYN_news_tag':
            fk = read_ints(data, name, 'fkIDnews')
            keep = [i for i, v in enumerate(fk) if v in kept_news_ids]
            trim(data, name, keep)
        else:
            rows = table_parts(data, name)[3]
            trim(data, name, list(range(max(0, rows - args.keep_last), rows)))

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
        table, container, fields, rows, meta17 = table_parts(check, name)
        print(f'  {name}: rows={rows}')


if __name__ == '__main__':
    main()
