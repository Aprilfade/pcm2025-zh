"""Season challenge system for PCM 2026 career saves (v1).

Runs entirely on the save file: reads the current-season race results, team
ranking, rider world ranking, budget and rider abilities, compares them with a
baseline recorded at `init`, and at `settle` pays the rewards into the team
budget (DYN_team.value_i_budget, visible in the budget screen).

Usage
-----
  python tools/season_challenge.py init   --save Career_2.cdb
  python tools/season_challenge.py status --save Career_2.cdb
  python tools/season_challenge.py settle --save Career_2.cdb [--dry-run]

Notes
-----
* Close the game first. Only .cdb is written, a timestamped .bak is created.
* Run `init` at the season start (January) and `settle` in December before the
  next season starts, because DYN_result_season only holds the current season.
  Starting mid-season scales the win/podium/points targets down to the months
  that are left.
* State is stored next to the workspace in build/challenges/<save>-<season>.json.
"""
import argparse
import json
import random
import shutil
import struct
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from cdb import read_cdb, write_cdb
from extract import table_columns
from rewrite_riders import set_int
from news_inject import inject_news, append_row

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

STATE_DIR = ROOT / "build" / "challenges"

# id, tier, label template, base target, reward, kind
CHALLENGES = [
    # (id, tier, label, target, reward, kind, reward_type)
    ("stage_wins_g", "easy", "赛季赢得 {target} 个赛段（奖励：年轻车手成长）", 2, 0, "delta", "growth"),
    ("podiums_g", "medium", "赛季登上领奖台 {target} 次（奖励：年轻车手成长）", 12, 0, "delta", "growth"),
    ("race_wins_age", "hard", "赢得 {target} 场总冠军/单日赛冠军（逆天奖励：车手年轻 5 岁）", 4, 0, "delta", "age"),

    ("stage_wins", "easy", "赛季赢得 {target} 个赛段", 3, 300_000, "delta"),
    ("podiums", "easy", "赛季登上领奖台 {target} 次", 10, 300_000, "delta"),
    ("team_points", "easy", "车队赛季积分增加 {target}", 3000, 300_000, "delta"),
    ("budget_floor", "easy", "赛季末预算不低于 {target:,} EUR", None, 300_000, "budget"),
    ("race_wins_e", "easy", "赢得 {target} 场总冠军/单日赛冠军", 1, 300_000, "delta"),
    ("podiums_e2", "easy", "赛季登上领奖台 {target} 次", 6, 300_000, "delta"),
    ("stage_wins_mid", "medium", "赛季赢得 {target} 个赛段", 8, 1_000_000, "delta"),
    ("race_wins", "medium", "赢得 {target} 个总冠军/单日赛冠军", 2, 1_000_000, "delta"),
    ("podiums_mid", "medium", "赛季登上领奖台 {target} 次", 20, 1_000_000, "delta"),
    ("team_points_mid", "medium", "车队赛季积分增加 {target}", 6000, 1_000_000, "delta"),
    ("rider_rank_50", "medium", "队内车手进入世界排名前 50", None, 1_000_000, "rank"),
    ("team_rank_10", "medium", "车队世界排名进入前 10", None, 1_000_000, "team_rank"),
    ("budget_plus", "medium", "赛季末预算不低于 {target:,} EUR", None, 1_000_000, "budget"),
    ("stage_wins_hard", "hard", "赛季赢得 {target} 个赛段", 15, 2_000_000, "delta"),
    ("race_wins_hard", "hard", "赢得 {target} 个总冠军/单日赛冠军", 4, 2_000_000, "delta"),
    ("podiums_hard", "hard", "赛季登上领奖台 {target} 次", 35, 2_000_000, "delta"),
    ("rider_rank_10", "hard", "队内车手进入世界排名前 10", None, 2_000_000, "rank"),
    ("team_rank_1", "hard", "车队世界排名保持第 1", None, 2_000_000, "team_rank"),
    ("young_growth", "hard", "一名 23 岁以下车手能力提升 {target}", 3, 2_000_000, "growth"),
    ("young_growth_e", "easy", "一名 23 岁以下车手能力提升 {target}", 1, 300_000, "growth"),
    ("young_growth_m", "medium", "一名 23 岁以下车手能力提升 {target}", 2, 1_000_000, "growth"),
]
TARGETS = {
    "rider_rank_50": 50, "rider_rank_10": 10, "team_rank_10": 10, "team_rank_1": 1,
}
PENALTY = 500_000


