"""Restore rider 5228 (Zhang Huibin) and buff every 2099-contract squad rider.

Restoring 5228 removes the duplicate LKY Kai that the earlier rename created.
Buffing: all 14 attributes and their limits to 85, ability 85, potential 92,
birth date 2013-01-01 (age 18 in the 2031 season).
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
BUFF_CONTRACT_END = 2099
BIRTH = 20130101
ATTRS = rw.ATTRS


def main():
    data = bytearray(read_cdb(str(SAVE)))
    ids = rw.read_ints(data, "DYN_cyclist", "IDcyclist")
    teams = rw.read_ints(data, "DYN_cyclist", "fkIDteam")

    # contract end per rider (active contracts)
    cols = {c["name"]: c["values"] for c in table_columns(bytes(data), "DYN_contract_cyclist")}
    cend = {}
    for i in range(len(cols["IDcontract_cyclist"])):
        if cols["gene_b_active_contract"][i] == 1:
            cend[cols["fkIDcyclist"][i]] = cols["iYearEnd"][i]

    # 1) restore 5228 -> Zhang Huibin
    idx = ids.index(5228)
    print(f"restoring row {idx} (id 5228) to Zhang Huibin")
    rw.rebuild_string_column(data, "DYN_cyclist", "gene_sz_lastname", {idx: "Zhang"})
    rw.rebuild_string_column(data, "DYN_cyclist", "gene_sz_firstname", {idx: "Huibin"})
    rw.rebuild_string_column(data, "DYN_cyclist", "gene_sz_firstlastname", {idx: "Zhang Hu."})
    rw.rebuild_string_column(data, "DYN_cyclist", "gene_sz_soundname", {idx: ""})
    orig = {"plain": 65, "mountain": 53, "medium_mountain": 55, "downhilling": 65,
            "cobble": 57, "timetrial": 54, "prologue": 55, "sprint": 70,
            "acceleration": 68, "endurance": 55, "resistance": 61,
            "recuperation": 57, "hill": 58, "baroudeur": 59}
    for attr, value in orig.items():
        rw.set_int(data, "DYN_cyclist", f"charac_i_{attr}", idx, value)
    rw.set_int(data, "DYN_cyclist", "value_f_current_ability", idx, rw.fbits(68.6))
    rw.set_int(data, "DYN_cyclist", "value_f_potentiel", idx, rw.fbits(3.0))
    rw.set_int(data, "DYN_cyclist", "gene_i_birthdate", idx, 20040714)

    # 2) buff squad riders whose contract ends in 2099
    targets = [i for i in range(len(ids)) if teams[i] == TEAM and cend.get(ids[i]) == BUFF_CONTRACT_END]
    print(f"buffing {len(targets)} riders on team {TEAM} with contract end {BUFF_CONTRACT_END}")
    for i in targets:
        for attr in ATTRS:
            rw.set_int(data, "DYN_cyclist", f"charac_i_{attr}", i, 85)
            rw.set_int(data, "DYN_cyclist", f"limit_i_{attr}", i, 85)
        rw.set_int(data, "DYN_cyclist", "value_f_current_ability", i, rw.fbits(85.0))
        rw.set_int(data, "DYN_cyclist", "value_f_potentiel", i, rw.fbits(92.0))
        rw.set_int(data, "DYN_cyclist", "gene_i_birthdate", i, BIRTH)
        print(f"  id={ids[i]} row={i}")

    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    backup = SAVE.with_name(SAVE.name + f'.bak-{stamp}')
    shutil.copy2(SAVE, backup)
    write_cdb(str(SAVE), bytes(data))
    print("backup:", backup.name)
    print("written:", SAVE)

    # verify
    check = read_cdb(str(SAVE))
    last = rw.read_strings(check, "DYN_cyclist", "gene_sz_lastname")
    first = rw.read_strings(check, "DYN_cyclist", "gene_sz_firstname")
    birth = rw.read_ints(check, "DYN_cyclist", "gene_i_birthdate")
    lky = [(i, ids[i]) for i in range(len(last)) if last[i] == "LKY"]
    print("LKY 剩余:", lky)
    print("row 926:", last[926], first[926], birth[926])


if __name__ == "__main__":
    main()
