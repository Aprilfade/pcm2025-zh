"""Migrate the PCM2026 Chinese translation memory onto PCM2025's Local.cdb.

Matching strategy
-----------------
1. Exact: the English source SHA256 of the PCM2025 row matches a translation
   recorded from PCM2026 (translations/source-26-zh-CN.json).
2. Fuzzy: normalized English text (case/whitespace/quotes collapsed) is
   compared with PCM2026 English sources; a unique best match at or above the
   ratio threshold is accepted and marked `fuzzy` so it can be reviewed.
3. Everything else stays untranslated and is listed in the report.

Rows that are pure codes, numbers, placeholders or the game's own TODO markers
are marked `preserved` and keep the original English text.

usage:
  python tools/migrate_from_26.py [--fuzzy 0.9] [--report docs/PCM25_MIGRATION.md]
"""
import argparse
import difflib
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from cdb import read_cdb
from extract import table_columns

PCM26_JSON = ROOT / "translations" / "source-26-zh-CN.json"
PCM25_DB = ROOT / "build" / "assets" / "PCM" / "Content" / "Database" / "Local.cdb"
PCM26_DB = [
    Path(r"D:\Desktop\work\pcm2026-汉化\build\assets\PCM\Content\Database\Local.cdb"),
    Path(r"D:\Desktop\work\pcm2026-汉化\build\assets\PCM\Content\Database\OfficialLocal.cdb"),
]

PRESERVE_RE = re.compile(
    r"^(?:[\s\W\d]*|\$[A-Z0-9_]+|§§§TODO.*|[A-Z0-9 .+\-/]{1,6}|[A-Z]{2,4})$"
)


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def norm(text):
    text = text.replace("\u2019", "'").replace("\u2018", "'")
    text = text.replace("\u201c", '"').replace("\u201d", '"')
    text = text.replace("\u00a0", " ")
    return re.sub(r"\s+", " ", text).strip().lower()


def read_loc(path):
    data = read_cdb(str(path))
    return {c["name"]: c["values"] for c in table_columns(data, "LOC")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fuzzy", type=float, default=0.9)
    ap.add_argument("--report", type=Path, default=ROOT / "docs" / "PCM25_MIGRATION.md")
    args = ap.parse_args()

    old = json.loads(PCM26_JSON.read_text(encoding="utf-8"))
    by_sha = {e["source_sha256"]: e["zh"] for e in old if e.get("zh")}

    # PCM2026 English sources (both language databases) for fuzzy matching
    src26 = []  # (normalized, english, zh)
    seen = set()
    for db in PCM26_DB:
        if not db.exists():
            print(f"缺少 {db}"); continue
        loc26 = read_loc(db)
        n26 = len(loc26["IDloc"])
        for i in range(n26):
            en = loc26["gene_sz_english"][i]
            if not isinstance(en, str) or not en.strip():
                continue
            zh = by_sha.get(sha(en))
            if not zh or en in seen:
                continue
            seen.add(en)
            src26.append((norm(en), en, zh))
    print(f"PCM2026 英文源: {len(src26)}（可模糊匹配）")

    loc25 = read_loc(PCM25_DB)
    n25 = len(loc25["IDloc"])
    entries = []
    stats = Counter()
    untranslated = []
    for i in range(n25):
        idloc = loc25["IDloc"][i]
        en = loc25["gene_sz_english"][i]
        en = en if isinstance(en, str) else ""
        key = loc25["CONSTANT"][i] if isinstance(loc25["CONSTANT"][i], str) else ""
        if not en.strip():
            stats["empty"] += 1
            entries.append(dict(idloc=idloc, strid=key, source_sha256=sha(en), zh="", status="empty"))
            continue
        exact = by_sha.get(sha(en))
        if exact:
            stats["exact"] += 1
            entries.append(dict(idloc=idloc, strid=key, source_sha256=sha(en), zh=exact, status="exact"))
            continue
        if PRESERVE_RE.match(en.strip()):
            stats["preserved"] += 1
            entries.append(dict(idloc=idloc, strid=key, source_sha256=sha(en), zh=en, status="preserved"))
            continue
        target = norm(en)
        tl = len(target)
        best = []
        for src_norm, src_en, zh in src26:
            sl = len(src_norm)
            if abs(tl - sl) > max(12, int(0.35 * max(tl, sl))):
                continue
            sm = difflib.SequenceMatcher(None, target, src_norm)
            if sm.quick_ratio() < args.fuzzy:
                continue
            ratio = sm.ratio()
            if ratio >= args.fuzzy:
                best.append((ratio, src_en, zh))
        best.sort(reverse=True)
        if best:
            top_ratio = best[0][0]
            ties = {b[2] for b in best if top_ratio - b[0] < 0.02}
            if len(ties) == 1:
                stats["fuzzy"] += 1
                entries.append(dict(idloc=idloc, strid=key, source_sha256=sha(en),
                                    zh=best[0][2], status="fuzzy",
                                    matched_en=best[0][1], ratio=round(top_ratio, 3)))
                continue
            stats["ambiguous"] += 1
        else:
            stats["unmatched"] += 1
        untranslated.append(dict(idloc=idloc, strid=key, en=en))
        entries.append(dict(idloc=idloc, strid=key, source_sha256=sha(en), zh="", status="untranslated"))

    out = ROOT / "translations" / "zh-CN.json"
    out.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")

    total = n25
    translatable = total - stats["empty"] - stats["preserved"]
    covered = stats["exact"] + stats["fuzzy"]
    print(f"PCM2025 LOC 行: {total}")
    print(f"  空英文: {stats['empty']}")
    print(f"  保留原样: {stats['preserved']}")
    print(f"  精确匹配: {stats['exact']}")
    print(f"  模糊匹配(>={args.fuzzy}): {stats['fuzzy']}")
    print(f"  歧义未采纳: {stats['ambiguous']}")
    print(f"  未匹配: {stats['unmatched']}")
    print(f"  可翻译行覆盖率: {covered}/{translatable} = {covered/max(1,translatable)*100:.1f}%")
    print(f"输出: {out}")

    lines = [
        "# PCM2025 译文迁移报告",
        "",
        f"- PCM2025 LOC 行数：{total}",
        f"- 空英文：{stats['empty']}",
        f"- 保留原样（代码/占位符）：{stats['preserved']}",
        f"- 精确匹配（SHA256）：{stats['exact']}",
        f"- 模糊匹配（阈值 {args.fuzzy}）：{stats['fuzzy']}",
        f"- 歧义未采纳：{stats['ambiguous']}",
        f"- 未匹配：{stats['unmatched']}",
        f"- **可翻译行覆盖率：{covered}/{translatable} = {covered/max(1,translatable)*100:.1f}%**",
        "",
        "## 未匹配样例（前 40 条）",
        "",
    ]
    for row in untranslated[:40]:
        lines.append(f"- `{row['idloc']}` `{row['strid']}`: {row['en'][:100]}")
    args.report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"报告: {args.report}")


if __name__ == "__main__":
    main()
