"""Rewrite existing Chinese riders (names, attributes, age) in a career save.

Inserted riders are not shown by the game (they lack the aux rows the loader
joins on), so this rewrites riders that already exist instead.

String columns cannot be patched per row in place: the blob stores the strings
back to back and each row's offset is the running sum of the length array, so
changing one length shifts every following row. Each modified string column is
therefore rebuilt as a whole (new blob, new length array, block sizes fixed up).
"""
import argparse
import random
import struct
import sys
import shutil
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from cdb import read_cdb, write_cdb, parse_block, walk
from extract import table_columns

CHINA_REGION = 2501
NAMES = ["Wei", "Qiang", "Lei", "Jun", "Yang", "Yong", "Jie", "Tao", "Ming", "Chao",
         "Feng", "Peng", "Hao", "Yu", "Hui", "Bin", "Chen", "Yan", "Jian", "Bo",
         "Gang", "Yi", "Kai", "Xiang", "Nan", "Rui", "Zhe", "Ran", "Xuan"]
LKY_FIRST = "Kai"
ATTRS = ["plain", "mountain", "medium_mountain", "downhilling", "cobble",
         "timetrial", "prologue", "sprint", "acceleration", "endurance",
         "resistance", "recuperation", "hill", "baroudeur"]

random.seed(20261129)


def fbits(x):
    return struct.unpack("<I", struct.pack("<f", x))[0]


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


def table_parts(data, table_name):
    root = parse_block(bytes(data), 0)
    table = next(b for b in walk(root) if b.btype == 16 and b.name == table_name)
    meta17 = next(c for c in table.children if c.btype == 17)
    rows = struct.unpack_from("<I", data, meta17.payload_off)[0]
    container = next(c for c in table.children if c.btype == 18)
    fields = {f.name: f for f in container.children if f.btype == 32 and f.name}
    return root, table, container, fields, rows, meta17


def read_strings(data, table_name, column):
    root, table, container, fields, rows, meta17 = table_parts(data, table_name)
    f = fields[column]
    lv = next(g for g in f.children if g.btype == 34)
    blob = next(g for g in f.children if g.btype == 35)
    lens = list(struct.unpack_from(f"<{rows + 1}I", data, lv.payload_off))[:rows]
    size = struct.unpack_from("<I", data, blob.payload_off)[0]
    raw = data[blob.payload_off + 4: blob.payload_off + 4 + size]
    out, off = [], 0
    for ln in lens:
        out.append(raw[off:off + ln - 1].decode("utf-8", "replace") if ln else "")
        off += ln
    return out


def rebuild_string_column(data, table_name, column, new_values):
    """new_values: {row_index: text}. Rebuilds the whole blob and length array."""
    root, table, container, fields, rows, meta17 = table_parts(data, table_name)
    f = fields[column]
    lv = next(g for g in f.children if g.btype == 34)
    blob = next(g for g in f.children if g.btype == 35)
    old_size = struct.unpack_from("<I", data, blob.payload_off)[0]
    old_region_start = blob.payload_off + 4
    old_region_end = old_region_start + old_size

    strings = read_strings(data, table_name, column)
    for idx, text in new_values.items():
        strings[idx] = text
    payload = b"".join(s.encode("utf-8") + b"\x00" for s in strings)
    new_size = len(payload)
    # keep the inserted length a multiple of 4 so following blocks stay aligned
    pad = (old_size - new_size) % 4
    delta = new_size + pad - old_size

    data[old_region_start:old_region_end] = payload + b"\x00" * pad
    root, table, container, fields, rows, meta17 = table_parts(data, table_name)
    f = fields[column]
    lv = next(g for g in f.children if g.btype == 34)
    blob = next(g for g in f.children if g.btype == 35)
    struct.pack_into("<I", data, blob.payload_off, new_size)
    if delta:
        root = parse_block(bytes(data), 0)
        for anc in chain_to(root, blob.start):
            cur = struct.unpack_from("<I", data, anc.start + 4)[0]
            struct.pack_into("<I", data, anc.start + 4, cur + delta)
    root, table, container, fields, rows, meta17 = table_parts(data, table_name)
    lv = next(g for g in fields[column].children if g.btype == 34)
    for i, s in enumerate(strings):
        struct.pack_into("<I", data, lv.payload_off + i * 4, len(s.encode("utf-8")) + 1)


