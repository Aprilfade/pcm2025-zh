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


def fix_external_targets(blob, blob_rva):
    """keystone treats numeric targets as if the blob were loaded at 0; rewrite
    every direct 5-byte jmp/call displacement for the real blob address."""
    import capstone
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
    out = bytearray(blob)
    for ins in md.disasm(bytes(blob), 0):
        if ins.mnemonic in ("jmp", "call") and ins.size == 5 and ins.op_str.startswith("0x"):
            target = int(ins.op_str, 16)
            rel_pos = ins.address + 1
            struct.pack_into("<i", out, rel_pos, target - (blob_rva + ins.address + 5))
    return bytes(out)


def find_call_sites(data, sections, target):
    """all E8-relative call sites that call `target` in the image."""
    sites = []
    for vs, va, rs, ro in sections:
        blob = data[ro:ro + rs]
        for i in range(len(blob) - 5):
            if blob[i] != 0xE8:
                continue
            rel = struct.unpack_from("<i", blob, i + 1)[0]
            if va + i + 5 + rel == target:
                sites.append(va + i)
    return sites


def build_race_bonus(rva, bonus, mailbox_rva=None):
    """Stub for the two prize-credit call sites in SendPrizes.

    A: FinancialOperationWithDate(rcx=finance, edx=0x102d, r8=team, r9d=amount)
    B: DBS_CAccessor::fAdd(accessor, edx=1, r8d=1, xmm3=float(amount))
    Both receive the amount in esi; we add a fixed bonus before the call.
    """
    box = ""
    if mailbox_rva is not None:
        box = f"""
        mov r10d, dword ptr [rip + mailbox + 4]
        test r10d, r10d
        je nobox
        mov r10d, dword ptr [rip + mailbox]
        add esi, r10d
        mov dword ptr [rip + mailbox + 4], 0
    nobox:
        """
    tail = "\nmailbox:\n" if mailbox_rva is not None else ""
    a = asm(box + f"""
        add esi, {bonus}
        mov r9d, esi
        call 0x2c4920
        jmp 0x2c740c
    """ + tail)
    a = fix_external_targets(a, rva)
    b_rva = rva + align(len(a), 16)
    box_b = ""
    if mailbox_rva is not None:
        box_b = f"""
        mov r11d, dword ptr [rip + mailbox + 4]
        test r11d, r11d
        je noboxb
        mov r11d, dword ptr [rip + mailbox]
        add esi, r11d
        mov dword ptr [rip + mailbox + 4], 0
    noboxb:
        """
    tail_b = "\nmailbox:\n" if mailbox_rva is not None else ""
    b = asm(box_b + f"""
        add esi, {bonus}
        movd xmm3, esi
        cvtdq2ps xmm3, xmm3
        call 0x6f4d00
        jmp 0x2c742f
    """ + tail_b)
    b = fix_external_targets(b, b_rva)
    return a, b, b_rva


REALTIME_HOOK_SITE = 0x2C1DC0   # GM2_CGameProcess_Finance::FinanceDayTurn
REALTIME_HOOK_ORIG = "48 89 5C 24 08"
REALTIME_RESUME = 0x2C1DC5


def fix_rip_refs(blob, blob_rva, targets):
    """Patch RIP-relative memory operands to the given absolute RVAs in order."""
    import capstone
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
    out = bytearray(blob)
    refs = [ins for ins in md.disasm(bytes(blob), 0) if "rip" in ins.op_str]
    assert len(refs) == len(targets), (len(refs), len(targets))
    for ins, target in zip(refs, targets):
        # C7 05 disp32 imm32 这种形式：disp 在 +2，而不是指令末尾
        if len(out) > ins.address + 1 and (out[ins.address + 1] & 0xC7) == 0x05:
            disp_pos = 2
        else:
            disp_pos = ins.size - 4
        new_disp = target - (blob_rva + ins.address + ins.size)
        struct.pack_into("<i", out, ins.address + disp_pos, new_disp)
    return bytes(out)