def load_cols(data, table):
    return {c["name"]: c["values"] for c in table_columns(data, table)}


def metrics(data):
    user = load_cols(data, "GAM_user")
    config = load_cols(data, "GAM_config")
    team_id = user["fkIDteam_duplicate"][0]
    date = config["gene_i_date"][0]
    season, month = date // 10000, (date // 100) % 100

    teams = load_cols(data, "DYN_team")
    budget = 0
    for i in range(len(teams["IDteam"])):
        if teams["IDteam"][i] == team_id:
            budget = teams["value_i_budget"][i]
            break

    # current-season results: individual stage placings come from
    # DYN_result_season (one row per rider per stage).  The team table
    # (DYN_result_season_team) only holds team ranks and must NOT be used for
    # stage-win counting.
    races = load_cols(data, "STA_race")
    last_stages = {races["fkIDlast_stage"][i] for i in range(len(races["IDrace"]))
                   if races["fkIDlast_stage"][i] != 0xCCCCCCCC}
    cyclists = load_cols(data, "DYN_cyclist")
    team_riders = {cyclists["IDcyclist"][i] for i in range(len(cyclists["IDcyclist"]))
                   if cyclists["IDcyclist"][i] != 0xCCCCCCCC
                   and cyclists["fkIDteam"][i] == team_id}
    rs = load_cols(data, "DYN_result_season")
    stage_wins = podiums = race_wins = 0
    for i in range(len(rs["IDresult_season"])):
        if rs["IDresult_season"][i] == 0xCCCCCCCC:
            break
        if rs["fkIDcyclist"][i] not in team_riders:
            continue
        rank_stage = rs["gene_i_rank_stage_time"][i]
        if rank_stage == 1:
            stage_wins += 1
        if 1 <= rank_stage <= 3:
            podiums += 1
        if rs["fkIDstage"][i] in last_stages and rs["gene_i_rank_race_time"][i] == 1:
            race_wins += 1

    # team world ranking + points
    ranking = load_cols(data, "DYN_ranking")
    team_points, team_rank = 0, 999
    for i in range(len(ranking["IDranking"])):
        if ranking["IDranking"][i] == 0xCCCCCCCC:
            break
        if ranking["fkIDitem_type"][i] == 3 and ranking["fkIDranking_type"][i] == 6 \
                and ranking["fkIDitem"][i] == team_id:
            team_points = ranking["value_i_points"][i]
            team_rank = ranking["value_i_rank"][i]
            break

    # riders of the team: world rank + ability
    riders = {}
    for i in range(len(cyclists["IDcyclist"])):
        if cyclists["IDcyclist"][i] == 0xCCCCCCCC:
            break
        if cyclists["fkIDteam"][i] != team_id:
            continue
        birth = cyclists["gene_i_birthdate"][i]
        age = season - birth // 10000
        ability = struct.unpack("<f", struct.pack("<I", cyclists["value_f_current_ability"][i]))[0]
        riders[cyclists["IDcyclist"][i]] = (age, round(ability, 1),
                                          cyclists["gene_sz_lastname"][i])
    best_rank = 999
    for i in range(len(ranking["IDranking"])):
        if ranking["IDranking"][i] == 0xCCCCCCCC:
            break
        if ranking["fkIDitem_type"][i] == 1 and ranking["fkIDranking_type"][i] == 6:
            rid = ranking["fkIDitem"][i]
            if rid in riders and ranking["value_i_rank"][i] < best_rank:
                best_rank = ranking["value_i_rank"][i]
    return dict(season=season, month=month, date=date, team_id=team_id,
                budget=budget, stage_wins=stage_wins, podiums=podiums,
                race_wins=race_wins, team_points=team_points, team_rank=team_rank,
                best_rank=best_rank, riders=riders)




ALLOWED_CACHE = None


def allowed_chars():
    """Characters the localization font atlas actually contains."""
    global ALLOWED_CACHE
    if ALLOWED_CACHE is not None:
        return ALLOWED_CACHE
    import json
    allowed = set("\n\r\t")
    allowed.update(chr(c) for c in range(0x20, 0x7F))
    tr = ROOT / "translations" / "zh-CN.json"
    if tr.exists():
        for entry in json.loads(tr.read_text(encoding="utf-8")):
            allowed.update(entry.get("zh") or "")
    ALLOWED_CACHE = allowed
    return allowed


