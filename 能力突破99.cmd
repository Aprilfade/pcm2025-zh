@echo off
chcp 936 >nul
title PCM2025 能力突破 99
cd /d "D:\Desktop\work\pcm2025-汉化"
echo 将把【你的车队】所有车手属性与上限突破到 99（游戏必须关闭）。
pause
"D:\Desktop\work\pcm2026-汉化\.venv\Scripts\python.exe" -c "import sys; sys.path.insert(0, 'tools'); import rewards as rw; import season_challenge as sc; from cdb import read_cdb, write_cdb; import shutil; from pathlib import Path; p=sc.latest_save(); d=bytearray(read_cdb(str(p))); usr={c['name']:c['values'] for c in __import__('extract').table_columns(d,'GAM_user')}; tid=usr['fkIDteam_duplicate'][0]; b=p.with_suffix('.cdb.bak-cap99'); b.exists() or shutil.copy2(p,b); ch=rw.raise_characteristics(d,tid,99); write_cdb(str(p),bytes(d)); print('已突破',len(ch),'名车手到99，备份',b.name)"
pause