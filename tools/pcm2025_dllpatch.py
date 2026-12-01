"""Patch the PCM2025 game DLL so the UI font can render the added CJK glyphs.

The atlases built by tools/pcm2025_font.py append the translated CJK glyphs at
sprite positions 256.. (after 32 placeholders) and keep Latin text untouched.
Four small patches make the engine use them:

1. Menu_CSpriteMap::Load  0x67b098   jne -> jb
      allows a font sprite map with more than 224 areas.
2. Menu_CSprite2DAbstract::SetMapIndicesFromUTF8  0x6c2b4a
      char >= 0x100 -> injected 65536-entry table (codepoint -> sprite index)
      and store that index; everything else keeps the original path.
3. Menu_CSpriteMap::GetWOffset  0x67b817
      index >= 0x100 -> width from the sprite-area vector (+0x1540/+0x155c,
      float width at area+0x20); index < 0x100 keeps the original code.
4. Menu_CSpriteMap::GetAreaPix  0x67bff7
      stop truncating the index to a byte (movzx edx,bl -> mov edx,ebx).

usage:
  python tools/pcm2025_dllpatch.py --dll "<game>/PCM/Binaries/Win64/GameCyclingDLL_Master.dll"
"""
import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from pcm2025_font import PAK_NAME  # noqa: F401  (keeps build ordering explicit)

ORIGINAL_SHA = "4e8027f7db6975dd86128c74c42c22eb18a7f08ccae2776cfeaa26076e44e80a"
SECTION_NAME = b".cjkext\0"   # exactly 8 bytes (PE section name)
TABLE_ENTRIES = 0x10000
PAYLOAD = ROOT / "build" / "payload"
PLAN = ROOT / "build" / "fontbuild" / "plan.json"


