"""In-game real-time challenge settlement watcher.

While PCM2025 is running, this process polls the newest career save, checks the
cumulative season challenges, and for every newly achieved one writes a reward
into the mailbox of the patched DLL (in-game memory).  The DLL's daily hook
reads the mailbox and pays the money through the game's own finance code, so
the balance/HUD updates immediately inside the game.

usage:
  python tools/realtime_settle.py [--interval 6]
"""
import argparse
import json
import struct
import subprocess
import time
from pathlib import Path

import ctypes
import ctypes.wintypes as wt

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / "tools"))
import season_challenge as sc
from cdb import read_cdb

PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
PROCESS_VM_OPERATION = 0x0008

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)



LOG_PATH = ROOT / "build" / "realtime_watch.log"


def log(*args):
    line = " ".join(str(a) for a in args)
    print(line, flush=True)
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception:
        pass


class MODULEINFO(ctypes.Structure):
    _fields_ = [("lpBaseOfDll", ctypes.c_void_p), ("SizeOfImage", wt.DWORD),
                ("EntryPoint", ctypes.c_void_p)]


def find_pid():
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command",
             "(Get-Process PCM-Win64-Shipping -ErrorAction SilentlyContinue | Select-Object -First 1).Id"],
            stderr=subprocess.DEVNULL).decode().strip()
        return int(out) if out else None
    except Exception:
        return None


HMODULE = ctypes.c_void_p
psapi.EnumProcessModules.argtypes = [wt.HANDLE, ctypes.POINTER(HMODULE), wt.DWORD, ctypes.POINTER(wt.DWORD)]
psapi.GetModuleInformation.argtypes = [wt.HANDLE, HMODULE, ctypes.POINTER(MODULEINFO), wt.DWORD]
psapi.GetModuleBaseNameW.argtypes = [wt.HANDLE, HMODULE, wt.LPWSTR, wt.DWORD]


