"""Add 30 Chinese riders (English names, all attributes 85, age 18) to a save.

Requires the game to be CLOSED: if PCM is running it rewrites the save from
memory when it exits and the inserted rows are lost.

Riders are spread over the three Chinese teams in the save and get matching
DYN_contract_cyclist rows so they appear on the rosters.
"""
import random
import struct
import sys
import shutil
from pathlib import Path

ROOT = Path(r"D:\Desktop\work\pcm2026-汉化")
sys.path.insert(0, str(ROOT / "tools"))
from cdb import read_cdb, write_cdb, parse_block, walk

SAVE = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(
    r"C:\Users\ice\AppData\Roaming\Pro Cycling Manager 2026\Cloud\76561198399095160\Career_2.cdb")
TABLE = "DYN_cyclist"
TEAMS = [219, 381, 446]
COUNT = 30
NAMES = ["Wei", "Qiang", "Lei", "Jun", "Yang", "Yong", "Jie", "Tao", "Ming", "Chao",
         "Feng", "Peng", "Hao", "Yu", "Hui", "Bin", "Chen", "Yan", "Jian", "Bo",
         "Gang", "Yi", "Kai", "Xiang", "Nan", "Rui", "Zhe", "Ran", "Xuan", "LKY"]
BIRTH_YEAR = 2012          # 2030 season -> age 18
ABILITY = 85.0
POTENTIAL = 92.0
LIMIT = 85

random.seed(20261129)


def parts(data, f):
    lengths = next((g for g in f.children if g.btype == 34), None)
    blob = next((g for g in f.children if g.btype == 35), None)
    code = next((g for g in f.children if g.btype == 36), None)
    cv = struct.unpack_from("<I", data, code.payload_off)[0] if code else None
    kind = "list" if cv == 113 else ("str" if blob is not None else "int")
    return lengths, blob, kind


def locate(data, table_name=TABLE):
    root = parse_block(bytes(data), 0)
    table = next(b for b in walk(root) if b.btype == 16 and b.name == table_name)
    meta17 = next(c for c in table.children if c.btype == 17)
    rows = struct.unpack_from("<I", data, meta17.payload_off)[0]
    container = next(c for c in table.children if c.btype == 18)
    fields = {f.name: f for f in container.children if f.btype == 32 and f.name}
    return table, container, fields, rows, meta17


def read_row(data, fields, rows, idx):
    out = {}
    for name, f in fields.items():
        lengths, blob, kind = parts(data, f)
        arr = list(struct.unpack_from(f"<{rows + 1}I", data, lengths.payload_off))
        if kind == "int":
            out[name] = ("int", arr[idx])
        elif kind == "str":
            size = struct.unpack_from("<I", data, blob.payload_off)[0]
            raw = data[blob.payload_off + 4: blob.payload_off + 4 + size]
            off = sum(arr[:idx])
            ln = arr[idx]
            out[name] = ("str", raw[off:off + ln - 1].decode("utf-8", "replace") if ln else "")
        else:
            size = struct.unpack_from("<I", data, blob.payload_off)[0]
            raw = data[blob.payload_off + 4: blob.payload_off + 4 + size]
            off = 4 * sum(arr[:idx])
            cnt = arr[idx]
            items = list(struct.unpack_from(f"<{cnt}I", raw, off)) if cnt else []
            out[name] = ("list", items)
    return out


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


def append_row(data, table_name, values):
    """values: {column: (kind, value)}; appends one row, returns new row count."""
    # strings
    for name, (kind, val) in values.items():
        if kind != "str":
            continue
        table, container, fields, rows, meta17 = locate(data, table_name)
        f = fields[name]
        lengths, blob, _ = parts(data, f)
        old = struct.unpack_from("<I", data, blob.payload_off)[0]
        pos = blob.payload_off + 4 + old
        text = str(val).encode("utf-8") + b"\x00"
        pad = (-len(text)) % 4
        data[pos:pos] = text + b"\x00" * pad
        struct.pack_into("<I", data, blob.payload_off, old + len(text))
        grow(data, blob.start, len(text) + pad)
    # list items
    for name, (kind, val) in values.items():
        if kind != "list" or not val:
            continue
        table, container, fields, rows, meta17 = locate(data, table_name)
        f = fields[name]
        lengths, blob, _ = parts(data, f)
        old = struct.unpack_from("<I", data, blob.payload_off)[0]
        pos = blob.payload_off + 4 + old
        raw = b"".join(struct.pack("<I", x) for x in val)
        data[pos:pos] = raw
        struct.pack_into("<I", data, blob.payload_off, old + len(raw))
        grow(data, blob.start, len(raw))
    # one value per column
    for name, (kind, val) in values.items():
        table, container, fields, rows, meta17 = locate(data, table_name)
        f = fields[name]
        lengths, blob, _ = parts(data, f)
        if kind == "str":
            stored = len(str(val).encode("utf-8")) + 1
        elif kind == "list":
            stored = len(val)
        else:
            stored = int(val) & 0xFFFFFFFF
        pos = lengths.payload_end - 4
        data[pos:pos] = struct.pack("<I", stored)
        grow(data, lengths.start, 4)
    table, container, fields, rows, meta17 = locate(data, table_name)
    struct.pack_into("<I", data, meta17.payload_off, rows + 1)
    return rows + 1


def fbits(x):
    return struct.unpack("<I", struct.pack("<f", x))[0]


