"""Rider rewards: ability growth and rejuvenation (applied by save edits).

Used by the season challenge system when a completed task grants a rider
reward instead of money.  All edits only touch numeric columns of DYN_cyclist,
which is safe while the game sits on the main menu.
"""
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from cdb import read_cdb, write_cdb  # noqa: E402
from extract import table_columns  # noqa: E402
from rewrite_riders import fbits, set_int  # noqa: E402
import season_challenge as sc  # noqa: E402

CONTRACT_TABLE = "DYN_contract"


def _set_float(data, table, column, row, value):
    set_int(data, table, column, row, fbits(value))


def _get_float(col, row):
    return struct.unpack("<f", struct.pack("<I", int(col[row]) & 0xFFFFFFFF))[0]


def user_team_riders(data, team_id):
    """Return list of dicts for the user's team riders, sorted by age."""
    cyc = {c["name"]: c["values"] for c in table_columns(data, "DYN_cyclist")}
    riders = []
    bd = cyc["gene_i_birthdate"]
    for i in range(len(cyc["IDcyclist"])):
        if cyc["fkIDteam"][i] != team_id:
            continue
        raw = int(bd[i])
        if raw <= 0:
            continue
        year, month, day = raw // 10000, (raw // 100) % 100, raw % 100
        if not (1900 <= year <= 2100) or not (1 <= month <= 12) or not (1 <= day <= 31):
            continue
        riders.append({
            "row": i,
            "id": int(cyc["IDcyclist"][i]),
            "name": f"{cyc['gene_sz_firstname'][i]} {cyc['gene_sz_lastname'][i]}".strip(),
            "birthdate": raw,
            "year": year,
            "age": 2025 - year,     # PCM career clock starts 2025 in this save
            "ability": _get_float(cyc["value_f_current_ability"], i),
            "potential": _get_float(cyc["value_f_potentiel"], i),
        })
    riders.sort(key=lambda r: r["year"])
    return riders, cyc


def apply_growth(data, team_id, amount=1.0):
    """Youngest rider of the team gains `amount` current ability."""
    riders, cyc = user_team_riders(data, team_id)
    if not riders:
        return None
    target = riders[-1]  # youngest (sorted ascending by birth year)
    row = target["row"]
    new_ability = min(99.0, target["ability"] + amount)
    _set_float(data, "DYN_cyclist", "value_f_current_ability", row, new_ability)
    if target["ability"] >= target["potential"]:
        _set_float(data, "DYN_cyclist", "value_f_potentiel", row, min(99.0, new_ability + 2.0))
    return {
        "kind": "growth",
        "rider": target["name"],
        "rider_id": target["id"],
        "old": target["ability"],
        "new": new_ability,
        "text": f"{target['name']} 能力 {target['ability']:.1f} → {new_ability:.1f}",
    }


def apply_rejuvenate(data, team_id, years=5):
    """Oldest rider of the team becomes `years` years younger."""
    riders, cyc = user_team_riders(data, team_id)
    if not riders:
        return None
    target = riders[0]  # oldest
    raw = target["birthdate"]
    year = raw // 10000 + years
    md = raw % 10000
    if md == 229:  # Feb 29 -> Feb 28
        md = 228
    new_bd = year * 10000 + md
    row = target["row"]
    set_int(data, "DYN_cyclist", "gene_i_birthdate", row, new_bd)
    return {
        "kind": "age",
        "rider": target["name"],
        "rider_id": target["id"],
        "old_age": target["age"],
        "new_age": target["age"] - years,
        "text": f"{target['name']} 年龄 {target['age']} → {target['age'] - years} 岁",
    }


def apply_reward(state, data, m, ch):
    """Apply a non-money reward, return description or None."""
    amount = ch.get("growth_amount", 1.0)
    if ch.get("reward_type") == "growth":
        return apply_growth(data, state["team_id"], amount)
    if ch.get("reward_type") == "age":
        return apply_rejuvenate(data, state["team_id"], int(ch.get("age_years", 5)))
    return None
