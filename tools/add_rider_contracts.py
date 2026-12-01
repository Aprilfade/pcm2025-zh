"""Attach contracts for the 30 newly added Chinese riders."""
import struct
import sys
import shutil
from pathlib import Path

ROOT = Path(r"D:\Desktop\work\pcm2026-汉化")
sys.path.insert(0, str(ROOT / "tools"))
from cdb import read_cdb, write_cdb, parse_block, walk

SAVE = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(
    r"C:\Users\ice\AppData\Roaming\Pro Cycling Manager 2026\Cloud\76561198399095160\Career_2.cdb")
TABLE = "DYN_contract_cyclist"
RIDERS = list(range(18881, 18911))
TEAMS = [219, 381, 446]


def locate(data):
    root = parse_block(bytes(data), 0)
    table = next(b for b in walk(root) if b.btype == 16 and b.name == TABLE)
    meta17 = next(c for c in table.children if c.btype == 17)
    rows = struct.unpack_from("<I", data, meta17.payload_off)[0]
    container = next(c for c in table.children if c.btype == 18)
    fields = {f.name: f for f in container.children if f.btype == 32 and f.name}
    return table, container, fields, rows, meta17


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
    root = parse_block(bytes(data), 0)
    for anc in chain_to(root, block_start):
        cur = struct.unpack_from("<I", data, anc.start + 4)[0]
        struct.pack_into("<I", data, anc.start + 4, cur + delta)


def append_int_row(data, values):
    table, container, fields, rows, meta17 = locate(data)
    for name, val in values.items():
        table, container, fields, rows, meta17 = locate(data)
        f = fields[name]
        lv = next(g for g in f.children if g.btype == 34)
        pos = lv.payload_end - 4
        data[pos:pos] = struct.pack("<I", int(val) & 0xFFFFFFFF)
        grow(data, lv.start, 4)
    table, container, fields, rows, meta17 = locate(data)
    struct.pack_into("<I", data, meta17.payload_off, rows + 1)


def main():
    data = bytearray(read_cdb(str(SAVE)))
    table, container, fields, rows, meta17 = locate(data)
    print(f"{TABLE}: rows={rows}")
    ids_off = next(g for g in fields["IDcontract_cyclist"].children if g.btype == 34).payload_off
    ids = list(struct.unpack_from(f"<{rows + 1}I", data, ids_off))
    next_id = max(i for i in ids if i < 0xCCCCCCCC) + 1
    print("new contract ids from", next_id)

    for n, rider in enumerate(RIDERS):
        vals = {
            "IDcontract_cyclist": next_id + n,
            "fkIDcyclist": rider,
            "fkIDteam": TEAMS[n % len(TEAMS)],
            "fkIDprevteam": 0,
            "finan_i_period_wage": 1,
            "iYearBegin": 2030,
            "iYearEnd": 2031,
            "gene_b_active_contract": 1,
            "iRole": 6,
            "gene_i_hierarchy": 40,
            "gene_bitfield_group": 13,
        }
        append_int_row(data, vals)
        if (n + 1) % 10 == 0:
            print(f"  {n+1}/30 contracts")

    stamp = "20261129-contracts"
    backup = SAVE.with_name(SAVE.name + f".bak-{stamp}")
    shutil.copy2(SAVE, backup)
    write_cdb(str(SAVE), bytes(data))
    print("backup:", backup.name)
    print("written:", SAVE)

    check = read_cdb(str(SAVE))
    root = parse_block(check, 0)
    t2 = next(b for b in walk(root) if b.btype == 16 and b.name == TABLE)
    m2 = next(c for c in t2.children if c.btype == 17)
    n2 = struct.unpack_from("<I", check, m2.payload_off)[0]
    root_size = struct.unpack_from("<I", check, 4)[0]
    print(f"re-read rows={n2} root={root_size} file={len(check)} ok={root_size == len(check)}")


if __name__ == "__main__":
    main()