def make_safe(text):
    allowed = allowed_chars()
    out, dropped = [], set()
    for ch in text:
        if ch in allowed:
            out.append(ch)
        else:
            dropped.add(ch)
            out.append("")
    if dropped:
        print(f"  [提示] 字体图集缺少字符 {''.join(sorted(dropped))!r}，已忽略")
    return "".join(out)


def save_with_backup(save, data):
    backup = save.with_name(save.name + f".bak-challenge-{datetime.now():%Y%m%d-%H%M%S}")
    shutil.copy2(save, backup)
    write_cdb(str(save), bytes(data))
    return backup


FINANCE_INCOME_OP = 4141   # "奖金收入" 操作类型


def add_finance_income(data, date, amount, label):
    """Append an income row to DYN_finance so the finance screen and HUD show it."""
    fin = {c["name"]: c["values"] for c in table_columns(data, "DYN_finance")}
    ids = [v for v in fin["IDoperation"] if v != 0xCCCCCCCC]
    new_id = (max(ids) + 1) if ids else 1
    append_row(data, "DYN_finance", {
        "IDoperation": new_id,
        "fkIDoperation_string": FINANCE_INCOME_OP,
        "gene_sz_argument": label,
        "gene_i_date": date,
        "gene_i_value": int(amount),
    })
    return new_id


BALANCE_OP = 3011   # 余额快照（HUD「余额」显示的就是它）


def adjust_balance(data, delta):
    """Raise the latest balance snapshot row, exactly like prize payments do."""
    fin = {c["name"]: c["values"] for c in table_columns(data, "DYN_finance")}
    rows = [i for i in range(len(fin["IDoperation"]))
            if fin["fkIDoperation_string"][i] == BALANCE_OP
            and fin["IDoperation"][i] != 0xCCCCCCCC]
    if not rows:
        return
    last = max(rows, key=lambda i: fin["gene_i_date"][i])
    set_int(data, "DYN_finance", "gene_i_value", last,
            int(fin["gene_i_value"][last]) + int(delta))


def bump_sponsor_budget(data, team_id, year, delta):
    """Increase the current-season sponsor contract budget.

    The HUD balance is computed as (current sponsor budget) - (expenses), so
    raising the sponsor budget is what makes a reward visible on the HUD and in
    the finance income line.
    """
    sp = {c["name"]: c["values"] for c in table_columns(data, "DYN_team_sponsor")}
    rows = [i for i in range(len(sp["IDteam_sponsor"]))
            if sp["fkIDteam"][i] == team_id
            and sp["value_i_contract_year_start"][i] <= year <= sp["value_i_contract_year_end"][i]]
    if not rows:
        rows = [i for i in range(len(sp["IDteam_sponsor"])) if sp["fkIDteam"][i] == team_id]
    for i in rows:
        set_int(data, "DYN_team_sponsor", "value_i_budget", i,
                int(sp["value_i_budget"][i]) + int(delta))
        set_int(data, "DYN_team_sponsor", "value_i_budget_next", i,
                int(sp["value_i_budget_next"][i]) + int(delta))


def set_team_budget(data, team_id, value):
    teams = load_cols(data, "DYN_team")
    for i in range(len(teams["IDteam"])):
        if teams["IDteam"][i] == team_id:
            set_int(data, "DYN_team", "value_i_budget", i, value)
            return
    raise SystemExit(f"team not found: {team_id}")

def state_path(save, season):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    return STATE_DIR / f"{save.stem}-{season}.json"


METRIC_OF = {
    "stage_wins": "stage_wins", "stage_wins_mid": "stage_wins", "stage_wins_hard": "stage_wins",
    "podiums": "podiums", "podiums_e2": "podiums", "podiums_mid": "podiums", "podiums_hard": "podiums",
    "race_wins": "race_wins", "race_wins_e": "race_wins", "race_wins_hard": "race_wins",
    "team_points": "team_points", "team_points_mid": "team_points",
}


def season_factor(m):
    return min(1.0, max(1, 13 - m["month"]) / 12.0)


