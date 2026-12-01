"""Build the PCM2025 Chinese font atlases.

PCM2025's UI text is drawn from four texture atlases
(PCM/Content/Gui/all_{sma,nor,big,4k}.xml + .uasset/.uexp).  Every atlas holds
224 SubTextures per font variant, named {scale}_font_{variant}-{codepoint:04d}
(codepoints 32..255).  The game maps a Latin-1 character to the sprite at
position (codepoint - 32); the DLL patch we ship maps CJK codepoints to the
positions we append here.

Layout: every variant gets the same character list appended after its 224
original sprites, so CJK char i lives at position 224 + i in every variant.
The atlas texture grows downwards (same width, next power-of-two height).

usage:
  python tools/pcm2025_font.py plan     # write build/fontbuild/plan.json
  python tools/pcm2025_font.py finish   # rebuild atlases + pak (after rasterizing)
"""
import argparse
import json
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from pcm2026_probe import build_pak, read_overlay

BASE = ROOT / "build" / "assets" / "PCM" / "Content"
GUI = BASE / "Gui"
OUT = ROOT / "build" / "fontbuild"
PAYLOAD = ROOT / "build" / "payload"
SCALES = ("sma", "nor", "big", "4k")
ORIGINAL = 224          # sprites per font variant in the shipped atlases
CHARS_JSON = ROOT / "build" / "chars.json"
FONT_SCALE = 0.68
PAK_NAME = "pakchunk99-PCM2025ZH_P.pak"


def align(n, a):
    return (n + a - 1) // a * a


def next_pow2(n):
    p = 1
    while p < n:
        p *= 2
    return p


def parse_xml(name):
    """Return (width, height, entries) for one atlas."""
    root = ET.parse(GUI / f"{name}.xml").getroot()
    w, h = int(root.get("imageWidth")), int(root.get("imageHeight"))
    entries = []
    for node in root:
        entries.append(dict(name=node.get("name"),
                            x=int(node.get("x")), y=int(node.get("y")),
                            width=int(node.get("width")), height=int(node.get("height"))))
    return w, h, entries


def variant_of(sub_name):
    # {scale}_font_{variant}-{codepoint:04d}
    return sub_name.rsplit("-", 1)[0]


