"""Diagnose how far the local game install has drifted from this repository.

Read-only with respect to the game: it never writes into the game folder. It
extracts the 14 tracked resources into a temporary directory, compares their
hashes against resources.json, checks the original DLL against the known build
profiles, and reports how translations/zh-CN.json lines up with the installed
Local.cdb.

Rows that the project deliberately leaves in English (country names and similar)
are not recorded in translations/zh-CN.json, so "new in this build" has to be
measured against a baseline of the previous source set. The baseline is taken
from build/catalog.json (written by the last successful build), else from
--baseline, else one is created for the next run.

Exit codes: 0 = supported (ready to build), 1 = adaptation required, 2 = error.
"""

import argparse
import atexit
import hashlib
import json
import re
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import pak_reader
import pcm2026_cjk
from cdb import read_cdb
from extract import table_columns

GAME_HINT = 'Pro Cycling Manager 2026'


def sha256_text(text):
    return hashlib.sha256(text.encode()).hexdigest()


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def describe_build(game):
    """Read the Steam build id from the sibling appmanifest, if present."""
    steamapps = game.parent.parent
    for acf in sorted(steamapps.glob('appmanifest_*.acf')):
        text = acf.read_text('utf-8', errors='replace')
        if GAME_HINT not in text:
            continue
        match = re.search(r'"buildid"\s+"(\d+)"', text)
        return (match.group(1) if match else None), acf.name
    return None, None


def describe_dll(game):
    """Identify the pristine original DLL, armed with what we installed ourselves.

    A game folder can hold three different DLL states: clean (Steam's file),
    our patch applied, or Steam having replaced the file again while an old
    backup and installed.json linger. Trusting "the first backup is the
    original" gives a false 'supported' verdict after a Steam update, so the
    backup is only used when installed.json says our patch is what is on disk.
    """
    current_path = game / 'PCM/Binaries/Win64/GameCyclingDLL_Master.dll'
    if not current_path.is_file():
        raise SystemExit('Not a PCM2026 installation: ' + str(current_path))
    current = sha256_file(current_path)
    original, source, mod_installed, stale_state = current, '游戏内 DLL（未找到备份）', False, False
    for backup in sorted(game.glob('PCM26-ZH-Backup-*')):
        saved = backup / 'GameCyclingDLL_Master.original.dll'
        state_path = backup / 'installed.json'
        if not saved.is_file():
            continue
        saved_hash = sha256_file(saved)
        if saved_hash == current:
            original, source = current, f'{backup.name} 备份与游戏内 DLL 一致'
            break
        if state_path.is_file():
            try:
                state = json.loads(state_path.read_text(encoding='utf-8'))
            except (ValueError, OSError):
                continue
            if current == state.get('dll_after'):
                original = state.get('dll_before', saved_hash)
                source = f'{backup.name}/installed.json（本补丁已安装）'
                mod_installed = True
                break
            if current == state.get('dll_before'):
                original, source = current, '游戏内 DLL（与登记的原版一致）'
                break
            stale_state = True
            source = '游戏内 DLL（Steam 已替换文件，旧备份与登记已过期）'
    return dict(
        current=current,
        original=original,
        original_source=source,
        mod_installed=mod_installed,
        stale_state=stale_state,
        overlay_paks=[p.name for p in (game / 'PCM/Content/Paks').glob('*PCM2026*.pak')],
    )


def compare_resources(game, oodle, keep_dir):
    """Extract the tracked resources and compare hashes with resources.json.

    The extraction directory must stay alive while translations are compared,
    so a temporary directory is only removed at interpreter exit.
    """
    expected = json.loads((ROOT / 'resources.json').read_text(encoding='utf-8'))
    if oodle:
        pak_reader.OODLE = Path(oodle).resolve()
    if keep_dir:
        target = Path(keep_dir)
    else:
        target = Path(tempfile.mkdtemp(prefix='pcm26-adapt-'))
        atexit.register(shutil.rmtree, target, ignore_errors=True)
    pak_reader.OUT = target
    paks = sorted((game / 'PCM/Content/Paks').glob('*.pak'))
    if not paks:
        raise SystemExit('No game paks found under ' + str(game))
    for pak in paks:
        if 'PCM2026ZH' in pak.name or 'PCM2026UnrealZH' in pak.name:
            continue
        print(f'  reading {pak.name}', flush=True)
        pak_reader.inspect(pak)
    rows = []
    for name, digest in expected.items():
        found = target / 'assets' / name
        if not found.is_file():
            rows.append(dict(path=name, status='missing', expected=digest, actual=None))
            continue
        actual = sha256_file(found)
        rows.append(dict(path=name, status='match' if actual == digest else 'changed',
                         expected=digest, actual=actual))
    return rows, target / 'assets'