def make_challenge(template, m, factor, seq):
    cid, tier, label, base, reward, kind = template[:6]
    ch = dict(id=f"{cid}#{seq}", template=cid, tier=tier, kind=kind,
              reward=reward, label=label)
    if kind == "delta":
        metric = METRIC_OF.get(cid, "stage_wins")
        ch["target"] = max(1, round(base * factor))
        ch["base_value"] = m[metric]
        ch["metric"] = metric
        ch["label"] = label.format(target=ch["target"])
    elif kind == "growth":
        ch["target"] = max(1, round(base * factor))
        ch["label"] = label.format(target=ch["target"])
        ch["base_riders"] = {rid: ab for rid, (age, ab, _n) in m["riders"].items() if age <= 23}
    elif kind == "budget":
        ch["target"] = int(max(3_000_000, m["budget"] + round(3_000_000 * factor)))
        ch["label"] = label.format(target=ch["target"])
    else:  # rank / team_rank
        ch["target"] = TARGETS.get(cid, 10)
        ch["label"] = label
    ch["reward_type"] = template[6] if len(template) > 6 else "money"
    if ch["reward_type"] == "growth":
        ch["growth_amount"] = 1.0
        ch["reward"] = 0
    elif ch["reward_type"] == "age":
        ch["age_years"] = 5
        ch["reward"] = 0
    ch["label"] = ch["label"].replace("【", "[").replace("】", "]")
    return ch


def pick_challenges(m, factor):
    rng = random.Random()
    chosen = []
    seq = 0
    for tier in ("easy", "medium", "hard"):
        pool = [c for c in CHALLENGES if c[1] == tier]
        tpl = rng.choice(pool)
        seq += 1
        chosen.append(make_challenge(tpl, m, factor, seq))
    return chosen


def next_challenge(state, m):
    """Pick a fresh task not used in the current challenge list."""
    used = {ch.get("template") for ch in state["challenges"]}
    pool = [c for c in CHALLENGES if c[0] not in used]
    if not pool:
        pool = CHALLENGES
    tpl = random.choice(pool)
    seq = max(int(ch["id"].split("#")[-1]) for ch in state["challenges"]) + 1 if state["challenges"] else 1
    return make_challenge(tpl, m, season_factor(m), seq)


def challenge_target(ch, snapshot):
    if "target" in ch:
        return ch["target"]
    kind = ch["kind"]
    if kind in ("delta", "growth"):
        return ch["base"]
    target = TARGETS.get(ch.get("template") or ch["id"])
    if target is None:
        target = ch.get("base") or 0
    return target


def progress(ch, m, snap):
    kind = ch["kind"]
    if kind == "delta":
        metric = ch.get("metric") or METRIC_OF.get(ch.get("template") or ch["id"], "stage_wins")
        base = ch.get("base_value")
        if base is None:
            base = snap.get(metric, 0)
        return m[metric] - base
    if kind == "budget":
        return m["budget"]
    if kind == "rank":
        return m["best_rank"]
    if kind == "team_rank":
        return m["team_rank"]
    if kind == "growth":
        baseline = ch.get("base_riders")
        if baseline is None:
            baseline = {rid: v[1] for rid, v in snap.get("riders", {}).items() if v[0] <= 23}
        gained = 0.0
        for rid, (age, ability, _name) in m["riders"].items():
            if age <= 23 and rid in baseline:
                gained = max(gained, ability - baseline[rid])
        return gained
    return 0


def achieved(ch, value):
    kind = ch["kind"]
    target = challenge_target(ch, None)
    if kind in ("delta", "growth", "budget"):
        return value >= target
    if kind in ("rank", "team_rank"):
        return value <= target
    return False


def fmt_value(ch, value):
    if isinstance(value, float):
        return f"{value:+.1f}"
    return str(value)


def build_state(m, save_name):
    """Create the challenge state dict for one season (no file writes)."""
    factor = season_factor(m)
    challenges = pick_challenges(m, factor)
    snap = {k: v for k, v in m.items() if k != "riders"}
    snap["riders"] = {rid: (age, ability, name) for rid, (age, ability, name) in m["riders"].items()}
    return dict(save=save_name, season=m["season"], date=m["date"],
                team_id=m["team_id"], snapshot=snap, challenges=challenges,
                settled=False, scaled=round(factor, 2), created=datetime.now().isoformat())


