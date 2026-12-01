"""Backup / restore PCM2025 career saves so mechanics can be tested quickly.

A career save is a set of three files in the Steam Cloud folder:
Career_N.cdb / Career_N.cdi / Career_N.bkp.  A backup copies the whole set and
records the in-game date + hashes, so a contract test can be rolled back in
seconds (save in-game at the negotiation screen, sign, inspect, restore).

usage:
  python tools/save_backup.py backup            # back up all Career_*.cdb
  python tools/save_backup.py backup --name Career_1
  python tools/save_backup.py list
  python tools/save_backup.py restore --id <backup-id> [--name Career_1]
  python tools/save_backup.py restore --latest --name Career_1
"""
import argparse
import hashlib
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from cdb import read_cdb
from extract import table_columns

DEFAULT_SAVE_DIR = Path(r"C:\Users\ice\AppData\Roaming\Pro Cycling Manager 2025\Cloud\76561198399095160")
BACKUP_DIR = ROOT / "build" / "save_backups"


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save_date(cdb_path):
    try:
        cols = {c["name"]: c["values"] for c in table_columns(read_cdb(str(cdb_path)), "GAM_config")}
        return cols["gene_i_date"][0]
    except Exception:
        return None


def career_names(save_dir):
    """All career-style saves: Career_N and ProCyclist_N (mode 2)."""
    names = set()
    for pat in ("Career_*.cdb", "ProCyclist_*.cdb"):
        for p in Path(save_dir).glob(pat):
            stem = p.stem
            if "-" in stem:  # weekly save copies
                continue
            names.add(stem)
    return sorted(names)


def cmd_backup(save_dir, name):
    save_dir = Path(save_dir)
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    names = [name] if name else career_names(save_dir)
    made = []
    for n in names:
        src = save_dir / f"{n}.cdb"
        if not src.is_file():
            print(f"{n}: 存档不存在，跳过")
            continue
        folder = BACKUP_DIR / f"{stamp}_{n}"
        folder.mkdir(parents=True, exist_ok=True)
        files = {}
        for ext in (".cdb", ".cdi", ".bkp"):
            p = save_dir / f"{n}{ext}"
            if p.is_file():
                shutil.copy2(p, folder / p.name)
                files[p.name] = sha256(p)
        meta = dict(id=f"{stamp}_{n}", career=n, created=datetime.now().isoformat(),
                    date=save_date(src), files=files, source=str(save_dir))
        (folder / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        made.append(meta)
        print(f"[OK] {n}: 日期 {meta['date']} -> {folder}")
    if made:
        print(f"\n备份完成：共 {len(made)} 个。还原：python tools/save_backup.py restore --id <id>")


def cmd_list():
    if not BACKUP_DIR.exists():
        print("还没有备份")
        return
    for meta_path in sorted(BACKUP_DIR.glob("*/meta.json")):
        try:
            m = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        print(f"{m['id']:<28} 日期 {str(m.get('date')):<10} 文件 {len(m['files'])}")


def cmd_restore(save_dir, backup_id, name):
    save_dir = Path(save_dir)
    if backup_id == "latest":
        metas = sorted(BACKUP_DIR.glob("*/meta.json"))
        if not metas:
            raise SystemExit("还没有备份")
        candidates = []
        for mp in metas:
            m = json.loads(mp.read_text(encoding="utf-8"))
            if not name or m["career"] == name:
                candidates.append(m)
        if not candidates:
            raise SystemExit(f"没有 {name} 的备份")
        meta = max(candidates, key=lambda m: m["created"])
    else:
        folder = BACKUP_DIR / backup_id
        meta_path = folder / "meta.json"
        if not meta_path.is_file():
            raise SystemExit(f"找不到备份 {backup_id}")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if name and meta["career"] != name:
        print(f"警告：备份属于 {meta['career']}，但要求还原到 {name}")
    folder = BACKUP_DIR / meta["id"]
    for fname in meta["files"]:
        src = folder / fname
        dst = save_dir / fname
        shutil.copy2(src, dst)
        print(f"[OK] {fname} -> {dst}")
    print(f"还原完成（{meta['career']} 日期 {meta.get('date')}）")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=("backup", "restore", "list"))
    ap.add_argument("--save-dir", type=Path, default=DEFAULT_SAVE_DIR)
    ap.add_argument("--name", default=None)
    ap.add_argument("--id", default=None, help="备份 id（backup 目录名），或 latest")
    args = ap.parse_args()
    if args.command == "backup":
        cmd_backup(args.save_dir, args.name)
    elif args.command == "list":
        cmd_list()
    else:
        if not args.id:
            raise SystemExit("restore 需要 --id <备份id 或 latest>")
        cmd_restore(args.save_dir, args.id, args.name)


if __name__ == "__main__":
    main()
