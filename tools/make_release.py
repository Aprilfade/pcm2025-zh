"""Build the release zip from build/payload."""
import hashlib, json, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAYLOAD = ROOT / "build" / "payload"
VERSION = "v0.1.0-preview"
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
             ROOT / "安装汉化.cmd", ROOT / "卸载汉化.cmd", ROOT / "使用说明.txt"]
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        for f in files:
            arc = "payload/" + f.name if f.parent == PAYLOAD else f.name
            z.write(f, arc)
    print(f"release: {OUT}  {OUT.stat().st_size/1024/1024:.1f} MB")
    print("sha256:", sha(OUT))


if __name__ == "__main__":
    main()