def cmd_init(save, news=True):
    data = bytearray(read_cdb(str(save)))
    m = metrics(data)
    state = build_state(m, str(save))
    path = state_path(save, m["season"])
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"赛季 {m['season']}（{m['date']}）挑战已生成")
    print(f"  存档日期折算剩余赛季 {max(1, 13 - m['month'])} 个月，目标系数 {state['scaled']:.2f}")
    for ch in state["challenges"]:
        print(f"  [{ch['tier']:<6}] {ch['label']}   奖金 {ch['reward']:,} EUR")
    print(f"状态文件: {path}")
    if news:
        lines = [f"赛季挑战已生成（{m['season']} 赛季）："]
        for i, ch in enumerate(state["challenges"], 1):
            lines.append(f"{i}. {ch['label']}  奖金 {ch['reward']:,} EUR")
        lines.append("")
        lines.append("达成目标后请在赛季末结算，奖金直接进车队预算。")
        text = make_safe("\n".join(lines))
        data2 = bytearray(read_cdb(str(save)))
        inject_news(data2, "board@team.com", m["date"], text)
        backup = save_with_backup(save, data2)
        print(f"已写入游戏内通知（{m['date']}）备份 {backup.name}")


def cmd_snapshot(weekly_file):
    """Record progress from a weekly autosave while the game is still running."""
    f = Path(weekly_file)
    base = f.name.split("-")[0]
    main = Path(base + ".cdb")
    try:
        data = read_cdb(str(f))
        m = metrics(data)
    except Exception as exc:
        print(f"{f.name}: 读取失败（可能正在写入）: {exc}")
        raise SystemExit(2)
    path = state_path(main, m["season"])
    if not path.exists():
        state = build_state(m, str(main))
        print(f"{f.name}: 检测到新赛季 {m['season']}，挑战已建立")
    else:
        try:
            state = json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception:
            return
        if state.get("settled"):
            print(f"{f.name}: 赛季 {m['season']} 已结算，忽略")
            return
    state["last_progress"] = {"date": m["date"], "season": m["season"],
                              "metrics": {k: v for k, v in m.items()}}
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{f.name}: 记录进度 {m['date']}（赛段 {m['stage_wins']} / 领奖台 {m['podiums']} / 积分 {m['team_points']}）")


def cmd_status(save):
    data = bytearray(read_cdb(str(save)))
    m = metrics(data)
    path = state_path(save, m["season"])
    if not path.exists():
        print(f"本赛季（{m['season']}）还没有挑战，先运行 init")
        return
    state = json.loads(path.read_text(encoding="utf-8-sig"))
    if state["settled"]:
        print(f"赛季 {state['season']} 挑战已结算")
        return
    print(f"赛季 {state['season']} 挑战进度（当前 {m['date']}）")
    for ch in state["challenges"]:
        value = progress(ch, m, state["snapshot"])
        ok = achieved(ch, value)
        mark = "[达成]" if ok else "[  ]"
        print(f"  {mark} {ch['label']:<32} 当前 {fmt_value(ch, value):>10}  "
              f"奖金 {ch['reward']:,} EUR")


DEFAULT_CLOUD = Path(r"C:\Users\ice\AppData\Roaming\Pro Cycling Manager 2025\Cloud\76561198399095160")


def latest_save():
    best = None
    for f in DEFAULT_CLOUD.glob("*.cdb"):
        if "-" in f.stem:
            continue
        if best is None or f.stat().st_mtime > best.stat().st_mtime:
            best = f
    if best is None:
        raise SystemExit("没有找到生涯存档")
    return best


def cmd_panel(save, out_path=None):
    """JSON output for the desktop overlay panel."""
    save = Path(save) if save else latest_save()
    data = bytearray(read_cdb(str(save)))
    m = metrics(data)
    path = state_path(save, m["season"])
    created = False
    if not path.exists():
        # 任意存档首次打开面板时自动生成该档的赛季挑战（不改存档）
        state = build_state(m, str(save))
        path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        created = True
    out = {"save": save.name, "season": m["season"], "date": m["date"],
           "items": [], "total": 0, "pending": 0, "settled": False,
           "has_state": True, "created": created}
    if True:
        state = json.loads(path.read_text(encoding="utf-8-sig"))
        out["settled"] = bool(state.get("settled"))
        out["pending"] = int(state.get("pending", 0))
        if not out["settled"]:
            for ch in state["challenges"]:
                value = progress(ch, m, state["snapshot"])
                ok = achieved(ch, value)
                target = challenge_target(ch, state["snapshot"])
                out["items"].append(dict(label=ch["label"], tier=ch["tier"],
                                         reward=ch["reward"], current=fmt_value(ch, value),
                                         target=target, done=ok,
                                         reward_type=ch.get("reward_type", "money"),
                                         growth_amount=ch.get("growth_amount", 1.0),
                                         age_years=ch.get("age_years", 5)))
                if ok:
                    out["total"] += ch["reward"]
    text = json.dumps(out, ensure_ascii=False)
    if out_path:
        Path(out_path).write_text(text, encoding="utf-8")
    else:
        print(text)