def read_source_rows(assets):
    """Every non-empty LOC row of the installed database, with its English hash."""
    db = assets / 'PCM' / 'Content' / 'Database' / 'Local.cdb'
    if not db.is_file():
        raise SystemExit('Local.cdb was not extracted; cannot compare translations')
    columns = {c['name']: c['values'] for c in table_columns(read_cdb(db), 'LOC')}
    rows = [dict(idloc=ident, strid=key, sha256=sha256_text(source))
            for ident, key, source in
            zip(columns['IDloc'], columns['CONSTANT'], columns['gene_sz_english']) if source]
    return rows, len(columns['IDloc'])


def load_baseline(explicit):
    """Baseline of the previous source set: build/catalog.json, else --baseline."""
    if explicit and explicit.is_file():
        data = json.loads(explicit.read_text(encoding='utf-8'))
        return {r['idloc']: (r['strid'], r['sha256']) for r in data}, str(explicit)
    catalog = ROOT / 'build' / 'catalog.json'
    if catalog.is_file():
        data = json.loads(catalog.read_text(encoding='utf-8'))
        rows = {r['idloc']: (r['strid'], sha256_text(r['source']))
                for r in data if r.get('table') == 'LOC'}
        if rows:
            return rows, str(catalog.relative_to(ROOT))
    return None, None


def compare_translations(rows, total_rows):
    """Line up translations/zh-CN.json against the installed English source text."""
    entries = json.loads((ROOT / 'translations/zh-CN.json').read_text(encoding='utf-8'))
    by_idloc = {r['idloc']: r for r in entries}
    stats = Counter()
    source_changed, renamed, stale, untranslated = [], [], [], []
    present = set()
    for row in rows:
        ident = row['idloc']
        present.add(ident)
        entry = by_idloc.get(ident)
        if entry is None:
            stats['untranslated'] += 1
            untranslated.append(dict(idloc=ident, strid=row['strid']))
            continue
        if entry['strid'] != row['strid']:
            stats['renamed'] += 1
            renamed.append(dict(idloc=ident, was=entry['strid'], now=row['strid']))
            continue
        if entry['source_sha256'] != row['sha256']:
            stats['source_changed'] += 1
            source_changed.append(dict(idloc=ident, strid=row['strid'], zh=entry['zh']))
            continue
        stats['matched'] += 1
    for entry in entries:
        if entry['idloc'] not in present:
            stale.append(dict(idloc=entry['idloc'], strid=entry['strid']))
    return dict(stats=dict(stats), source_changed=source_changed, renamed=renamed,
                stale=stale, untranslated=untranslated, total_rows=total_rows,
                translation_rows=len(entries))


def diff_baseline(rows, baseline):
    """New / changed / renamed / removed source rows relative to the baseline."""
    current = {r['idloc']: r for r in rows}
    new = [r for ident, r in current.items() if ident not in baseline]
    removed = [dict(idloc=ident, strid=key) for ident, (key, _) in baseline.items()
               if ident not in current]
    changed, renamed = [], []
    for ident, row in current.items():
        if ident not in baseline:
            continue
        key, digest = baseline[ident]
        if row['strid'] != key:
            renamed.append(dict(idloc=ident, was=key, now=row['strid']))
        elif row['sha256'] != digest:
            changed.append(dict(idloc=ident, strid=row['strid']))
    return dict(new=new, changed=changed, renamed=renamed, removed=removed)