def align(n, a):
    return (n + a - 1) // a * a


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dll", type=Path, required=True, help="original GameCyclingDLL_Master.dll")
    ap.add_argument("--out", type=Path, default=PAYLOAD / "GameCyclingDLL_Master.dll")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--plan", type=Path, default=PLAN)
    ap.add_argument("--trace", action="store_true", help="log char codes reaching the map hook into the injected section")
    args = ap.parse_args()

    data = bytearray(args.dll.read_bytes())
    digest = hashlib.sha256(data).hexdigest()
    if digest != ORIGINAL_SHA:
        raise SystemExit(f"unexpected DLL sha256 {digest}; restore the original DLL first")

    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    mapping = {ord(ch): pos for ch, pos in plan["mapping"].items()}
    if not mapping:
        raise SystemExit("plan.json has no mapping")

    # ---- PE helpers ----------------------------------------------------
    pe = struct.unpack_from("<I", data, 60)[0]
    opt = pe + 24
    assert struct.unpack_from("<H", data, opt)[0] == 0x20B, "not PE32+"
    count = struct.unpack_from("<H", data, pe + 6)[0]
    st = opt + struct.unpack_from("<H", data, pe + 20)[0]
    sa, fa = struct.unpack_from("<II", data, opt + 32)
    sections = [struct.unpack_from("<IIII", data, st + i * 40 + 8) for i in range(count)]

    def off(rva):
        for vs, va, rs, ro in sections:
            if va <= rva < va + max(vs, rs):
                return ro + rva - va
        raise SystemExit(f"rva {rva:#x} outside sections")

    base = align(max(va + max(vs, rs) for vs, va, rs, ro in sections), sa)
    raw = align(len(data), fa)

    code = bytearray()
    labels = {}
    fixups = []          # (position_in_code, target_rva_or_label)

    def emit(hexstr):
        code.extend(bytes.fromhex(hexstr.replace(" ", "")))

    def label(name):
        labels[name] = base + len(code)

    def jmp(op, target):
        emit(op)
        fixups.append((len(code), target))
        code.extend(b"\0\0\0\0")

    # ---- 1) UTF8 -> sprite index map -----------------------------------
    label("map")
    if args.trace:
        emit("8B05")                        # mov eax,[rip+idx]
        fixups.append((len(code), "trace_idx"))
        code.extend(b"\0\0\0\0")
        emit("89C1 81E1FF030000")           # mov ecx,eax; and ecx,0x3FF
        emit("488D05")                      # lea rax,[rip+buf]
        fixups.append((len(code), "trace_buf"))
        code.extend(b"\0\0\0\0")
        emit("891488")                      # mov [rax+rcx*4],edx
        emit("8B05")                        # mov eax,[rip+idx]
        fixups.append((len(code), "trace_idx"))
        code.extend(b"\0\0\0\0")
        emit("FFC0")                        # inc eax
        emit("8905")                        # mov [rip+idx],eax
        fixups.append((len(code), "trace_idx"))
        code.extend(b"\0\0\0\0")
    emit("81FAFFFF0000")                    # cmp edx,0xFFFF
    jmp("0F87", "fallback")                 # ja fallback
    emit("488D05")                          # lea rax,[rip+table]
    fixups.append((len(code), "table"))
    code.extend(b"\0\0\0\0")
    emit("8B0490 85C0")                     # mov eax,[rax+rdx*4]; test eax,eax
    jmp("0F84", "fallback")                 # je fallback
    emit("498B8D38020000")                  # mov rcx,[r13+0x238]
    emit("42890411")                        # mov [rcx+r10],eax
    jmp("E9", 0x6C2CA8)                     # continue loop
    label("fallback")
    emit("81FA13200000")                    # cmp edx,0x2013
    jmp("0F87", "fb_chain")                 # ja  -> 0x6c2bf2 chain
    jmp("0F84", "fb_eq")                    # je  -> 0x6c2beb
    jmp("E9", 0x6C2B56)                     # char < 0x2013 original chain
    label("fb_chain")
    jmp("E9", 0x6C2BF2)
    label("fb_eq")
    jmp("E9", 0x6C2BEB)

    # ---- 2) width for extended sprite indices --------------------------
    label("advance")
    emit("81FA00010000")                    # cmp edx,0x100
    jmp("0F82", "adv_lo")                   # jb  -> original
    emit("3B915C150000")                    # cmp edx,[rcx+0x155c]
    jmp("0F83", "adv_zero")                 # jae -> 0
    emit("488B8140150000")                  # mov rax,[rcx+0x1540]
    emit("4863D2")                          # movsxd rdx,edx
    emit("488B04D0")                        # mov rax,[rax+rdx*8]
    emit("F30F104020")                      # movss xmm0,[rax+0x20]
    emit("4883C438 C3")                     # add rsp,0x38; ret
    label("adv_zero")
    emit("0F57C0 4883C438 C3")              # xorps xmm0,xmm0; add rsp,0x38; ret
    label("adv_lo")
    jmp("E9", 0x67B81F)

    endcode = len(code)
    code.extend(b"\0" * (align(len(code), 16) - len(code)))
    label("table")
    table = bytearray(TABLE_ENTRIES * 4)
    for codepoint, index in mapping.items():
        struct.pack_into("<I", table, codepoint * 4, index)
    code.extend(table)
    trace_area = None
    if args.trace:
        code.extend(b"\0" * (align(len(code), 16) - len(code)))
        label("trace_idx")
        code.extend(struct.pack("<I", 0))
        code.extend(b"\0" * 12)
        label("trace_buf")
        code.extend(b"\0" * (1024 * 4))
        trace_area = (labels["trace_idx"], labels["trace_buf"])

    for pos, target in fixups:
        dest = labels[target] if isinstance(target, str) else target
        struct.pack_into("<i", code, pos, dest - (base + pos + 4))

    # ---- patch sites ---------------------------------------------------
    patches = []

    def patch(rva, old_hex, new_hex):
        old = bytes.fromhex(old_hex)
        new = bytes.fromhex(new_hex)
        assert len(new) <= len(old), (rva, "replacement too long")
        where = off(rva)
        current = bytes(data[where:where + len(old)])
        assert current == old, (hex(rva), current.hex(), old_hex)
        data[where:where + len(old)] = new + b"\x90" * (len(old) - len(new))
        patches.append(dict(rva=hex(rva), before=old_hex, after=new_hex))

    patch(0x67B0A2, "75 6F", "72 6F")                       # jne -> jb (allow >224 areas)
    patch(0x6C2B4A, "81 FA 13 20 00 00",
          ("E9" + struct.pack("<i", labels["map"] - 0x6C2B4A - 5).hex()).replace(" ", ""))
    patch(0x67B817, "81 FA 00 01 00 00 7D EC",
          ("E9" + struct.pack("<i", labels["advance"] - 0x67B817 - 5).hex()).replace(" ", ""))
    patch(0x67BFF7, "0F B6 D3", "89 DA")
    # Force the UTF-32 branch instead of the hardcoded CP1252 conversion
    # (if CP1252 is valid the shipped code converts UTF-8 -> CP1252 where CJK
    # becomes "?"; the UTF-32 path below is otherwise unreachable on Windows).
    patch(0x6C2924, "E9 F5 00 00 00", "E9 00 00 00 00")

    # ---- append the section -------------------------------------------
    hdr = bytearray(40)
    hdr[:8] = SECTION_NAME
    struct.pack_into("<IIII", hdr, 8, len(code), base, align(len(code), fa), raw)
    struct.pack_into("<I", hdr, 36, 0xE0000020 if args.trace else 0x60000020)
    assert st + (count + 1) * 40 <= min(s[3] for s in sections if s[3])
    data[st + count * 40:st + (count + 1) * 40] = hdr
    struct.pack_into("<H", data, pe + 6, count + 1)
    struct.pack_into("<I", data, opt + 56, align(base + len(code), sa))
    struct.pack_into("<I", data, opt + 64, 0)
    data.extend(b"\0" * (raw - len(data)))
    data.extend(code)
    data.extend(b"\0" * (align(len(data), fa) - len(data)))

    # sanity: injected code decodes cleanly
    import capstone
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
    decoded = list(md.disasm(bytes(code[:endcode]), base))
    assert sum(i.size for i in decoded) == endcode, "injected code misaligned"

    out = args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    if not args.dry_run:
        out.write_bytes(bytes(data))
    print(f"原 DLL sha256: {digest}")
    print(f"补丁点: {len(patches)}")
    for p in patches:
        print(f"  {p['rva']}: {p['before']} -> {p['after']}")
    print(f"注入段: rva {base:#x}, 代码 {endcode} 字节 + 表 {len(table)} 字节")
    if trace_area:
        print(f"TRACE idx rva={trace_area[0]:#x} buf rva={trace_area[1]:#x}")
    print(f"输出: {out}  ({len(data)} 字节)")


if __name__ == "__main__":
    main()

