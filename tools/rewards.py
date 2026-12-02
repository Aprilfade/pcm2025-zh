"""Rider rewards: ability growth, cap breakthrough and rejuvenation (save edits).

PCM caps every rider characteristic at 85 by default: both `charac_i_*` and
`limit_i_*` are 85.  The effective ability is derived from the characteristics,
so raising the characteristics (and their limits) is what actually breaks the
85 cap - writing value_f_current_ability alone is not enough.

All edits only touch numeric columns of DYN_cyclist, which is safe while the
game sits on the main menu.
"""
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from extract import table_columns  # noqa: E402
from rewrite_riders import fbits, set_int  # noqa: E402

CAREER_SAVE_VERSION = "pcm25"
CHARAC_PREFIX = "charac_i_"
LIMIT_PREFIX = "limit_i_"
DEFAULT_CAP = 85
MAX_CAP = 99
MIN_AGE = 18


def _set_float(data, table, column, row, value):
    set_int(data, table, column, row, fbits(value))


def _get_float(col, row):
    return struct.unpack("<f", struct.pack("<I", int(col[row]) & 0xFFFFFFFF))[0]


def career_year(data):
    cfg = {c["name"]: c["values"] for c in table_columns(data, "GAM_config")}
    date = int(cfg["gene_i_date"][0])
    y = date // 10000
    return y if 2000 <= y <= 2100 else 2025


def user_team_riders(data, team_id):
    cyc = {c["name"]: c["values"] for c in table_columns(data, "DYN_cyclist")}
    year = career_year(data)
    riders = []
    bd = cyc["gene_i_birthdate"]
    for i in range(len(cyc["IDcyclist"])):
        if cyc["fkIDteam"][i] != team_id:
            continue
        raw = int(bd[i])
        if raw <= 0:
            continue
        by, month, day = raw // 10000, (raw // 100) % 100, raw % 100
        if not (1900 <= by <= 2100) or not (1 <= month <= 12) or not (1 <= day <= 31):
            continue
        riders.append({
            "row": i,
            "id": int(cyc["IDcyclist"][i]),
            "name": f"{cyc['gene_sz_firstname'][i]} {cyc['gene_sz_lastname'][i]}".strip(),
            "birthdate": raw,
            "year": by,
            "age": year - by,
            "ability": _get_float(cyc["value_f_current_ability"], i),
            "characs": {n: int(cyc[n][i]) for n in cyc if n.startswith(CHARAC_PREFIX)},
            "limits": {n: int(cyc[LIMIT_PREFIX + n[len(CHARAC_PREFIX):]][i])
                       for n in cyc if n.startswith(CHARAC_PREFIX)},
        })
    riders.sort(key=lambda r: r["year"])
    return riders, cyc


def raise_characteristics(data, team_id, cap=MAX_CAP, only_below=True):
    """Raise every team rider's characteristics (and limits) up to `cap`."""
    riders, cyc = user_team_riders(data, team_id)
    changed = []
    for r in riders:
        row = r["row"]
        if only_below and all(v >= cap for v in r["characs"].values()):
            continue
        for n in r["characs"]:
            if r["characs"][n] < cap:
                set_int(data, "DYN_cyclist", n, row, cap)
            lim_col = LIMIT_PREFIX + n[len(CHARAC_PREFIX):]
            if r["limits"][n] < cap:
                set_int(data, "DYN_cyclist", lim_col, row, cap)
        _set_float(data, "DYN_cyclist", "value_f_current_ability", row, float(cap))
        changed.append(r["name"])
    return changed


def apply_growth(data, team_id, amount=1.0):
    """Youngest rider: all characteristics +amount (up to the 99 hard cap)."""
    riders, cyc = user_team_riders(data, team_id)
    if not riders:
        return None
    target = riders[-1]  # youngest (sorted ascending by birth year)
    row = target["row"]
    gained = []
    for n, v in target["characs"].items():
        new = min(MAX_CAP, v + int(round(amount)))
        if new != v:
            set_int(data, "DYN_cyclist", n, row, new)
            lim_col = LIMIT_PREFIX + n[len(CHARAC_PREFIX):]
            if int(target["limits"][n]) < new:
                set_int(data, "DYN_cyclist", lim_col, row, new)
            gained.append(new)
    new_ability = max(gained) if gained else target["ability"]
    _set_float(data, "DYN_cyclist", "value_f_current_ability", row, new_ability)
    return {
        "kind": "growth",
        "rider": target["name"],
        "rider_id": target["id"],
        "old": target["ability"],
        "new": new_ability,
        "text": f"{target['name']} 全属性 +{int(round(amount))}（当前 {new_ability}）",
    }


def apply_rejuvenate(data, team_id, years=5):
    """Oldest rider of the team becomes `years` years younger (never below 18)."""
    riders, cyc = user_team_riders(data, team_id)
    if not riders:
        return None
    target = None
    for r in riders:  # ascending birth year == oldest first
        if r["age"] - years >= MIN_AGE:
            target = r
            break
    if target is None:
        target = riders[0]
    new_age = max(MIN_AGE, target["age"] - years)
    actual_years = target["age"] - new_age
    raw = target["birthdate"]
    md = raw % 10000
    if md == 229:
        md = 228
    new_bd = (career_year(data) - new_age) * 10000 + md
    set_int(data, "DYN_cyclist", "gene_i_birthdate", target["row"], new_bd)
    return {
        "kind": "age",
        "rider": target["name"],
        "rider_id": target["id"],
        "old_age": target["age"],
        "new_age": new_age,
        "text": f"{target['name']} 年龄 {target['age']} → {new_age} 岁",
    }


def apply_reward(state, data, m, ch):
    """Apply a non-money reward, return description or None."""
    if ch.get("reward_type") == "growth":
        return apply_growth(data, state["team_id"], ch.get("growth_amount", 1.0))
    if ch.get("reward_type") == "age":
        return apply_rejuvenate(data, state["team_id"], int(ch.get("age_years", 5)))
    return None