def main():
    ap = argparse.ArgumentParser(description='Check game install against this repository.')
    ap.add_argument('--game', type=Path, required=True, help='PCM2026 installation folder')
    ap.add_argument('--oodle', type=Path, help='Oodle DLL; required to read the game paks')
    ap.add_argument('--json', type=Path, help='Write the full report as JSON here')
    ap.add_argument('--baseline', type=Path, help='Source baseline JSON (default: build/catalog.json)')
    ap.add_argument('--extract-dir', type=Path, help='Keep extracted assets here instead of a temp dir')
    ap.add_argument('--show', type=int, default=5, help='How many example rows to print (default 5)')
    args = ap.parse_args()

    game = args.game.resolve()
    if args.extract_dir:
        args.extract_dir.mkdir(parents=True, exist_ok=True)

    print('== 游戏安装 ==', flush=True)
    build, manifest = describe_build(game)
    print(f'  路径        : {game}')
    print(f'  Steam build : {build or "未找到 appmanifest"}{" (" + manifest + ")" if manifest else ""}')

    print('== 字体补丁 DLL ==', flush=True)
    dll = describe_dll(game)
    print(f'  当前 DLL    : {dll["current"]}')
    print(f'  原版 DLL    : {dll["original"]}   <- {dll["original_source"]}')
    print(f'  当前状态    : {"已安装汉化（DLL 被补丁修改）" if dll["mod_installed"] else ("Steam 已替换 DLL，旧登记过期" if dll["stale_state"] else "未安装汉化")}')
    if dll['overlay_paks']:
        print(f'  覆盖 pak    : {", ".join(dll["overlay_paks"])}')
    known_profile = dll['original'] in pcm2026_cjk.BUILDS
    print(f'  已知 profile: {"是" if known_profile else "否 —— 需重新定位补丁点"}')

    resources, assets = [], None
    if args.oodle:
        print('== 资源哈希（14 项，只读游戏）==', flush=True)
        resources, assets = compare_resources(game, args.oodle, args.extract_dir)
        mismatched = [r for r in resources if r['status'] != 'match']
        for r in mismatched:
            print(f'  不匹配: {r["path"]}  ({r["status"]})')
        print(f'  一致 {len(resources) - len(mismatched)} / {len(resources)} 项')
    elif args.extract_dir:
        print('== 资源哈希 ==  跳过（--extract-dir 需要同时提供 --oodle）')
    else:
        print('== 资源哈希 ==  跳过（未提供 --oodle）')

    translations = source_diff = None
    baseline_created = False
    if assets and assets.is_dir():
        rows, total_rows = read_source_rows(assets)

        print('== 译文对齐 ==', flush=True)
        translations = compare_translations(rows, total_rows)
        s = translations['stats']
        print(f'  数据库行数  : {total_rows}   译文条目: {translations["translation_rows"]}')
        print(f'  完全匹配    : {s.get("matched", 0)}')
        print(f'  英文源文变化: {s.get("source_changed", 0)}')
        print(f'  文本键改名  : {s.get("renamed", 0)}')
        print(f'  未翻译保留  : {s.get("untranslated", 0)}（国家地区名等，属预期）')
        print(f'  已失效条目  : {len(translations["stale"])}')
        for tag, items in (('源文变化', translations['source_changed']),
                           ('键改名', translations['renamed']),
                           ('已失效', translations['stale'])):
            for item in items[:args.show]:
                print(f'    [{tag}] {item}')

        print('== 相对上次构建的源文变化 ==', flush=True)
        baseline, baseline_source = load_baseline(args.baseline)
        if baseline is None:
            target = Path(args.baseline) if args.baseline else ROOT / 'build-adapt/source-baseline.json'
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(
                [dict(idloc=r['idloc'], strid=r['strid'], sha256=r['sha256']) for r in rows],
                ensure_ascii=False, indent=1), encoding='utf-8')
            baseline_created = True
            print(f'  无基线，已记录当前源文快照: {target}')
            print('  下次更新游戏后重跑本工具，即可看到新增/变化的条目。')
        else:
            source_diff = diff_baseline(rows, baseline)
            print(f'  基线        : {baseline_source}（{len(baseline)} 行）')
            print(f'  新增条目    : {len(source_diff["new"])}')
            print(f'  源文变化    : {len(source_diff["changed"])}')
            print(f'  文本键改名  : {len(source_diff["renamed"])}')
            print(f'  消失条目    : {len(source_diff["removed"])}')
            for tag, items in (('新增', source_diff['new']), ('变化', source_diff['changed']),
                               ('改名', source_diff['renamed']), ('消失', source_diff['removed'])):
                for item in items[:args.show]:
                    print(f'    [{tag}] {item}')

    resource_ok = all(r['status'] == 'match' for r in resources) if resources else None
    translation_ok = None
    if translations:
        s = translations['stats']
        translation_ok = (s.get('source_changed', 0) == 0 and s.get('renamed', 0) == 0
                          and not translations['stale'])
    baseline_ok = None
    if source_diff:
        baseline_ok = not (source_diff['new'] or source_diff['changed']
                           or source_diff['renamed'] or source_diff['removed'])
    ready = bool(known_profile) and resource_ok is not False and translation_ok is not False \
        and baseline_ok is not False

    report = dict(
        game=str(game), steam_build=build, manifest=manifest, dll=dll,
        known_profile=known_profile, resources=resources, resource_ok=resource_ok,
        translations=translations, translation_ok=translation_ok,
        source_diff=source_diff, baseline_ok=baseline_ok,
        baseline_created=baseline_created, ready=ready,
    )
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(f'\n报告已写入 {args.json}')

    print('\n== 结论 ==')
    if ready:
        print('  可直接构建：DLL profile、资源哈希、译文对齐均与仓库一致。')
        if baseline_created:
            print('  （首次运行已记录源文基线，下次 Steam 更新后重跑可看到新增条目。）')
        return 0
    print('  需要适配。按 docs/ADAPTING.md 的清单逐项处理；不要只更新哈希绕过校验。')
    return 1


if __name__ == '__main__':
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as error:
        print('ERROR: ' + str(error), file=sys.stderr)
        sys.exit(2)
