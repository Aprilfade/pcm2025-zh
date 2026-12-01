"""Build the PCM2025 language database patch and the overlay pak.

Steps
-----
1. Read build/assets/PCM/Content/Database/Local.cdb (the game's language DB).
2. Replace the `gene_sz_danish` column with the migrated Chinese text
   (translations/zh-CN.json, statuses exact/fuzzy). Rows without a translation
   keep their original text; preserved rows keep the English original.
3. Write build/payload/Local.cdb and pack it into an uncompressed UE overlay
   pak (pakchunk99-PCM2025ZH_P.pak) using the same v8 format that the PCM2026
   project uses for its overlay.

usage:
  python tools/build_locale.py [--test-english] [--out build/payload]

--test-english also replaces the English column, so the Chinese shows up even
when the game is not set to Danish; useful for render smoke tests.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from cdb import read_cdb, write_cdb
from extract import table_columns
from rewrite_riders import rebuild_string_column, read_strings
from pcm2026_probe import build_pak

LOCAL_DB = ROOT / "build" / "assets" / "PCM" / "Content" / "Database" / "Local.cdb"
TRANSLATIONS = ROOT / "translations" / "zh-CN.json"
PAK_NAME = "pakchunk99-PCM2025ZH_P.pak"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--test-english", action="store_true")
    ap.add_argument("--out", type=Path, default=ROOT / "build" / "payload")
    args = ap.parse_args()

    data = bytearray(read_cdb(str(LOCAL_DB)))
    cols = {c["name"]: c["values"] for c in table_columns(bytes(data), "LOC")}
    rows = len(cols["IDloc"])
    translations = json.loads(TRANSLATIONS.read_text(encoding="utf-8"))
    by_id = {t["idloc"]: t for t in translations}

    read_strings(data, "LOC", "gene_sz_danish")   # sanity read, values fetched below
    new_danish = {}
    new_english = {}
    stats = {"translated": 0, "kept": 0, "preserved": 0}
    for i in range(rows):
        ident = cols["IDloc"][i]
        entry = by_id.get(ident)
        if not entry:
            stats["kept"] += 1
            continue
        if entry.get("status") in ("exact", "fuzzy", "auto") and entry.get("zh"):
            new_danish[i] = entry["zh"]
            if args.test_english:
                new_english[i] = entry["zh"]
            stats["translated"] += 1
        elif entry.get("status") == "preserved":
            stats["preserved"] += 1
        else:
            stats["kept"] += 1

    rebuild_string_column(data, "LOC", "gene_sz_danish", new_danish)
    if args.test_english:
        rebuild_string_column(data, "LOC", "gene_sz_english", new_english)

    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    db_path = out / "Local.cdb"
    write_cdb(str(db_path), bytes(data))
    print(f"Local.cdb 已生成: {db_path}")
    print(f"  翻译写入: {stats['translated']}  保留原样: {stats['preserved']}  未翻译保留原文: {stats['kept']}")
    if args.test_english:
        print("  英文列也替换了（渲染测试用）")

    pak_path = out / PAK_NAME
    digest = build_pak(pak_path, {"PCM/Content/Database/Local.cdb": bytes(read_cdb(str(db_path)))})
    print(f"overlay pak: {pak_path}")
    print(f"  sha256: {digest}  size: {pak_path.stat().st_size}")


if __name__ == "__main__":
    main()