def cmd_plan():
    chars = json.loads(CHARS_JSON.read_text(encoding="utf-8"))
    chars = [c for c in chars if ord(c) > 0x7F]
    print(f"需要追加的字符: {len(chars)}")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "glyphs").mkdir(exist_ok=True)
    jobs = {}
    atlases = {}
    mapping = {ch: ORIGINAL + 32 + i for i, ch in enumerate(chars)}
    for scale in SCALES:
        name = f"all_{scale}"
        w, h, entries = parse_xml(name)
        variants = {}
        for e in entries:
            if "_font_" not in e["name"]:
                continue
            variants.setdefault(variant_of(e["name"]), []).append(e)
        fonts = {}
        for variant, items in variants.items():
            assert len(items) == ORIGINAL, (variant, len(items))
            fonts[variant] = max(e["height"] for e in items)
        # shelf layout below the original content, deduplicated by (char, size)
        packed = {}
        cursor_x = 0
        cursor_y = h
        row_height = 0
        for variant in sorted(fonts, key=lambda v: -fonts[v]):
            size = fonts[variant]
            for ch in chars:
                key = f"{ord(ch):04x}-{size}"
                if key in packed:
                    continue
                if cursor_x + size > w:
                    cursor_x = 0
                    cursor_y += row_height
                    row_height = 0
                row_height = max(row_height, size)
                packed[key] = dict(x=cursor_x, y=cursor_y, size=size)
                jobs[key] = dict(char=ch, size=size, key=key)
                cursor_x += size
        needed = cursor_y + row_height
        new_h = next_pow2(needed)
        atlases[name] = dict(old_width=w, old_height=h, width=w, height=new_h,
                             packed=packed, fonts=fonts)
        print(f"{name}: {w}x{h} -> {w}x{new_h}  字体 {len(fonts)} 种, 字形 {len(packed)}")
    plan = dict(chars=chars, mapping=mapping, atlases=atlases,
                jobs=sorted(jobs.values(), key=lambda j: (j["size"], j["key"])))
    (OUT / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    print(f"plan.json: {len(plan['jobs'])} 个字形任务 -> {OUT}")


def texture(name, p, pixels):
    """Grow an Unreal texture asset (same layout as the PCM2026 pipeline)."""
    asset = bytearray((GUI / f"{name}.uasset").read_bytes())
    exp = (GUI / f"{name}.uexp").read_bytes()
    ow, oh = p["old_width"], p["old_height"]
    w, h = p["width"], p["height"]
    oldsize, newsize = ow * oh * 4, w * h * 4
    delta = newsize - oldsize
    assert len(exp) == oldsize + 500 and exp[448:460] == b"PF_B8G8R8A8\0"
    head = bytearray(exp[:472])
    tail = bytearray(exp[-28:])
    dims = struct.pack("<II", ow, oh)

    def unique(buf, needle):
        idx = buf.find(needle)
        assert idx >= 0, ("property not found", needle)
        return idx

    imported = unique(head[:400], dims)
    head[imported:imported + 8] = struct.pack("<II", w, h)
    assert head[432:440] == dims and tail[:8] == dims
    struct.pack_into("<II", head, 432, w, h)
    struct.pack_into("<II", tail, 0, w, h)
    assert struct.unpack_from("<Q", head, 408)[0] == oldsize + 80
    struct.pack_into("<Q", head, 408, newsize + 80)
    serial = unique(asset, struct.pack("<QQ", len(exp) - 4, len(asset)))
    struct.pack_into("<Q", asset, serial, len(exp) - 4 + delta)
    bulkstart = unique(asset, struct.pack("<Q", len(asset) + len(exp) - 4))
    struct.pack_into("<Q", asset, bulkstart, len(asset) + len(exp) - 4 + delta)
    resource = struct.pack("<QqQQII", 472, -1, oldsize, oldsize, 1, 0x48)
    rp = unique(asset, resource)
    assert rp + len(resource) == len(asset)
    struct.pack_into("<QQ", asset, rp + 16, newsize, newsize)
    return bytes(asset), bytes(head) + pixels + bytes(tail)


def cmd_finish():
    plan = json.loads((OUT / "plan.json").read_text(encoding="utf-8"))
    chars = plan["chars"]
    files = {}
    for name, a in plan["atlases"].items():
        w, h = a["width"], a["height"]
        ow, oh = a["old_width"], a["old_height"]
        pixels = bytearray(w * h * 4)
        orig = (GUI / f"{name}.uexp").read_bytes()[472:-28]
        for y in range(oh):
            pixels[y * w * 4:y * w * 4 + ow * 4] = orig[y * ow * 4:(y + 1) * ow * 4]
        bounds = {}
        for key, pos in a["packed"].items():
            size = pos["size"]
            g = (OUT / "glyphs" / f"{key}.bgra").read_bytes()
            assert len(g) == size * size * 4, key
            xs = [x for x in range(size) if any(g[(y * size + x) * 4 + 3] for y in range(size))]
            assert xs, ("empty glyph", key)
            bounds[key] = (xs[0], min(size, xs[-1] + 2) - xs[0])
            for y in range(size):
                at = ((pos["y"] + y) * w + pos["x"]) * 4
                pixels[at:at + size * 4] = g[y * size * 4:(y + 1) * size * 4]
        for y in range(oh):
            assert pixels[y * w * 4:y * w * 4 + ow * 4] == orig[y * ow * 4:(y + 1) * ow * 4]

        tree = ET.parse(GUI / f"{name}.xml").getroot()
        tree.set("imageWidth", str(w))
        tree.set("imageHeight", str(h))
        for font, size in a["fonts"].items():
            assert sum(n.get("name").startswith(font + "-") for n in tree) == ORIGINAL
            # dummies keep the loader's parsed index going after the originals
            for i in range(ORIGINAL, 256):
                ET.SubElement(tree, "SubTexture",
                              dict(name=f"{font}-{i + 32:04d}", x="0", y=str(oh),
                                   width="1", height="1"))
            for i, ch in enumerate(chars):
                key = f"{ord(ch):04x}-{size}"
                pos = a["packed"][key]
                left, width = bounds[key]
                ET.SubElement(tree, "SubTexture",
                              dict(name=f"{font}-0{288 + i:03d}",
                                   x=str(pos["x"] + left), y=str(pos["y"]),
                                   width=str(width), height=str(size)))
        def sort_key(node):
            nm = node.get("name") or ""
            if "-" in nm:
                base, tail = nm.rsplit("-", 1)
                try:
                    return (base, int(tail))
                except ValueError:
                    return (nm, -1)
            return (nm, -1)

        tree[:] = sorted(tree, key=sort_key)
        asset, exp = texture(name, a, bytes(pixels))
        for ext, blob in (("xml", ET.tostring(tree, encoding="utf-8")), ("uasset", asset), ("uexp", exp)):
            files[f"PCM/Content/Gui/{name}.{ext}"] = blob
        print(f"Built {name} {w}x{h}", flush=True)

    PAYLOAD.mkdir(parents=True, exist_ok=True)
    local = ROOT / "build" / "locale" / "Local.cdb"
    if not local.is_file():
        raise SystemExit("先运行 tools/build_locale.py 生成 build/locale/Local.cdb")
    files["PCM/Content/Database/Local.cdb"] = local.read_bytes()
    pak = PAYLOAD / PAK_NAME
    digest = build_pak(pak, files)
    assert read_overlay(pak) == files
    print(f"pak: {pak}  sha256={digest}  {pak.stat().st_size/1024/1024:.1f} MB")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=("plan", "finish"))
    args = ap.parse_args()
    if args.command == "plan":
        cmd_plan()
    else:
        cmd_finish()