def main():
    data = bytearray(read_cdb(str(SAVE)))
    table, container, fields, rows, meta17 = locate(data)
    print(f"{TABLE}: rows={rows}")

    lv = next(g for g in fields["IDcyclist"].children if g.btype == 34)
    ids = list(struct.unpack_from(f"<{rows + 1}I", data, lv.payload_off))
    next_id = max(i for i in ids if i < 0xCCCCCCCC) + 1
    print("new rider ids from", next_id)

    # template: any rider from China (region 2501)
    tmpl_idx = None
    for i in range(rows):
        row = read_row(data, fields, rows, i)
        if row["fkIDregion"][1] == 2501:
            tmpl_idx = i
            template = row
            break
    assert tmpl_idx is not None, "no Chinese rider to use as template"
    print("template row:", tmpl_idx, template["gene_sz_lastname"][1], template["gene_sz_firstname"][1])

    new_ids = []
    for n in range(COUNT):
        given = NAMES[n]
        ident = next_id + n
        family = "LKY" if given == "LKY" else "Liu"
        first = "Kai" if given == "LKY" else given
        vals = dict(template)
        vals["IDcyclist"] = ("int", ident)
        vals["gene_sz_lastname"] = ("str", family)
        vals["gene_sz_firstname"] = ("str", first)
        vals["gene_sz_firstlastname"] = ("str", f"{family} {first[0]}.")
        vals["gene_sz_photo"] = ("str", "")
        vals["gene_sz_soundname"] = ("str", f"{family}_{first}")
        vals["fkIDteam"] = ("int", TEAMS[n % len(TEAMS)])
        vals["fkIDregion"] = ("int", 2501)
        vals["fkIDcontract"] = ("int", 0)
        vals["fkIDprevcontract"] = ("int", 0)
        vals["fkIDnextcontract"] = ("int", 0)
        is_lky = given == "LKY"
        if is_lky:
            vals["gene_i_birthdate"] = ("int", BIRTH_YEAR * 10000 + random.randint(1, 12) * 100 + random.randint(1, 28))
        else:
            vals["gene_i_birthdate"] = ("int", random.randint(1998, 2003) * 10000 + random.randint(1, 12) * 100 + random.randint(1, 28))
        vals["gene_i_size"] = ("int", random.randint(175, 186))
        vals["gene_i_weight"] = ("int", random.randint(62, 74))
        vals["fkIDtype_rider"] = ("int", random.randint(1, 7))
        vals["gene_i_champion_bit"] = ("int", 0)
        vals["gene_b_nominated"] = ("int", 0)
        vals["gene_b_will_retire"] = ("int", 0)
        vals["fkIDinjury"] = ("int", 0)
        vals["fitness_i_handicap"] = ("int", 0)
        vals["value_i_yearneopro"] = ("int", 2030)
        if is_lky:
            vals["value_f_current_ability"] = ("int", fbits(ABILITY))
            vals["value_f_potentiel"] = ("int", fbits(POTENTIAL))
        else:
            vals["value_f_current_ability"] = ("int", fbits(float(random.randint(80, 85))))
            vals["value_f_potentiel"] = ("int", fbits(float(random.randint(87, 92))))
        for attr in ("plain", "mountain", "medium_mountain", "downhilling", "cobble",
                     "timetrial", "prologue", "sprint", "acceleration", "endurance",
                     "resistance", "recuperation", "hill", "baroudeur"):
            vals[f"charac_i_{attr}"] = ("int", LIMIT if is_lky else random.randint(80, 85))
            vals[f"limit_i_{attr}"] = ("int", LIMIT)
        for k in list(vals):
            if k.startswith("gene_i_nb_"):
                vals[k] = ("int", 0)
        vals["gene_ilist_fkIDfavorite_races"] = ("list", [])
        rows = append_row(data, TABLE, vals)
        new_ids.append(ident)
        print(f"  +{n+1:>2}/{COUNT} id={ident} {family} {first} team={TEAMS[n % len(TEAMS)]}")

    # contracts
    ct = "DYN_contract_cyclist"
    table, container, fields, rows, meta17 = locate(data, ct)
    cv = next(g for g in fields["IDcontract_cyclist"].children if g.btype == 34)
    cids = list(struct.unpack_from(f"<{rows + 1}I", data, cv.payload_off))
    cnext = max(i for i in cids if i < 0xCCCCCCCC) + 1
    for n, rider in enumerate(new_ids):
        vals = {
            "IDcontract_cyclist": ("int", cnext + n),
            "fkIDcyclist": ("int", rider),
            "fkIDteam": ("int", TEAMS[n % len(TEAMS)]),
            "fkIDprevteam": ("int", 0),
            "finan_i_period_wage": ("int", 1),
            "iYearBegin": ("int", 2030),
            "iYearEnd": ("int", 2033),
            "gene_b_active_contract": ("int", 1),
            "iRole": ("int", 6),
            "gene_i_hierarchy": ("int", 40),
            "gene_bitfield_group": ("int", 13),
        }
        append_row(data, ct, vals)
    print("contracts added:", len(new_ids))

    stamp = "20261129-en"
    backup = SAVE.with_name(SAVE.name + f".bak-{stamp}")
    shutil.copy2(SAVE, backup)
    write_cdb(str(SAVE), bytes(data))
    print("backup:", backup.name)
    print("written:", SAVE)

    check = read_cdb(str(SAVE))
    root = parse_block(check, 0)
    t2 = next(b for b in walk(root) if b.btype == 16 and b.name == TABLE)
    m2 = next(c for c in t2.children if c.btype == 17)
    print(f"re-read riders={struct.unpack_from('<I', check, m2.payload_off)[0]} "
          f"root={struct.unpack_from('<I', check, 4)[0]} file={len(check)}")


if __name__ == "__main__":
    main()