def build_realtime_stub(rva, mailbox_rva, finish_rva):
    """Daily hook: if the watcher wrote a reward into the mailbox, pay it."""
    src = f"""
        push rbx
        push rbp
        push rsi
        push rdi
        push r12
        push r13
        push r14
        push r15
        sub rsp, 0x28
        mov eax, dword ptr [rip + mailbox + 4]
        test eax, eax
        je done
        mov r14d, dword ptr [rip + mailbox]
        mov r15d, dword ptr [rip + mailbox + 8]
        mov rbx, rcx
        mov rcx, qword ptr [rbx + 0x38]
        mov edx, 0x7a01
        call 0x6ec070
        mov rcx, rax
        mov edx, 1
        mov r8d, r15d
        call 0x6f47d0
        mov rcx, rbx
        mov edx, 0x102d
        mov r8, rax
        mov r9d, r14d
        mov qword ptr [rsp + 0x20], 0
        call 0x2c4920
        mov dword ptr [rip + mailbox + 4], 0
    done:
        add rsp, 0x28
        pop r15
        pop r14
        pop r13
        pop r12
        pop rdi
        pop rsi
        pop rbp
        pop rbx
        mov qword ptr [rsp + 8], rbx
        jmp {finish_rva:#x}
    mailbox:
    """
    code = asm(src)
    code = fix_external_targets(code, rva)
    # 依次：读 flag(mb+4)、读 amount(mb)、读 team(mb+8)、清 flag(mb+4)
    return fix_rip_refs(code, rva, [mailbox_rva + 4, mailbox_rva, mailbox_rva + 8, mailbox_rva + 4])


def build_realtime_probe(rva, mailbox_rva, finish_rva):
    """Probe: echo the amount and confirm the hook runs (no game API calls)."""
    src = f"""
        push rbx
        sub rsp, 0x28
        mov eax, dword ptr [rip + mailbox + 4]
        test eax, eax
        je done
        mov eax, dword ptr [rip + mailbox]
        mov dword ptr [rip + mailbox + 12], eax
        mov dword ptr [rip + mailbox + 4], 0
    done:
        add rsp, 0x28
        pop rbx
        mov [rsp + 8], rbx
        jmp {finish_rva:#x}
    mailbox:
    """
    code = asm(src)
    code = fix_external_targets(code, rva)
    return fix_rip_refs(code, rva, [mailbox_rva + 4, mailbox_rva, mailbox_rva + 12, mailbox_rva + 4])


def build_realtime_settle(rva, mailbox_rva, finish_rva):
    """Daily hook: pay [mailbox] EUR to the team whose name pointer is [mailbox+8].

    Uses exactly the same call the game uses for race prizes:
    FinancialOperationWithDate(finance, 0x102d, team_name, amount, 0).
    """
    src = f"""
        push rbx
        push rbp
        push r14
        push r15
        sub rsp, 0x28
        mov ebx, dword ptr [rip + mailbox + 4]
        test ebx, ebx
        je done
        mov r14d, dword ptr [rip + mailbox]
        mov r15, qword ptr [rip + mailbox + 8]
        mov rbx, rcx
        mov rcx, rbx
        mov edx, 0x102d
        mov r8, r15
        mov r9d, r14d
        mov qword ptr [rsp + 0x20], 0
        call 0x2c4920
        mov dword ptr [rip + mailbox + 4], 0
    done:
        add rsp, 0x28
        pop r15
        pop r14
        pop rbp
        pop rbx
        mov [rsp + 8], rbx
        jmp {finish_rva:#x}
    mailbox:
    """
    code = bytearray(asm(src))
    code = bytearray(fix_external_targets(bytes(code), rva))
    code = bytearray(fix_rip_refs(bytes(code), rva,
                                  [mailbox_rva + 4, mailbox_rva, mailbox_rva + 8, mailbox_rva + 4]))
    # 清 flag 指令: C7 05 disp32 imm32 -> 把 imm32 强制为 0
    idx = bytes(code).rfind(bytes.fromhex("C705"))
    if idx >= 0 and idx + 10 <= len(code):
        struct.pack_into("<I", code, idx + 6, 0)
    return bytes(code)


