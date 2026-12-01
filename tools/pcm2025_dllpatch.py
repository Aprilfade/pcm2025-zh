"""Patch the PCM2025 game DLL so the UI font can render the added CJK glyphs.

The engine text function converts UTF-8 to single-byte code page 1252 and then
maps bytes to sprite indices (CJK -> "?").  We keep that path but:
  1. switch the hardcoded conversion code page 1252 -> 936 (GBK)
  2. replace the byte decoder loop with a routine that reads GBK pairs and maps
     them through an injected table to the glyph slots appended to the atlases
Plus:
  * Menu_CSpriteMap::Load     0x67B0A2  jne -> jb   (allow >224 sprites)
  * Menu_CSpriteMap::GetWOffset 0x67B817          (width of extended sprite)
  * Menu_CSpriteMap::GetAreaPix 0x67BFF7          (no byte truncation)

usage:
  python tools/pcm2025_dllpatch.py --dll "<game>/PCM/Binaries/Win64/GameCyclingDLL_Master.dll"
"""
import argparse
import hashlib
import json
import struct
from pathlib import Path

from keystone import Ks, KS_ARCH_X86, KS_MODE_64

ROOT = Path(__file__).resolve().parents[1]
ORIGINAL_SHA = "4e8027f7db6975dd86128c74c42c22eb18a7f08ccae2776cfeaa26076e44e80a"
PAYLOAD = ROOT / "build" / "payload"
PLAN = ROOT / "build" / "fontbuild" / "plan.json"
DECODER_SITE = 0x6C2B04
ADVANCE_RET = 0x67B81F
TAIL = 0x6C2CC1


def align(n, a):
    return (n + a - 1) // a * a


def asm(src):
    ks = Ks(KS_ARCH_X86, KS_MODE_64)
    encoding, _ = ks.asm(src, as_bytes=True)
    return bytes(encoding)



def fix_external_jumps(blob, blob_rva, external_target, expected=1):
    """keystone resolves numeric jump targets relative to address 0; rewrite the
    displacement so the jump lands on the real (external) target."""
    import capstone
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
    out = bytearray(blob)
    found = 0
    for ins in md.disasm(bytes(blob), 0):
        if ins.mnemonic == "jmp" and ins.op_str.startswith("0x") and ins.size == 5:
            rel_pos = ins.address + 1
            target = blob_rva + ins.address + 5 + struct.unpack_from("<i", out, rel_pos)[0]
            if not (blob_rva <= target < blob_rva + len(blob)):
                struct.pack_into("<i", out, rel_pos, external_target - (blob_rva + ins.address + 5))
                found += 1
    assert found == expected, (found, expected)
    return bytes(out)


def build_decoder(rva):
    src = f"""
        lea rax, [rsp+0xa0]
        cmp rsi, 0xf
        jbe buf_ok
        mov rax, [rsp+0xa0]
    buf_ok:
        mov r8, [r14+0x230]
        mov rcx, [r13+0x238]
        xor r9d, r9d
        xor r10d, r10d
        mov r11d, ebx
    loop:
        cmp r10d, r11d
        jae done
        movzx edx, byte ptr [rax+r10]
        inc r10d
        cmp edx, 0x80
        jb ascii
        movzx ebx, byte ptr [rax+r10]
        inc r10d
        shl edx, 8
        or edx, ebx
        lea rbx, [rip+table]
        mov edx, dword ptr [rbx+rdx*4]
        test edx, edx
        je loop
        jmp store
    ascii:
        mov ebx, edx
        add ebx, 0x54
        add ebx, ebx
        mov edx, dword ptr [r8+rbx*8]
    store:
        mov dword ptr [rcx+r9*4], edx
        inc r9d
        jmp loop
    done:
        mov dword ptr [rsp+0x38], r9d
        mov rax, [r14]
        lea edx, [r9+1]
        mov rcx, r14
        call qword ptr [rax+0x68]
        jmp {TAIL:#x}
    table:
    """
    code = asm(src)
    code = fix_external_jumps(code, rva, TAIL)
    # keystone resolves "table" to the label offset; the label is the last byte
    # position, so the table must start exactly at the end of this blob.
    code += b"\x90" * ((4 - len(code) % 4) % 4)
    return code


