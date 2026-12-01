"""Extract the PCM2025 files needed for the localization from the game paks.

The language database and font definitions are stored inside the game paks and
compressed with Oodle, so an Oodle runtime library (OodleLZ_Decompress) is
required. Point --oodle at any Oodle Data DLL you are licensed to use (for
example the one shipped with another Unreal Engine title on your machine).

usage:
  python tools/pcm2025_pak_extract.py --game "<...>\Pro Cycling Manager 2025" --oodle "<path>\oodle-data-shared.dll"

Extracted files go to build/assets/... and are git-ignored (game resources are
never committed).
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import pak_reader

WANTED_DB = [
    "PCM/Content/Database/Local.cdb",
    "PCM/Content/Database/OfficialRelease.cdb",
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--game", type=Path, required=True, help="PCM2025 install root")
    ap.add_argument("--oodle", type=Path, required=True, help="Oodle Data DLL with OodleLZ_Decompress")
    ap.add_argument("--out", type=Path, default=ROOT / "build" / "assets", help="output root")
    args = ap.parse_args()

    paks = args.game / "PCM" / "Content" / "Paks"
    if not paks.is_dir():
        raise SystemExit(f"paks not found: {paks}")
    pak_reader.OODLE = str(args.oodle)
    pak_reader.OUT = args.out

    extracted = 0
    for pak in sorted(paks.glob("pakchunk*-Windows.pak")):
        try:
            info, files = pak_reader.inspect(pak)
        except Exception as exc:
            print(f"{pak.name}: 跳过（{str(exc)[:100]}）")
            continue
        hits = [f for f in files if f.get("extracted_sha256")]
        if not hits:
            continue
        print(f"{pak.name}: 解出 {len(hits)} 个文件")
        for f in hits:
            print(f"   {f['path']}  {f['size']} bytes")
        extracted += len(hits)
    print(f"\n完成：共解出 {extracted} 个文件到 {args.out}")
    db_dir = args.out / "PCM" / "Content" / "Database"
    fonts = args.out / "PCM" / "Content" / "Gui" / "fonts"
    if db_dir.exists():
        print("数据库：", [p.name for p in sorted(db_dir.glob('*.cdb'))])
    if fonts.exists():
        print("字体 def：", len(list(fonts.glob('*.def'))), "个")


if __name__ == "__main__":
    main()
