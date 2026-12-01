"""Auto-settle season challenges when the player leaves the career.

Two triggers:
1. the game log shows the return-to-menu markers (DisplayPage Page_Home from
   Page_Principale / QuitGame state switch);
2. fallback: the newest career save stopped changing for 8 seconds (the game
   finished writing it).

Settlement only edits the save file, which is safe while the game sits on the
menu; the player loads the save again to see the money and the refreshed tasks.

usage:
  python tools/menu_settle.py [--log <game log>] [--cloud <cloud dir>]
"""
import argparse
import io
import sys
import time
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import season_challenge as sc

DEFAULT_LOG = Path(r"C:\Users\ice\AppData\Roaming\Pro Cycling Manager 2025\Pro Cycling Manager 2025.log")
DEFAULT_CLOUD = sc.DEFAULT_CLOUD
LOG_FILE = ROOT / "build" / "menu_settle.log"

MARKERS = (
    "DisplayPage: Page_Home(1) [from: Page_Principale(7)]",
    "DisplayPage: Page_Home(1) [from: Page_PreRace(16)]",
    "[game] switching from state MainPage to state Home with action QuitGame",
    "DisplayPage: Page_Home(1) [from: Page_Intro(12)]",
)


def log(msg):
    print(msg, flush=True)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(msg + "\n")
    except Exception:
        pass


def settle(cloud):
    buf = io.StringIO()
    with redirect_stdout(buf):
        sc.cmd_auto(cloud)
    out = buf.getvalue()
    tries = 0
    while "Permission denied" in out and tries < 3:
        time.sleep(2)
        buf = io.StringIO()
        with redirect_stdout(buf):
            sc.cmd_auto(cloud)
        out = buf.getvalue()
        tries += 1
    for line in out.splitlines():
        log(line)
    return out


def newest_save(cloud):
    best = None
    for f in Path(cloud).glob("*.cdb"):
        if "-" in f.stem:
            continue
        if best is None or f.stat().st_mtime > best.stat().st_mtime:
            best = f
    return best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", type=Path, default=DEFAULT_LOG)
    ap.add_argument("--cloud", type=Path, default=DEFAULT_CLOUD)
    ap.add_argument("--interval", type=float, default=2.0)
    ap.add_argument("--idle", type=float, default=8.0)
    args = ap.parse_args()

    game_log = Path(args.log)
    if not game_log.exists():
        log(f"找不到游戏日志: {game_log}")
        return
    pos = game_log.stat().st_size
    save = newest_save(args.cloud)
    last_mtime = save.stat().st_mtime if save else 0
    last_change = 0.0
    last_refresh = 0.0
    log(f"菜单结算守护启动（日志触发 + 存档静置 {args.idle:.0f}s 触发）")

    while True:
        # --- 触发器 1：日志页面标记 ---
        try:
            size = game_log.stat().st_size
        except FileNotFoundError:
            size = 0
        if size < pos:
            pos = 0
        if size > pos:
            try:
                with open(game_log, "r", encoding="utf-8", errors="replace") as fh:
                    fh.seek(pos)
                    chunk = fh.read()
                    pos = fh.tell()
            except Exception:
                chunk = ""
            if any(m in chunk for m in MARKERS):
                log("检测到回到主菜单，等 5 秒后结算...")
                time.sleep(5)
                settle(args.cloud)

        # --- 触发器 2：存档写完并静置 ---
        try:
            cur = newest_save(args.cloud)
            if cur is not None:
                mt = cur.stat().st_mtime
                if mt != last_mtime:
                    last_mtime = mt
                    last_change = time.time()
                elif last_change and time.time() - last_change >= args.idle:
                    last_change = 0.0
                    log("存档写完并静置，开始结算...")
                    settle(args.cloud)
        except Exception:
            pass

        # 游戏运行中：定期刷新任务（完成即换新，奖励进待结算池）
        now = time.time()
        if now - last_refresh >= 15:
            last_refresh = now
            try:
                import io as _io
                from contextlib import redirect_stdout as _rd
                buf = _io.StringIO()
                with _rd(buf):
                    sc.refresh_tasks(args.cloud)
                for line in buf.getvalue().splitlines():
                    log(line)
            except Exception as exc:
                log(f"刷新任务失败: {exc}")

        time.sleep(args.interval)


if __name__ == "__main__":
    main()
