"""Make a chosen country send the national-team invitation.

The rule (verified against five career saves / seasons)
------------------------------------------------------
At 30 January the game invites the human manager to coach the national team of
the country of the **highest-ability rider in the human's team**
(DYN_cyclist.value_f_current_ability, ties broken by row order). It is not
country ranking, not national-team evaluation, not squad majority, not random:

  Career_1 2027 : Ashlin Barry 73.8 (USA)      -> USA invited
  Career_1 2030 : Paul Seixas 82.0 (France)    -> France invited
  Career_4 2026 : Tadej Pogacar (Slovenia)     -> Slovenia invited
  test A        : Pogacar kept Slovenia, 29 teammates made Chinese
                                                 -> Slovenia invited
  test B        : only Pogacar's region changed to China
                                                 -> China invited

The invitation immediately writes GAM_user.fkIDteam_national_duplicate, so
the country is fixed the moment the message appears.

Usage
-----
Give the best rider of your team the nationality of the target country and the
next invitation (30/01) will be that country:

  python tools/set_national_invite.py --save Career_4.cdb --country China

Use --dry-run first to see which rider would be changed. Only .cdb is written
(never .cdi / .bkp); a timestamped backup is created next to the save.
"""
import argparse
import shutil
import struct
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from cdb import read_cdb, write_cdb
from rewrite_riders import set_int

from extract import table_columns


def load(path):
    data = bytearray(read_cdb(str(path)))
    return data


def cols(data, table):
    return {c["name"]: c["values"] for c in table_columns(data, table)}


def ability(cy, i):
    return struct.unpack("<f", struct.pack("<I", cy["value_f_current_ability"][i]))[0]


def find_region_for_country(data, country_id):
    rg = cols(data, "STA_region")
    for i in range(len(rg["IDregion"])):
        if rg["IDregion"][i] == 0xCCCCCCCC:
            break
        if rg["fkIDcountry"][i] == country_id:
            return rg["IDregion"][i]
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--save", type=Path, required=True)
    ap.add_argument("--country", required=True, help='flag name, e.g. "China"')
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    data = load(args.save)
    user = cols(data, "GAM_user")
    team_id = user["fkIDteam_duplicate"][0]
    country = cols(data, "STA_country")
    nsc = len(country["IDcountry"])
    target_cid = None
    for i in range(nsc):
        if str(country["gene_sz_flag"][i]).upper() == args.country.upper():
            target_cid = country["IDcountry"][i]
            break
    if target_cid is None:
        raise SystemExit(f"country not found: {args.country}")
    region = find_region_for_country(data, target_cid)
    if region is None:
        raise SystemExit(f"no region for country id {target_cid}")
    cy = cols(data, "DYN_cyclist")
    registrations = cols(data, "STA_region")
    reg_country = {registrations["IDregion"][i]: registrations["fkIDcountry"][i]
                   for i in range(len(registrations["IDregion"]))}
    flag_of = {country["IDcountry"][i]: country["gene_sz_flag"][i] for i in range(nsc)}
    members = [i for i in range(len(cy["IDcyclist"])) if cy["fkIDteam"][i] == team_id]
    if not members:
        raise SystemExit("team has no riders")
    members.sort(key=lambda i: -ability(cy, i))
    best = members[0]
    rid = cy["IDcyclist"][best]
    name = f"{cy['gene_sz_firstname'][best]} {cy['gene_sz_lastname'][best]}"
    old_country = flag_of.get(reg_country.get(cy["fkIDregion"][best]))
    print(f"save        : {args.save}")
    print(f"team id     : {team_id}  ({len(members)} riders)")
    print(f"best rider  : {name}  id={rid}  ability={ability(cy, best):.1f}"
          f"  nationality={old_country}")
    print(f"change to   : {args.country} (country id {target_cid}, region {region})")
    if args.dry_run:
        print("dry run: save not modified")
        return
    set_int(data, "DYN_cyclist", "fkIDregion", best, region)
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    backup = args.save.with_name(args.save.name + f".bak-invite-{stamp}")
    shutil.copy2(args.save, backup)
    write_cdb(str(args.save), bytes(data))
    verify = cols(load(args.save), "DYN_cyclist")
    ok = verify["fkIDregion"][best] == region
    print(f"written     : {args.save}  (backup {backup.name})")
    print(f"verified    : {name} -> {args.country}" if ok else "VERIFY FAILED")


if __name__ == "__main__":
    main()