def build_advance(rva):
    code = asm(f"""
        cmp edx, 0x100
        jb original
        cmp edx, dword ptr [rcx+0x155c]
        jae zero
        mov rax, qword ptr [rcx+0x1540]
        movsxd rdx, edx
        mov rax, qword ptr [rax+rdx*8]
        movss xmm0, dword ptr [rax+0x20]
        add rsp, 0x38
        ret
    zero:
        xorps xmm0, xmm0
        add rsp, 0x38
        ret
    original:
        jmp {ADVANCE_RET:#x}
    """)
    return fix_external_jumps(code, rva, ADVANCE_RET)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dll", type=Path, required=True)
    ap.add_argument("--plan", type=Path, default=PLAN)
    ap.add_argument("--out", type=Path, default=PAYLOAD / "GameCyclingDLL_Master.dll")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--contract-years", type=int, default=None,
                    help="force pro-cyclist contract length to this many years (1-8); game default is 1")
    args = ap.parse_args()

    data = bytearray(args.dll.read_bytes())
    digest = hashlib.sha256(data).hexdigest()
    if digest != ORIGINAL_SHA:
        raise SystemExit(f"unexpected DLL sha256 {digest}; restore the original DLL first")

    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    glyph = {ch: pos for ch, pos in plan["mapping"].items()}
    if not glyph:
        raise SystemExit("plan.json has no mapping; run pcm2025_font.py plan")

    pe = struct.unpack_from("<I", data, 60)[0]
    opt = pe + 24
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

    decoder = build_decoder(base)
    table = bytearray(0x10000 * 4)
    entries = 0
    for ch, pos in glyph.items():
        try:
            enc = ch.encode("gbk")
        except UnicodeEncodeError:
            continue
        if len(enc) == 2:
            struct.pack_into("<I", table, (((enc[0] << 8) | enc[1])) * 4, pos)
            entries += 1
    decoder += bytes(table)
    advance = build_advance(base + align(len(decoder), 16))

    # fix the placeholder byte of the table label: keystone made the lea point at
    # table label (end of pre-padding blob). Because we appended the table right
    # after the padded blob, the target is correct already when the label sits at
    # the very end of the padded blob.
    b = bytearray(decoder)
    pos = b.find(b"\x48\x8d\x1d")
    assert pos >= 0, "lea table not found"
    disp_pos = pos + 3
    cur = struct.unpack_from("<i", b, disp_pos)[0]
    target_off = pos + 7 + cur
    # align padding sits between the "table" label and the appended table; shift
    # the displacement accordingly so the lea points at the table start.
    delta = (len(decoder) - len(table)) - target_off
    struct.pack_into("<i", b, disp_pos, cur + delta)
    decoder = bytes(b)

    adv_off = align(len(decoder), 16)
    code = bytearray(adv_off + len(advance))
    code[:len(decoder)] = decoder
    code[adv_off:adv_off + len(advance)] = advance
    total = len(code)

    rva_code = base
    rva_advance = base + adv_off

    patches = []

    def patch(rva, old_hex, new_hex):
        old = bytes.fromhex(old_hex)
        new = bytes.fromhex(new_hex)
        assert len(new) <= len(old), (hex(rva), "replacement too long")
        where = off(rva)
        cur = bytes(data[where:where + len(old)])
        assert cur == old, (hex(rva), cur.hex(), old_hex)
        data[where:where + len(old)] = new + b"\x90" * (len(old) - len(new))
        patches.append(dict(rva=hex(rva), before=old_hex, after=new_hex))

    # conversion code page 1252 -> 936 (GBK)
    patch(0x6C28FB, "E4 04 00 00", "A8 03 00 00")
    patch(0x6C2904, "E4 04 00 00", "A8 03 00 00")
    # decoder loop -> our GBK decoder
    jmp_hex = "E9" + struct.pack("<i", rva_code - (DECODER_SITE + 5)).hex()
    patch(DECODER_SITE, "4C 63 DB 85 DB 0F 8E EF 01 00 00", jmp_hex)
    # sprite map count check: allow >224 sprites per font
    patch(0x67B0A2, "75 6F", "72 6F")
    # width lookup for extended sprite indices
    patch(0x67B817, "81 FA 00 01 00 00 7D EC",
          "E9" + struct.pack("<i", rva_advance - (0x67B817 + 5)).hex())
    # GetAreaPix: no byte truncation
    patch(0x67BFF7, "0F B6 D3", "89 DA")
    if args.contract_years:
        years = int(args.contract_years)
        if not 1 <= years <= 8:
            raise SystemExit("--contract-years must be between 1 and 8")
        # Pro-cyclist contracts are hardcoded to 1 year in two places:
        #  - ComputeContractLength: length = 1 (AI/other flows)
        #  - OfficializeProcyclistTransfer: end year = current year + 1 (the
        #    actual player contract written by the transfer flow)
        patch(0x27C5F8, "B8 01 00 00 00", "B8" + struct.pack("<I", years).hex().upper())
        new_lea = bytes([0x41, 0x8D, 0x44, 0x24, years])
        patch(0x280185, "41 8D 44 24 01", new_lea.hex().upper())

    hdr = bytearray(40)
    hdr[:8] = b".cjkext\0"
    struct.pack_into("<IIII", hdr, 8, total, base, align(total, fa), raw)
    struct.pack_into("<I", hdr, 36, 0x60000020)
    assert st + (count + 1) * 40 <= min(s[3] for s in sections if s[3])
    data[st + count * 40:st + (count + 1) * 40] = hdr
    struct.pack_into("<H", data, pe + 6, count + 1)
    struct.pack_into("<I", data, opt + 56, align(base + total, sa))
    struct.pack_into("<I", data, opt + 64, 0)
    data.extend(b"\0" * (raw - len(data)))
    data.extend(code)
    data.extend(b"\0" * (align(len(data), fa) - len(data)))

    if not args.dry_run:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_bytes(bytes(data))
    print(f"原 DLL sha256: {digest}")
    for p in patches:
        print(f"  补丁 {p['rva']}: {p['before']} -> {p['after']}")
    print(f"注入段 rva {base:#x}: 解码器 {len(decoder) - len(table)}B + GBK 表 {len(table)}B ({entries} 项), 宽度补丁 {len(advance)}B")
    print(f"输出: {args.out}")


if __name__ == "__main__":
    main()