RANK_KINDS = {"rank", "team_rank", "budget"}
CUMULATIVE_KINDS = {"delta", "growth"}


def is_season_end(m):
    """12 月是赛季末，排名/预算类挑战此时结算。"""
    return m["month"] >= 12


def settle_with_metrics(save, data, state, m, news=True):
    """Apply rewards and, when possible, the inbox message. Mutates data."""
    total = 0
    results = []
    lines = []
    season_end = is_season_end(m)
    for ch in state["challenges"]:
        value = progress(ch, m, state["snapshot"])
        ok = achieved(ch, value)
        if ok and ch["kind"] in RANK_KINDS and not season_end:
            # 排名/预算类：等赛季末再结算，先记录进度
            ok = False
            results.append((ch, value, False, "赛季末结算"))
        if ok:
            total += ch["reward"]
        results.append((ch, ok, value))
        lines.append(f"  {'达成' if ok else '未达成'}  {ch['label']:<34} 当前 {fmt_value(ch, value):>10}"
                     f"  {'+' if ok else ''}{ch['reward'] if ok else 0:,} EUR")
    if total == 0 and not any(ch["kind"] in RANK_KINDS and achieved(ch, progress(ch, m, state["snapshot"])) for ch in state["challenges"]):
        total = -PENALTY
    print(f"赛季 {state['season']} 挑战结算")
    print("\n".join(lines))
    print(f"  合计: {'+' if total > 0 else ''}{total:,} EUR")
    set_team_budget(data, state["team_id"], max(0, m["budget"] + total))
    add_finance_income(data, m["date"], total, "赛季挑战奖励")
    adjust_balance(data, total)
    if news:
        msg = [f"赛季挑战结算（{state['season']} 赛季）："]
        for ch, ok, value in results:
            msg.append(f"{'达成' if ok else '未达成'} {ch['label']}（当前 {fmt_value(ch, value)}）")
        msg.append("")
        msg.append(f"合计 {'+' if total > 0 else ''}{total:,} EUR，已计入车队预算。")
        inject_news(data, "board@team.com", m["date"], make_safe("\n".join(msg)))
    state["settled"] = True
    state["settled_at"] = datetime.now().isoformat()
    state["result"] = total
    state["settled_date"] = m["date"]
    return total


def cmd_settle(save, dry_run, news=True):
    data = bytearray(read_cdb(str(save)))
    m = metrics(data)
    path = state_path(save, m["season"])
    if not path.exists():
        print(f"本赛季（{m['season']}）没有挑战")
        return
    state = json.loads(path.read_text(encoding="utf-8-sig"))
    if state["settled"]:
        print("已经结算过了")
        return
    results = []
    total = 0
    lines = []
    season_end = is_season_end(m)
    for ch in state["challenges"]:
        value = progress(ch, m, state["snapshot"])
        ok = achieved(ch, value)
        held = bool(ok and ch["kind"] in RANK_KINDS and not season_end)
        if held:
            ok = False
        if ok:
            total += ch["reward"]
        results.append((ch, ok, value))
        note = "（赛季末结算）" if held else ""
        lines.append(f"  {'达成' if ok else ('已完成' if held else '未达成')}  {ch['label']:<34} 当前 {fmt_value(ch, value):>10}"
                     f"  {'+' if ok else ''}{ch['reward'] if ok else 0:,} EUR{note}")
    if total == 0 and not any(ch["kind"] in RANK_KINDS and achieved(ch, progress(ch, m, state["snapshot"])) for ch in state["challenges"]):
        total = -PENALTY
    print(f"赛季 {state['season']} 挑战结算")
    print("\n".join(lines))
    print(f"  合计: {'+' if total > 0 else ''}{total:,} EUR")
    if dry_run:
        print("dry run: 存档未修改")
        return
    set_team_budget(data, state["team_id"], max(0, m["budget"] + total))
    add_finance_income(data, m["date"], total, "赛季挑战奖励")
    adjust_balance(data, total)
    if news:
        msg = [f"赛季挑战结算（{state['season']} 赛季）："]
        for ch, ok, value in results:
            msg.append(f"{'达成' if ok else '未达成'} {ch['label']}（当前 {fmt_value(ch, value)}）")
        msg.append("")
        msg.append(f"合计 {'+' if total > 0 else ''}{total:,} EUR，已计入车队预算。")
        inject_news(data, "board@team.com", m["date"], make_safe("\n".join(msg)))
    backup = save_with_backup(save, data)
    state["settled"] = True
    state["settled_at"] = datetime.now().isoformat()
    state["result"] = total
    state["settled_date"] = m["date"]
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已写入预算: {m['budget']:,} -> {max(0, m['budget'] + total):,} EUR（备份 {backup.name}）")


