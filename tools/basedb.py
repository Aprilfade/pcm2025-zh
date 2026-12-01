"""Width-aware reader/writer for base world databases (OfficialRelease.cdb).

Columns in these DBs are stored at their natural width: the type-34 payload is
rows+1 entries of 4, 2 or 1 byte (or a bit-packed block, detected by a much
smaller payload). Reading everything as u32 (as extract.table_columns does)
shifts values and mixes up country/region ids.
"""
import struct
from pathlib import Path

ROOT = Path(r"D:\Desktop\work\pcm2026-汉化")
import sys
sys.path.insert(0, str(ROOT / "tools"))
from cdb import read_cdb, parse_block, walk


class Table:
    def __init__(self, data, name):
        self.data = data
        root = parse_block(data, 0)
        tbl = next(b for b in walk(root) if b.btype == 16 and b.name == name)
        m = next(c for c in tbl.children if c.btype == 17)
        self.rows = struct.unpack_from("<I", data, m.payload_off)[0]
        cont = next(c for c in tbl.children if c.btype == 18)
        self.fields = {}
        for f in cont.children:
            if f.btype != 32 or not f.name:
                continue
            arr = next((g for g in f.children if g.btype == 34), None)
            blob = next((g for g in f.children if g.btype == 35), None)
            if arr is None:
                continue
            plen = arr.payload_end - arr.payload_off
            width = plen / self.rows if self.rows else 0
            self.fields[f.name] = dict(arr=arr, blob=blob, plen=plen, width=width)

    def kind(self, name):
        w = self.fields[name]["width"]
        if 3.5 < w < 4.6:
            return "u32"
        if 1.5 < w < 2.6:
            return "u16"
        if 0.5 < w < 1.5:
            return "u8"
        return "packed"

    def ints(self, name):
        f = self.fields[name]
        kind = self.kind(name)
        off = f["arr"].payload_off
        if kind == "u32":
            return list(struct.unpack_from(f"<{self.rows}I", self.data, off))
        if kind == "u16":
            return list(struct.unpack_from(f"<{self.rows}H", self.data, off))
        if kind == "u8":
            return list(self.data[off:off + self.rows])
        raise ValueError(f"{name} is packed")

    def set_int(self, name, i, value):
        f = self.fields[name]
        kind = self.kind(name)
        off = f["arr"].payload_off
        if kind == "u32":
            struct.pack_into("<I", self.data, off + i * 4, int(value) & 0xFFFFFFFF)
        elif kind == "u16":
            struct.pack_into("<H", self.data, off + i * 2, int(value) & 0xFFFF)
        elif kind == "u8":
            struct.pack_into("<B", self.data, off + i, int(value) & 0xFF)
        else:
            raise ValueError(f"{name} is packed")

    def strings(self, name):
        f = self.fields[name]
        arr, blob = f["arr"], f["blob"]
        if blob is None:
            raise ValueError(f"{name} is not a string column")
        lens = list(struct.unpack_from(f"<{self.rows + 1}I", self.data, arr.payload_off))[:self.rows]
        size = struct.unpack_from("<I", self.data, blob.payload_off)[0]
        raw = self.data[blob.payload_off + 4: blob.payload_off + 4 + size]
        out, off = [], 0
        for ln in lens:
            out.append(raw[off:off + ln - 1].decode("utf-8", "replace") if ln else "")
            off += ln
        return out


def country_map(data):
    """country id -> flag name, and region id -> country id."""
    c = Table(data, "STA_country")
    ids = c.ints("IDcountry")
    flags = c.strings("gene_sz_flag")
    id2flag = dict(zip(ids, flags))
    r = Table(data, "STA_region")
    rid = r.ints("IDregion")
    rc = r.ints("fkIDcountry")
    region_country = dict(zip(rid, rc))
    return id2flag, region_country


if __name__ == "__main__":
    import sys
    path = Path(sys.argv[1])
    data = bytearray(read_cdb(str(path)))
    id2flag, region_country = country_map(data)
    print("国家数:", len(id2flag))
    for cid, flag in sorted(id2flag.items()):
        if flag in ("China", "ECUADOR"):
            print(f"  country id={cid} flag={flag}")
    cn = [cid for cid, f in id2flag.items() if f == "China"]
    print("中国 country id:", cn)
    if cn:
        regs = [r for r, c in region_country.items() if c == cn[0]]
        print("中国区域 id:", regs[:10], "共", len(regs))
        c = Table(data, "STA_country")
        row = c.ints("IDcountry").index(cn[0])
        for col in ("gene_i_num_cyclist_WC", "gene_i_num_cyclist_WC_ITT",
                    "gene_i_num_cyclist_EC", "gene_i_num_cyclist_EC_ITT", "fkIDnational_team"):
            print(f"  {col}: {c.ints(col)[row]}")