TICK_SITE = 0x95CD0
TICK_ORIG = "48 89 4C 24 08"
TICK_RESUME = 0x95CD5


def build_finance_capture(rva, mailbox_rva, finish_rva):
    """Store the finance object pointer seen in the daily turn (no calls)."""
    src = f"""
        mov qword ptr [rip + mailbox + 24], rcx
        mov qword ptr [rsp + 8], rcx
        jmp {finish_rva:#x}
    mailbox:
    """
    code = asm(src)
    code = fix_external_targets(code, rva)
    return fix_rip_refs(code, rva, [mailbox_rva + 24])


def build_tick_pay(rva, mailbox_rva, finish_rva):
    """Every frame: pay a pending mailbox reward through the game's finance code."""
    src = f"""
        push rbx
        push rbp
        push r12
        push r13
        push r14
        push r15
        sub rsp, 0x28
        mov rbx, rcx
        mov eax, dword ptr [rip + mailbox + 4]
        test eax, eax
        je done
        mov r12, qword ptr [rip + mailbox + 24]
        test r12, r12
        je done
        mov r15, qword ptr [rip + mailbox + 8]
        test r15, r15
        je done
        mov r14d, dword ptr [rip + mailbox]
        mov rcx, r12
        mov edx, 0x102d
        mov r8, r15
        mov r9d, r14d
        mov qword ptr [rsp + 0x20], 0
        call 0x2c4920
        mov dword ptr [rip + mailbox + 4], 0
    done:
        add rsp, 0x28
        pop r15
        pop r14
        pop r13
        pop r12
        pop rbp
        pop rbx
        mov qword ptr [rsp + 8], rbx
        jmp {finish_rva:#x}
    mailbox:
    """
    code = bytearray(asm(src))
    code = bytearray(fix_external_targets(bytes(code), rva))
    code = bytearray(fix_rip_refs(bytes(code), rva,
                                  [mailbox_rva + 4, mailbox_rva + 24, mailbox_rva + 8,
                                   mailbox_rva, mailbox_rva + 4]))
    idx = bytes(code).rfind(bytes.fromhex("C705"))
    if idx >= 0 and idx + 10 <= len(code):
        struct.pack_into("<I", code, idx + 6, 0)
    return bytes(code)


FINOP_SITE = 0x2C4920
FINOP_ORIG = "4C 89 44 24 18"
FINOP_RESUME = 0x2C4925
PRIZE_OP = 0x102D


def build_mailbox_prize(rva, mailbox_rva, finish_rva, prize_mult=1):
    """Entry of FinancialOperationWithDate: for prize income, add the mailbox amount."""
    src = f"""
        mov r10d, edx
        cmp r10d, {PRIZE_OP:#x}
        jne skip
        mov r10d, dword ptr [rip + mailbox + 4]
        test r10d, r10d
        je skip
        imul r9d, r9d, {prize_mult}
        mov r10d, dword ptr [rip + mailbox]
        add r9d, r10d
        mov dword ptr [rip + mailbox + 4], 0
    skip:
        mov qword ptr [rsp + 0x18], r8
        jmp {finish_rva:#x}
    mailbox:
    """
    code = bytearray(asm(src))
    code = bytearray(fix_external_targets(bytes(code), rva))
    code = bytearray(fix_rip_refs(bytes(code), rva,
                                  [mailbox_rva + 4, mailbox_rva, mailbox_rva + 4]))
    idx = bytes(code).rfind(bytes.fromhex("C705"))
    if idx >= 0 and idx + 10 <= len(code):
        struct.pack_into("<I", code, idx + 6, 0)
    return bytes(code)


