"""Build the release zip from build/payload."""
import hashlib, json, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAYLOAD = ROOT / "build" / "payload"
VERSION = "v0.2.0-preview"
OUT = ROOT / "dist" / f"PCM25-ZH-{VERSION}.zip"


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    dll = PAYLOAD / "GameCyclingDLL_Master.dll"
    pak = PAYLOAD / "pakchunk99-PCM2025ZH_P.pak"
    manifest = dict(version=VERSION, dll_sha256=sha(dll), pak_sha256=sha(pak),
                    pak_size=pak.stat().st_size)
    (PAYLOAD / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    OUT.parent.mkdir(exist_ok=True)
    files = [dll, pak, PAYLOAD / "manifest.json", ROOT / "Install.ps1",
             ROOT / "安装汉化.cmd", ROOT / "卸载汉化.cmd", ROOT / "使用说明.txt",
             ROOT / "启动游戏-自动挑战.cmd",
             ROOT / "docs/PCM25_MECHANICS.md"]
    tools = ["save_backup.py", "set_contract_years.py", "season_challenge.py",
             "news_inject.py", "append_row.py", "basedb.py", "patch_china_slots.py",
             "set_national_invite.py", "auto_play.ps1", "cdb.py", "extract.py",
             "rewrite_riders.py"]
    tool_files = [ROOT / "tools" / t for t in tools if (ROOT / "tools" / t).is_file()]
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        for f in files:
            arc = "payload/" + f.name if f.parent == PAYLOAD else f.name
            z.write(f, arc)
        for f in tool_files:
            z.write(f, "tools/" + f.name)
    print(f"release: {OUT}  {OUT.stat().st_size/1024/1024:.1f} MB")
    print("sha256:", sha(OUT))


if __name__ == "__main__":
    main()