def cmd_notify(save):
    data = bytearray(read_cdb(str(save)))
    m = metrics(data)
    path = state_path(save, m["season"])
    if not path.exists():
        print(f"本赛季（{m['season']}）没有挑战，先运行 init")
        return
    state = json.loads(path.read_text(encoding="utf-8-sig"))
    if state["settled"]:
        print("赛季挑战已结算")
        return
    lines = [f"赛季挑战（{state['season']} 赛季，当前 {m['date']}）："]
    for i, ch in enumerate(state["challenges"], 1):
        value = progress(ch, m, state["snapshot"])
        mark = "已达成" if achieved(ch, value) else "进行中"
        lines.append(f"{i}. {ch['label']}（{mark}，当前 {fmt_value(ch, value)}，奖金 {ch['reward']:,} EUR）")
    lines.append("")
    lines.append("赛季末结算，达成发奖金，直接进车队预算。")
    inject_news(data, "board@team.com", m["date"], make_safe("\n".join(lines)))
    backup = save_with_backup(save, data)
    print(f"已写入游戏内通知，备份 {backup.name}")



def _write_settle(save, data, state, path, m):
    backup = save_with_backup(save, data)
    state["settled"] = True
    state["settled_at"] = datetime.now().isoformat()
    state["settled_date"] = m["date"]
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已写入预算并备份 {backup.name}")


def evaluate(state, m):
    total = 0
    results = []
    for ch in state["challenges"]:
        value = progress(ch, m, state["snapshot"])
        ok = achieved(ch, value)
        if ok:
            total += ch["reward"]
        results.append((ch, ok, value))
    if total == 0 and not any(ch["kind"] in RANK_KINDS and achieved(ch, progress(ch, m, state["snapshot"])) for ch in state["challenges"]):
        total = -PENALTY
    return total, results


def settle_msg(state, total, results, prefix=""):
    msg = [f"{prefix}赛季挑战结算（{state['season']} 赛季）："]
    for ch, ok, value in results:
        msg.append(f"{'达成' if ok else '未达成'} {ch['label']}（当前 {fmt_value(ch, value)}）")
    msg.append("")
    msg.append(f"合计 {'+' if total > 0 else ''}{total:,} EUR，已计入车队预算。")
    return make_safe("\n".join(msg))


def refresh_tasks(cloud_dir):
    """Live: 完成的任务立即换新，奖励累计到 pending（不写存档）。"""
    save = latest_save_in(Path(cloud_dir))
    if save is None:
        return None
    data = bytearray(read_cdb(str(save)))
    m = metrics(data)
    path = state_path(save, m["season"])
    if not path.exists():
        return None
    state = json.loads(path.read_text(encoding="utf-8-sig"))
    if state.get("settled"):
        return None
    collected = set(state.get("collected", [])) | set(state.get("rt_pending", []))
    changed = False
    season_end = is_season_end(m)
    for idx, ch in enumerate(state["challenges"]):
        key = ch.get("id") or ch.get("label")
        if key in collected:
            continue
        value = progress(ch, m, state["snapshot"])
        if not achieved(ch, value):
            continue
        if ch["kind"] in RANK_KINDS and not season_end:
            continue
        if ch.get("reward_type", "money") != "money":
            continue  # 非奖金奖励在主菜单结算时生效
        state["pending"] = int(state.get("pending", 0)) + int(ch["reward"])
        collected.add(key)
        changed = True
        if not season_end:
            try:
                state["challenges"][idx] = next_challenge(state, m)
            except Exception:
                pass
        print(f"任务达成: {ch['label']} +{ch['reward']:,} EUR（累计待结算）")
    if changed:
        state["collected"] = sorted(collected)
        path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    return save, m, path, state


