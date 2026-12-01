"""Settle season challenges when the game returns to the main menu.

The game writes "DisplayPage: Page_Principale(7)" into its log every time the
main menu is shown.  PCMS accepts save edits made while sitting on that menu
(load the save right after and the edits are there), so this watcher runs the
challenge settlement at that moment - no need to quit the game.

usage:
  python tools/menu_settle.py [--log <game log path>]
"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import season_challenge as sc

DEFAULT_LOG = Path(r"C:\Users\ice\AppData\Roaming\Pro Cycling Manager 2025\Pro Cycling Manager 2025.log")
DEFAULT_CLOUD = sc.DEFAULT_CLOUD
LOG_FILE = ROOT / "build" / "menu_settle.log"


def log(msg):
    print(msg, flush=True)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(msg + "\n")
    except Exception:
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", type=Path, default=DEFAULT_LOG)
    ap.add_argument("--cloud", type=Path, default=DEFAULT_CLOUD)
    ap.add_argument("--interval", type=float, default=2.0)
    args = ap.parse_args()

    # 单实例锁：避免启动器/手动多次启动造成重复结算
    lock = ROOT / "build" / "menu_settle.lock"
    if lock.exists():
        try:
            old = int(lock.read_text().strip())
            import ctypes
            h = ctypes.windll.kernel32.OpenProcess(0x1000, False, old)
            if h:
                ctypes.windll.kernel32.CloseHandle(h)
                log("已有菜单结算守护在运行，退出")
                return
        except Exception:
            pass
    lock.write_text(str(__import__("os").getpid()))

    game_log = Path(args.log)
    if not game_log.exists():
        log(f"找不到游戏日志: {game_log}")
        return
    pos = game_log.stat().st_size
    log(f"菜单结算守护启动（等待回到主菜单），日志: {game_log.name}")

    while True:
        try:
            size = game_log.stat().st_size
        except FileNotFoundError:
            time.sleep(args.interval)
            continue
        if size < pos:          # 日志被截断/重建
            pos = 0
        if size > pos:
            with open(game_log, "r", encoding="utf-8", errors="replace") as fh:
                fh.seek(pos)
                chunk = fh.read()
                pos = fh.tell()
            if "DisplayPage: Page_Principale(7)" in chunk:
                log("检测到回到主菜单，开始结算存档...")
                try:
                    sc.cmd_auto(args.cloud)
                except Exception as exc:
                    log(f"结算失败: {exc}")
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