def module_base(pid):
    h = kernel32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ | PROCESS_VM_WRITE | PROCESS_VM_OPERATION, False, pid)
    if not h:
        return None, None
    mods = (HMODULE * 1024)()
    needed = wt.DWORD(0)
    if not psapi.EnumProcessModules(h, mods, ctypes.sizeof(mods), ctypes.byref(needed)):
        return None, h
    for i in range(needed.value // ctypes.sizeof(HMODULE)):
        info = MODULEINFO()
        if psapi.GetModuleInformation(h, mods[i], ctypes.byref(info), ctypes.sizeof(info)):
            name = ctypes.create_unicode_buffer(260)
            psapi.GetModuleBaseNameW(h, mods[i], name, 260)
            if "GameCyclingDLL" in name.value:
                return info.lpBaseOfDll, h
    return None, h


def read_mem(h, addr, size):
    buf = ctypes.create_string_buffer(size)
    got = ctypes.c_size_t(0)
    if not kernel32.ReadProcessMemory(h, ctypes.c_void_p(addr), buf, size, ctypes.byref(got)):
        return None
    return buf.raw[:got.value]


def write_mem(h, addr, data):
    written = ctypes.c_size_t(0)
    return bool(kernel32.WriteProcessMemory(h, ctypes.c_void_p(addr), data, len(data), ctypes.byref(written)))



_NAME_CACHE = {}


def team_name_ptr(h, name):
    """Locate the team-name string once and cache the address for this process."""
    key = name
    cached = _NAME_CACHE.get(key)
    if cached:
        raw = read_mem(h, cached, len(name) + 1)
        if raw and raw.startswith(name.encode("utf-8")):
            return cached
    for pat in (name.encode("utf-8"), name.encode("utf-16-le"),
                name.split(" - ")[0].encode("utf-8")):
        hits = scan_memory(h, pat, limit=4096 * 1024 * 1024)
        for addr in hits:
            raw = read_mem(h, addr, min(len(pat) + 8, 64))
            if raw and raw.startswith(pat):
                _NAME_CACHE[key] = addr
                log(f"球队名内存地址: {addr:#x}")
                return addr
    return None


def scan_memory(h, needle, limit=4096 * 1024 * 1024):
    """Find the first readable occurrence of `needle` in the process memory."""
    addr = 0
    found = []
    total = 0
    while total < limit:
        class MBI(ctypes.Structure):
            _fields_ = [("BaseAddress", ctypes.c_ulonglong), ("AllocationBase", ctypes.c_ulonglong),
                        ("AllocationProtect", wt.DWORD), ("__a1", wt.DWORD),
                        ("RegionSize", ctypes.c_ulonglong), ("State", wt.DWORD),
                        ("Protect", wt.DWORD), ("Type", wt.DWORD), ("__a2", wt.DWORD)]
        mbi = MBI()
        if not kernel32.VirtualQueryEx(h, ctypes.c_void_p(addr), ctypes.byref(mbi), ctypes.sizeof(mbi)):
            break
        size = mbi.RegionSize
        if (mbi.State == 0x1000 and size < 64 * 1024 * 1024
                and mbi.Protect in (0x04, 0x20, 0x40, 0x02, 0x80, 0x08)):
            raw = read_mem(h, addr, size)
            if raw:
                off = raw.find(needle)
                while off >= 0:
                    found.append(addr + off)
                    off = raw.find(needle, off + 1)
                    if len(found) > 8:
                        return found
                total += len(raw)
        addr += size
    return found



def latest_save():
    best = None
    for f in sc.DEFAULT_CLOUD.glob("*.cdb"):
        if "-" in f.stem:
            continue
        if best is None or f.stat().st_mtime > best.stat().st_mtime:
            best = f
    return best


def team_name_of(data, team_id):
    teams = sc.load_cols(data, "DYN_team")
    for i in range(len(teams["IDteam"])):
        if teams["IDteam"][i] == team_id:
            return str(teams["gene_sz_name"][i])
    raise SystemExit("team not found")


def settle_once(h, mailbox_rva, save):
    """Try to pay every newly achieved cumulative challenge. Returns count."""
    meta = json.loads((ROOT / "build" / "realtime_meta.json").read_text())
    base, _ = module_base_pid_cached
    mailbox = base + mailbox_rva
    data = bytearray(read_cdb(str(save)))
    m = sc.metrics(data)
    path = sc.state_path(save, m["season"])
    if not path.exists():
        return 0
    state = json.loads(path.read_text(encoding="utf-8-sig"))
    if state.get("settled"):
        return 0
    paid = set(state.get("collected", []))
    paid_now = 0
    season_end = sc.is_season_end(m)
    for idx, ch in enumerate(state["challenges"]):
        key = ch.get("id") or ch.get("label")
        if key in paid:
            continue
        value = sc.progress(ch, m, state["snapshot"])
        if not sc.achieved(ch, value):
            continue
        if ch["kind"] in sc.RANK_KINDS and not season_end:
            continue
        if ch.get("reward_type", "money") != "money":
            continue  # 成长/减龄奖励在主菜单结算时生效
        amount = int(ch["reward"])
        team_name = team_name_of(data, int(m["team_id"]))
        ptr = team_name_ptr(h, team_name)
        if not ptr:
            log(f"找不到球队名内存地址: {team_name}")
            return paid_now
        # 记录“已写入邮箱、等待比赛奖金发放时入账”的任务，避免主菜单重复结算
        rt_pending = set(state.get("rt_pending", []))
        rt_pending.add(key)
        state["rt_pending"] = sorted(rt_pending)
        path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        payload = struct.pack("<iiQ", amount, 1, ptr)
        if not write_mem(h, mailbox, payload):
            log("写 mailbox 失败")
            return paid_now
        # wait until the DLL consumes it (flag -> 0)
        for _ in range(40):
            time.sleep(0.25)
            raw = read_mem(h, mailbox + 4, 4)
            if raw is None:
                return paid_now
            if struct.unpack("<i", raw)[0] == 0:
                break
        else:
            log(f"{ch['label']}: DLL 未在 10 秒内处理（可能未进入下一天）")
            continue
        paid.add(key)
        state["collected"] = sorted(paid)
        state["rt_pending"] = sorted(set(state.get("rt_pending", [])) - {key})
        state["realtime_total"] = state.get("realtime_total", 0) + amount
        try:
            state["challenges"][idx] = sc.next_challenge(state, m)
        except Exception:
            pass
        path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        paid_now += 1
        log(f"实时结算: {ch['label']} +{amount:,} EUR（已在游戏内到账）")
    return paid_now


module_base_pid_cached = (None, None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--interval", type=float, default=6.0)
    args = ap.parse_args()
    mailbox_meta = ROOT / "build" / "mailbox_meta.json"
    realtime_meta = ROOT / "build" / "realtime_meta.json"
    if mailbox_meta.exists():
        meta = json.loads(mailbox_meta.read_text())
    else:
        meta = json.loads(realtime_meta.read_text())
    mailbox_rva = meta["mailbox_rva"]
    log(f"实时结算守护启动，mailbox rva {mailbox_rva:#x}")
    last = None
    while True:
        pid = find_pid()
        if not pid:
            if last is not None:
                log("游戏已退出，守护结束")
                return
            time.sleep(2)
            continue
        base, h = module_base(pid)
        if not base:
            time.sleep(2)
            continue
        global module_base_pid_cached
        module_base_pid_cached = (base, h)
        if last != (pid, base):
            log(f"已连接游戏 pid={pid} base={base:#x} mailbox={base + mailbox_rva:#x}")
            last = (pid, base)
        try:
            save = latest_save()
            if save:
                settle_once(h, mailbox_rva, save)
        except Exception as exc:
            log("循环异常:", exc)
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
