"""Rename the Mavic sponsor to SKY, extend its deal to 2099, set squad loyalty.

- DYN_sponsor 5069: name SKY, jersey tag x-sky, abbreviation SKY
- DYN_team_sponsor 534: contract end 2099
- DYN_team 265: display name/short name BMW - Memil - SKY
- players of team 265 with a 2099 contract: iContract_fidelity = 5 (max)
Attributes are already at the code cap (85; the save contains no value above it).
"""
import shutil
import struct
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(r"D:\Desktop\work\pcm2026-汉化")
sys.path.insert(0, str(ROOT / "tools"))
import importlib.util

spec = importlib.util.spec_from_file_location("rw", str(ROOT / "tools/rewrite_riders.py"))
rw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rw)

from cdb import read_cdb, write_cdb
from extract import table_columns

SAVE = Path(r"C:\Users\ice\AppData\Roaming\Pro Cycling Manager 2026\Cloud\76561198399095160\Career_2.cdb")
TEAM = 265
SPONSOR = 5069
TEAM_SPONSOR_ROW = 534
NEW_NAME = "SKY"


def main():
    data = bytearray(read_cdb(str(SAVE)))

    # --- sponsor identity
    sp = {c["name"]: c["values"] for c in table_columns(bytes(data), "DYN_sponsor")}
    idx = sp["IDsponsor"].index(SPONSOR)
    print("sponsor row", idx, "name", sp["gene_sz_name"][idx])
    rw.rebuild_string_column(data, "DYN_sponsor", "gene_sz_name", {idx: NEW_NAME})
    rw.rebuild_string_column(data, "DYN_sponsor", "jersey_sz_abbreviation", {idx: "x-sky"})
    rw.rebuild_string_column(data, "DYN_sponsor", "abbreviation", {idx: NEW_NAME})

    # --- team display name
    tm = {c["name"]: c["values"] for c in table_columns(bytes(data), "DYN_team")}
    tidx = tm["IDteam"].index(TEAM)
    print("team row", tidx, "name", tm["gene_sz_name"][tidx])
    rw.rebuild_string_column(data, "DYN_team", "gene_sz_name", {tidx: "BMW - Memil - SKY"})
    rw.rebuild_string_column(data, "DYN_team", "gene_sz_shortname", {tidx: "BMW - Memil - SKY"})

    # --- sponsor contract end
    ts = {c["name"]: c["values"] for c in table_columns(bytes(data), "DYN_team_sponsor")}
    ts_idx = ts["IDteam_sponsor"].index(TEAM_SPONSOR_ROW)
    old_end = ts["value_i_contract_year_end"][ts_idx]
    print("sponsor contract end", old_end, "-> 2099")
    rw.set_int(data, "DYN_team_sponsor", "value_i_contract_year_end", ts_idx, 2099)

    # --- loyalty for the 2099-contract squad
    ids = rw.read_ints(data, "DYN_cyclist", "IDcyclist")
    teams = rw.read_ints(data, "DYN_cyclist", "fkIDteam")
    ct = {c["name"]: c["values"] for c in table_columns(bytes(data), "DYN_contract_cyclist")}
    cend = {}
    for i in range(len(ct["IDcontract_cyclist"])):
        if ct["gene_b_active_contract"][i] == 1:
            cend[ct["fkIDcyclist"][i]] = ct["iYearEnd"][i]
    targets = [i for i in range(len(ids)) if teams[i] == TEAM and cend.get(ids[i]) == 2099]
    print(f"setting loyalty=5 on {len(targets)} riders")
    for i in targets:
        rw.set_int(data, "DYN_cyclist", "iContract_fidelity", i, 5)
        rw.set_int(data, "DYN_cyclist", "iContract_refusal_cooldown", i, 0)

    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    backup = SAVE.with_name(SAVE.name + f'.bak-{stamp}')
    shutil.copy2(SAVE, backup)
    write_cdb(str(SAVE), bytes(data))
    print("backup:", backup.name)

    # verify
    check = read_cdb(str(SAVE))
    sp2 = {c["name"]: c["values"] for c in table_columns(check, "DYN_sponsor")}
    print("sponsor now:", sp2["gene_sz_name"][idx], sp2["abbreviation"][idx])
    tm2 = {c["name"]: c["values"] for c in table_columns(check, "DYN_team")}
    print("team now:", tm2["gene_sz_name"][tidx])
    ts2 = {c["name"]: c["values"] for c in table_columns(check, "DYN_team_sponsor")}
    print("contract end now:", ts2["value_i_contract_year_end"][ts_idx])
    fid = rw.read_ints(check, "DYN_cyclist", "iContract_fidelity")
    print("loyalty of buffed riders:", sorted(set(fid[i] for i in targets)))


if __name__ == "__main__":
    main()
