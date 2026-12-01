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




def notify(title, text):
    """Window notification (safe, does not touch the game)."""
    ps = f"""
Add-Type -AssemblyName System.Windows.Forms
$n = New-Object System.Windows.Forms.NotifyIcon
$n.Icon = [System.Drawing.SystemIcons]::Information
$n.Visible = $true
$n.ShowBalloonTip(6000, "{title}", "{text}", [System.Windows.Forms.ToolTipIcon]::Info)
Start-Sleep -Seconds 7
$n.Dispose()
"""
    try:
        subprocess.run(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                       capture_output=False, timeout=15)
    except Exception:
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", type=Path, default=DEFAULT_LOG)
    ap.add_argument("--cloud", type=Path, default=DEFAULT_CLOUD)
    ap.add_argument("--interval", type=float, default=2.0)
    args = ap.parse_args()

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
            # 退出生涯/回主菜单的多种标记
            trigger = False
            for marker in (
                "DisplayPage: Page_Home(1) [from: Page_Principale(7)]",
                "DisplayPage: Page_Home(1) [from: Page_PreRace(16)]",
                "[game] switching from state MainPage to state Home with action QuitGame",
                "DisplayPage: Page_Home(1) [from: Page_Intro(12)]",
            ):
                if marker in chunk:
                    trigger = True
                    break
            if trigger:
                log("检测到回到主菜单，开始结算存档...")
                time.sleep(5)   # 等游戏把存档写完
                try:
                    import io
                    from contextlib import redirect_stdout
                    buf = io.StringIO()
                    with redirect_stdout(buf):
                        sc.cmd_auto(args.cloud)
                    out = buf.getvalue()
                    retry = 0
                    while "Permission denied" in out and retry < 3:
                        time.sleep(2)
                        buf = io.StringIO()
                        with redirect_stdout(buf):
                            sc.cmd_auto(args.cloud)
                        out = buf.getvalue()
                        retry += 1
                    for line in out.splitlines():
                        log(line)
                    amount = None
                    for line in out.splitlines():
                        if "本次结算" in line and "+" in line:
                            digits = "".join(ch for ch in line.split("+")[-1].split()[0] if ch.isdigit())
                            if digits:
                                amount = int(digits)
                    if amount:
                        notify("PCM2025 赛季挑战", f"任务达成，奖金 +{amount:,} EUR 已入账（存档）")
                except Exception as exc:
                    log(f"结算失败: {exc}")
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