def build_prize_mult(rva, get_primes, resume, factor):
    code = asm(f"""
        call {get_primes:#x}
        imul eax, eax, {factor}
        jmp {resume:#x}
    """)
    return fix_external_targets(code, rva)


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
    ap.add_argument("--prize-mult", type=int, default=None,
                    help="(experimental, unused) multiply GetPrimes return value")
    ap.add_argument("--realtime-probe", action="store_true",
                    help="debug: hook daily turn but only echo the mailbox amount (no game API calls)")
    ap.add_argument("--mailbox-bonus", action="store_true",
                    help="add the pending amount from the mailbox into every race prize payout (trainer-style, no game calls)")
    ap.add_argument("--carac-cap", type=int, default=0,
                    help="raise the hard-coded rider carac cap (85) to this value, e.g. 99")
    ap.add_argument("--prize-scale", type=int, default=1,
                    help="multiply every prize-income amount (1 = off)")
    ap.add_argument("--mailbox-prize", action="store_true",
                    help="hook FinancialOperationWithDate: add mailbox amount to every prize-income operation (op 0x102d)")
    ap.add_argument("--realtime-tick", action="store_true",
                    help="v3: capture the finance object in the daily turn, pay from GameDLL::Tick (outside finance code)")
    ap.add_argument("--realtime-settle", action="store_true",
                    help="inject a daily hook that pays a reward written into a mailbox by the watcher")
    ap.add_argument("--race-bonus", type=int, default=None,
                    help="add this many EUR to every prize payout (real-time bonus on race results)")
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
    prize_stubs = []
    if args.prize_mult:
        factor = int(args.prize_mult)
        if factor < 2 or factor > 100:
            raise SystemExit("--prize-mult must be between 2 and 100")
        from capstone import Cs, CS_ARCH_X86, CS_MODE_64
        md = Cs(CS_ARCH_X86, CS_MODE_64)
        get_primes = 0x2C7900
        sites = []
        # GetPrimes call sites: E8 rel32 -> 0x2C7900 (checked below while building)
        for vs, va, rs, ro in sections:
            blob = data[ro:ro + rs]
            for i in range(len(blob) - 5):
                if blob[i] != 0xE8:
                    continue
                rel = struct.unpack_from("<i", blob, i + 1)[0]
                if va + i + 5 + rel == get_primes:
                    sites.append(va + i)
        pos = adv_off + len(advance)
        for site in sites:
            stub_rva = base + align(pos, 16)
            stub = build_prize_mult(stub_rva, get_primes, site + 5, factor)
            prize_stubs.append((site, stub_rva, stub))
            pos = align(pos, 16) + len(stub)
    race_stubs = None
    mailbox_rva = None
    finop_stub = None
    pos = adv_off + len(advance)
    for _site, _srva, _stub in prize_stubs:
        pos = align(pos, 16) + len(_stub)
    if args.mailbox_bonus or args.mailbox_prize:
        mailbox_rva = base + align(pos, 16)
        pos = align(pos, 16) + 32
    if args.race_bonus is not None:
        bonus = int(args.race_bonus)
        if bonus != 0 and (bonus < 1000 or bonus > 100_000_000):
            raise SystemExit("--race-bonus must be 0 or between 1,000 and 100,000,000")
        race_base = base + align(pos, 16)
        a, b, b_rva = build_race_bonus(race_base, bonus, mailbox_rva)
        if mailbox_rva is not None:
            a = bytearray(fix_rip_refs(a, race_base, [mailbox_rva + 4, mailbox_rva, mailbox_rva + 4]))
            idx = bytes(a).rfind(bytes.fromhex("C705"))
            if idx >= 0 and idx + 10 <= len(a):
                struct.pack_into("<I", a, idx + 6, 0)
            a = bytes(a)
            b = bytearray(fix_rip_refs(b, b_rva, [mailbox_rva + 4, mailbox_rva, mailbox_rva + 4]))
            idx = bytes(b).rfind(bytes.fromhex("C705"))
            if idx >= 0 and idx + 10 <= len(b):
                struct.pack_into("<I", b, idx + 6, 0)
            b = bytes(b)
        race_stubs = ((a, b, b_rva), race_base)
    if args.mailbox_prize:
        if race_stubs:
            (ra, rb, rb_rva), rb_base = race_stubs
            pos = max(pos, (rb_rva - base) + len(rb))
        finop_rva = base + align(pos, 16)
        finop_stub = (finop_rva, build_mailbox_prize(finop_rva, mailbox_rva, FINOP_RESUME,
                                                     int(args.prize_scale)))
    stub_off = align(len(advance), 16)
    code = bytearray(adv_off + stub_off)
    code[:len(decoder)] = decoder
    code[adv_off:adv_off + len(advance)] = advance
    cur = len(code)
    for site, stub_rva, stub in prize_stubs:
        at = (stub_rva - base) - len(code)
        code.extend(b"\0" * at)
        code.extend(stub)
    code[:len(decoder)] = decoder
    code[adv_off:adv_off + len(advance)] = advance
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

    if race_stubs:
        (a, b, b_rva), race_base = race_stubs
        want = race_base - base
        code.extend(b"\0" * (want - len(code)))
        code.extend(a)
        code.extend(b"\0" * ((b_rva - base) - len(code)))
        code.extend(b)
    if finop_stub:
        rva_, stub_ = finop_stub
        want = rva_ - base
        code.extend(b"\0" * (want - len(code)))
        code.extend(stub_)

    realtime = None
    if args.realtime_tick:
        mailbox_off = align(len(code), 16)
        code.extend(b"\0" * (mailbox_off - len(code)))
        mailbox_rva = base + mailbox_off
        code.extend(b"\0" * 32)
        cap_off = align(len(code), 16)
        cap_rva = base + cap_off
        code.extend(b"\0" * (cap_off - len(code)))
        cap = build_finance_capture(cap_rva, mailbox_rva, REALTIME_RESUME)
        code.extend(cap)
        pay_off = align(len(code), 16)
        pay_rva = base + pay_off
        code.extend(b"\0" * (pay_off - len(code)))
        pay = build_tick_pay(pay_rva, mailbox_rva, TICK_RESUME)
        code.extend(pay)
        realtime = dict(tick=True, mailbox_rva=mailbox_rva, cap_rva=cap_rva,
                        pay_rva=pay_rva)
    elif args.realtime_settle or args.realtime_probe:
        # mailbox 16B: amount, flag, team_id, reserved
        mailbox_off = align(len(code), 16)
        code.extend(b"\0" * (mailbox_off - len(code)))
        mailbox_rva = base + mailbox_off
        code.extend(b"\0" * 32)
        stub_off = align(len(code), 16)
        stub_rva = base + stub_off
        code.extend(b"\0" * (stub_off - len(code)))
        if args.realtime_probe:
            stub = build_realtime_probe(stub_rva, mailbox_rva, REALTIME_RESUME)
        else:
            stub = build_realtime_settle(stub_rva, mailbox_rva, REALTIME_RESUME)
        code.extend(stub)
        realtime = dict(mailbox_rva=mailbox_rva, stub_rva=stub_rva, stub_len=len(stub))

    if args.carac_cap:
        cap = int(args.carac_cap)
        if not (85 <= cap <= 99):
            raise SystemExit("--carac-cap must be between 85 and 99")
        cap_hex = f"{cap:02x}"
        # 所有写死 85 的车手属性相关位置（反汇编定位）
        cap_sites = [
            (0x1B383C, "B8 55 00 00 00", f"B8 {cap_hex} 00 00 00", "cCaracProfile::LoadFromDB"),
            (0x1B3BA5, "B8 55 00 00 00", f"B8 {cap_hex} 00 00 00", "cCaracProfile::SetCarac"),
            (0x1B3CED, "B9 55 00 00 00", f"B9 {cap_hex} 00 00 00", "cCaracProfile::SetLimit"),
            (0x1B64F6, "83 F8 55", f"83 F8 {cap_hex}", "cCaracProfile::LoadFromTR_Age (cmp)"),
            (0x1B64F9, "B9 55 00 00 00", f"B9 {cap_hex} 00 00 00", "cCaracProfile::LoadFromTR_Age (mov)"),
            (0x1B9010, "BA 55 00 00 00", f"BA {cap_hex} 00 00 00", "cFitnessCaracsSet::GetCarac"),
            (0x3D97D6, "BF 55 00 00 00", f"BF {cap_hex} 00 00 00", "ComputeProgressionLevel"),
            (0x435E99, "83 F8 55", f"83 F8 {cap_hex}", "CyclistTools::iGetCharacFromBitfield"),
        ]
        for rva, old_hex, new_hex, _name in cap_sites:
            patch(rva, old_hex, new_hex)
    if finop_stub:
        patch(FINOP_SITE, FINOP_ORIG,
              "E9" + struct.pack("<i", finop_stub[0] - (FINOP_SITE + 5)).hex())
    if realtime and realtime.get("tick"):
        patch(REALTIME_HOOK_SITE, REALTIME_HOOK_ORIG,
              "E9" + struct.pack("<i", realtime["cap_rva"] - (REALTIME_HOOK_SITE + 5)).hex())
        patch(TICK_SITE, TICK_ORIG,
              "E9" + struct.pack("<i", realtime["pay_rva"] - (TICK_SITE + 5)).hex())
    elif realtime:
        patch(REALTIME_HOOK_SITE, REALTIME_HOOK_ORIG,
              "E9" + struct.pack("<i", realtime["stub_rva"] - (REALTIME_HOOK_SITE + 5)).hex())

    if race_stubs:
        (a, b, b_rva), race_base = race_stubs
        for site, stub_rva in ((0x2C7407, race_base), (0x2C742A, b_rva)):
            where = off(site)
            assert data[where] == 0xE8, hex(site)
            rel = struct.unpack_from("<i", data, where + 1)[0]
            tgt = site + 5 + rel
            assert tgt in (0x2C4920, 0x6F4D00), (hex(site), hex(tgt))
            data[where:where + 5] = b"\xE9" + struct.pack("<i", stub_rva - (site + 5))
            patches.append(dict(rva=hex(site), before="E8 rel32", after="E9 rel32(race-bonus stub)"))

    for site, stub_rva, _stub in prize_stubs:
        where = off(site)
        assert data[where] == 0xE8, hex(site)
        rel = struct.unpack_from("<i", data, where + 1)[0]
        assert site + 5 + rel == 0x2C7900, hex(site)
        new = b"\xE9" + struct.pack("<i", stub_rva - (site + 5))
        data[where:where + 5] = new
        patches.append(dict(rva=hex(site), before="E8 rel32(GetPrimes)", after="E9 rel32(prize-mult stub)"))

    total = len(code)   # 所有追加代码完成后再计算段大小
    hdr = bytearray(40)
    hdr[:8] = b".cjkext\0"
    struct.pack_into("<IIII", hdr, 8, total, base, align(total, fa), raw)
    struct.pack_into("<I", hdr, 36, 0xE0000020 if (args.realtime_settle or args.realtime_probe or args.realtime_tick or args.mailbox_bonus or args.mailbox_prize) else 0x60000020)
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
    if finop_stub and mailbox_rva is not None:
        (Path(ROOT / "build" / "mailbox_meta.json")).write_text(
            json.dumps(dict(mailbox_rva=mailbox_rva, base=base, prize_hook=True), indent=2), encoding="utf-8")
        print(f"奖金操作邮箱 mailbox rva {mailbox_rva:#x}, stub {finop_stub[0]:#x}")
    if race_stubs and mailbox_rva is not None:
        (Path(ROOT / "build" / "mailbox_meta.json")).write_text(
            json.dumps(dict(mailbox_rva=mailbox_rva, base=base), indent=2), encoding="utf-8")
        print(f"邮箱 bonus mailbox rva {mailbox_rva:#x}")
    if realtime:
        meta = dict(probe=bool(args.realtime_probe), tick=bool(realtime.get("tick")),
                    base=base, mailbox_rva=realtime["mailbox_rva"],
                    stub_rva=realtime.get("stub_rva", realtime.get("pay_rva")),
                    hook_site=REALTIME_HOOK_SITE)
        (ROOT / "build" / "realtime_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        info = f"实时结算 mailbox rva {realtime['mailbox_rva']:#x}"
        if "stub_rva" in realtime:
            info += f", stub {realtime['stub_rva']:#x}"
        if "cap_rva" in realtime:
            info += f", capture {realtime['cap_rva']:#x}, pay {realtime['pay_rva']:#x}"
        print(info)
    print(f"输出: {args.out}")


if __name__ == "__main__":
    main()