def latest_save_in(cloud):
    best = None
    for f in Path(cloud).glob("*.cdb"):
        if "-" in f.stem:
            continue
        if best is None or f.stat().st_mtime > best.stat().st_mtime:
            best = f
    return best


def cmd_auto(cloud_dir):
    """Menu trigger: refresh completed tasks, then pay the pending pool at once."""
    save = latest_save_in(Path(cloud_dir))
    if save is None:
        print("没有找到生涯存档")
        return
    data = bytearray(read_cdb(str(save)))
    m = metrics(data)
    path = state_path(save, m["season"])
    if not path.exists():
        print(f"{save.name}: 本赛季还没有任务（回到菜单后自动生成）")
        return
    state = json.loads(path.read_text(encoding="utf-8-sig"))
    if state.get("settled"):
        print(f"{save.name}: 本赛季已结算")
        return
    collected = set(state.get("collected", [])) | set(state.get("rt_pending", []))
    season_end = is_season_end(m)
    changed_reward = False
    for idx, ch in enumerate(state["challenges"]):
        key = ch.get("id") or ch.get("label")
        if key in collected:
            continue
        value = progress(ch, m, state["snapshot"])
        if not achieved(ch, value):
            continue
        if ch["kind"] in RANK_KINDS and not season_end:
            continue
        rtype = ch.get("reward_type", "money")
        if rtype == "money":
            state["pending"] = int(state.get("pending", 0)) + int(ch["reward"])
            print(f"任务达成: {ch['label']} +{ch['reward']:,} EUR")
        else:
            try:
                import rewards as _rw
                info = _rw.apply_reward(state, data, m, ch)
                if info:
                    state.setdefault("reward_log", []).append(
                        {"date": m["date"], "task": ch["label"], "text": info["text"]})
                    print(f"任务达成: {ch['label']} -> {info['text']}")
                    changed_reward = True
            except Exception as exc:
                print(f"奖励应用失败: {exc}")
        collected.add(key)
        if not season_end:
            try:
                state["challenges"][idx] = next_challenge(state, m)
            except Exception:
                pass
    state["collected"] = sorted(collected)

    pending = int(state.get("pending", 0))
    if pending > 0 or changed_reward:
        if pending > 0:
            set_team_budget(data, state["team_id"], max(0, m["budget"] + pending))
            add_finance_income(data, m["date"], pending, "赛季挑战奖励")
            adjust_balance(data, pending)
            state["pending"] = 0
        state["paid_total"] = state.get("paid_total", 0) + pending
        backup = save_with_backup(save, data)
        path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"{save.name}: 本次结算 {'+' if pending > 0 else ''}{pending:,} EUR")
        print(f"预算: {m['budget']:,} -> {max(0, m['budget'] + pending):,} EUR（备份 {backup.name}）")
    else:
        path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"{save.name}: 暂无新增达成的任务")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=("init", "status", "settle", "notify", "auto", "snapshot", "panel"))
    ap.add_argument("--save", type=Path, required=False)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-news", action="store_true")
    ap.add_argument("--cloud", type=Path, default=None)
    ap.add_argument("--file", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()
    if args.command in ("init", "status", "settle", "notify") and not args.save:
        ap.error("--save is required for this command")
    if args.command == "auto" and not args.cloud:
        ap.error("--cloud is required for auto")
    if args.command == "snapshot" and not args.file:
        ap.error("--file is required for snapshot")
    if args.command == "init":
        cmd_init(args.save, news=False)
    elif args.command == "status":
        cmd_status(args.save)
    elif args.command == "settle":
        cmd_settle(args.save, args.dry_run, news=False)
    elif args.command == "notify":
        cmd_notify(args.save)
    elif args.command == "snapshot":
        cmd_snapshot(args.file)
    elif args.command == "panel":
        cmd_panel(args.save, args.out)
    else:
        cmd_auto(args.cloud)


if __name__ == "__main__":
    main()