def set_int(data, table_name, column, row_idx, value):
    root, table, container, fields, rows, meta17 = table_parts(data, table_name)
    lv = next(g for g in fields[column].children if g.btype == 34)
    struct.pack_into("<I", data, lv.payload_off + row_idx * 4, int(value) & 0xFFFFFFFF)


def read_ints(data, table_name, column):
    root, table, container, fields, rows, meta17 = table_parts(data, table_name)
    lv = next(g for g in fields[column].children if g.btype == 34)
    return list(struct.unpack_from(f"<{rows}I", data, lv.payload_off))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('save', type=Path)
    ap.add_argument('--count', type=int, default=30)
    ap.add_argument('--age', type=int, default=18)
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()

    data = bytearray(read_cdb(str(args.save)))
    cfg = {c["name"]: c["values"] for c in table_columns(bytes(data), "GAM_config")}
    year = cfg["gene_i_date"][0] // 10000
    birth = (year - args.age) * 10000 + 101
    print(f"in-game year {year}, age {args.age} -> birthdate {birth}")

    ids = read_ints(data, "DYN_cyclist", "IDcyclist")
    last = read_strings(data, "DYN_cyclist", "gene_sz_lastname")
    regions = read_ints(data, "DYN_cyclist", "fkIDregion")
    teams = read_ints(data, "DYN_cyclist", "fkIDteam")
    abilities = read_ints(data, "DYN_cyclist", "value_f_current_ability")

    def ability(v):
        return struct.unpack("<f", struct.pack("<I", v))[0]

    pool = [i for i in range(len(ids))
            if regions[i] == CHINA_REGION and teams[i] != 0 and last[i] != "Liu"]
    pool.sort(key=lambda i: ability(abilities[i]), reverse=True)
    targets = pool[:args.count]
    print(f"chinese riders in teams: {len(pool)}, rewriting {len(targets)}")

    new_last, new_first, new_full, new_sound = {}, {}, {}, {}
    for n, idx in enumerate(targets):
        is_lky = (n == args.count - 1)
        family = "LKY" if is_lky else "Liu"
        given = LKY_FIRST if is_lky else NAMES[n % len(NAMES)]
        print(f"  row {idx} id={ids[idx]}: {last[idx]!r} -> {family} {given}"
              f"{'  [all 85]' if is_lky else ''}")
        new_last[idx] = family
        new_first[idx] = given
        new_full[idx] = f"{family} {given[0]}."
        new_sound[idx] = f"{family}_{given}"
        if args.dry_run:
            continue
        for attr in ATTRS:
            set_int(data, "DYN_cyclist", f"charac_i_{attr}", idx, 85 if is_lky else random.randint(80, 85))
            set_int(data, "DYN_cyclist", f"limit_i_{attr}", idx, 85)
        set_int(data, "DYN_cyclist", "value_f_current_ability", idx,
                fbits(85.0) if is_lky else fbits(float(random.randint(80, 85))))
        set_int(data, "DYN_cyclist", "value_f_potentiel", idx,
                fbits(92.0) if is_lky else fbits(float(random.randint(87, 92))))
        set_int(data, "DYN_cyclist", "gene_i_birthdate", idx, birth)

    if args.dry_run:
        print("dry run, file unchanged")
        return

    for column, values in (("gene_sz_lastname", new_last),
                           ("gene_sz_firstname", new_first),
                           ("gene_sz_firstlastname", new_full),
                           ("gene_sz_soundname", new_sound)):
        rebuild_string_column(data, "DYN_cyclist", column, values)

    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    backup = args.save.with_name(args.save.name + f'.bak-{stamp}')
    shutil.copy2(args.save, backup)
    write_cdb(str(args.save), bytes(data))
    print("backup:", backup.name)
    print("written:", args.save)

    check = read_cdb(str(args.save))
    root = parse_block(check, 0)
    print("tables:", len([b for b in walk(root) if b.btype == 16 and b.name]),
          " root:", struct.unpack_from("<I", check, 4)[0], " file:", len(check))


if __name__ == '__main__':
    main()
