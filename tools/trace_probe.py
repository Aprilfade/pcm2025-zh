"""Diagnostic: count calls to PCM2025 text-path entry points.

Patches the first instruction(s) of selected functions with a jump into a
stub that (a) executes the stolen original instructions, (b) increments a
counter, (c) records rdx/r8/ecx samples, and (d) jumps back.  Run the game,
then read the counters from the loaded GameCyclingDLL_Master.dll module base.

usage:
  python tools/trace_probe.py --dll <original DLL> --out build/trace_probe.dll
"""
import argparse
import struct
from pathlib import Path

SITES = [
    ("SetMapIndicesFromUTF8", 0x6C2860),
    ("SetMapIndicesBytes", 0x6C27A0),
    ("SetMapIndicesChars", 0x6C26C0),
    ("SetTextACP", 0x6C2F70),
    ("SetText", 0x6C3020),
    ("BuildText", 0x6C11C0),
    ("TranslateUTF8ToANSI", 0x68F3B0),
    ("Localize", 0x14DFD0),
]

COUNTERS = 0   # 8 x u32
SAMPLES = 0x40  # 8 x 32 bytes


def align(n, a):
    return (n + a - 1) // a * a


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dll", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    data = bytearray(args.dll.read_bytes())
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

    code = bytearray()
    labels = {}
    fixups = []

    def label(name):
        labels[name] = base + len(code)

    def emit(hexstr):
        code.extend(bytes.fromhex(hexstr.replace(" ", "")))

    def jmp(op, target):
        emit(op)
        fixups.append((len(code), target))
        code.extend(b"\0\0\0\0")

    # stub area layout: string capture buffer, counters, samples
    label("strbuf")
    code.extend(b"\0" * 96)
    label("counters")
    code.extend(b"\0" * (len(SITES) * 4))
    label("samples")
    code.extend(b"\0" * (len(SITES) * 32))
    code.extend(b"\0" * 16)

    import capstone
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
    site_rvas = []
    for idx, (name, rva) in enumerate(SITES):
        stolen_len = 0
        for ins in md.disasm(bytes(data[off(rva):off(rva) + 16]), rva):
            assert "rip" not in ins.op_str, (name, "rip-relative first instructions")
            stolen_len += ins.size
            if stolen_len >= 5:
                break
        assert 5 <= stolen_len <= 15, (name, stolen_len)
        label(f"stub{idx}")
        site_off = off(rva)
        stolen = bytes(data[site_off:site_off + stolen_len])
        code.extend(stolen)                       # execute stolen instructions
        emit("FF05")                              # inc dword [rip + counter]
        fixups.append((len(code), ("counter", idx)))
        code.extend(b"\0\0\0\0")
        if idx == 0:
            emit("4C8D05")                        # lea r8,[rip+strbuf]
            fixups.append((len(code), "strbuf"))
            code.extend(b"\0\0\0\0")
            emit("31C9")                          # xor ecx,ecx
            copy_start = len(code)
            emit("8A040A")                        # mov al,[rdx+rcx]
            emit("41880408")                      # mov [r8+rcx],al
            emit("FFC1")                          # inc ecx
            emit("83F960")                        # cmp ecx,0x60
            jmp("0F82", None)                     # jb copy_loop (filled below)
            loop_fix = len(fixups) - 1
            loop_start = copy_start
            fixups[loop_fix] = (fixups[loop_fix][0], loop_start)
            # 用 mov 而不是 or 更准确：
            # 但上面已 or，简化：改为 mov [r8+rcx-1],al
            # （为了少改代码，这里直接用 or 累加，读取时只看非零字节）

        emit("488915")                            # mov [rip+sample], rdx
        fixups.append((len(code), ("sample", idx)))
        code.extend(b"\0\0\0\0")
        emit("4C894508")                          # mov [rsp+?]... replaced below
        # store r8 and ecx at sample+8 / sample+16
        code[-4:] = b""
        emit("4C8905")                            # mov [rip+sample+8], r8
        fixups.append((len(code), ("sample8", idx)))
        code.extend(b"\0\0\0\0")
        emit("890D")                              # mov [rip+sample+16], ecx
        fixups.append((len(code), ("sample16", idx)))
        code.extend(b"\0\0\0\0")
        jmp("E9", rva + stolen_len)               # back to the function body
        site_rvas.append((name, rva, stolen_len))

    endcode = len(code)
    code.extend(b"\0" * (align(len(code), 16) - len(code)))

    def patch_jmp(rva, target):
        where = off(rva)
        rel = target - (rva + 5)
        data[where:where + 5] = b"\xe9" + struct.pack("<i", rel)

    for idx, (name, rva, stolen_len) in enumerate(site_rvas):
        patch_jmp(rva, labels[f"stub{idx}"])

    for pos, target in fixups:
        if isinstance(target, tuple):
            kind, idx = target
            if kind == "counter":
                dest = labels["counters"] + idx * 4
            elif kind == "sample":
                dest = labels["samples"] + idx * 32
            elif kind == "sample8":
                dest = labels["samples"] + idx * 32 + 8
            else:
                dest = labels["samples"] + idx * 32 + 16
        else:
            dest = labels[target] if isinstance(target, str) else target
        struct.pack_into("<i", code, pos, dest - (base + pos + 4))

    hdr = bytearray(40)
    hdr[:8] = b".trcprb\0"
    struct.pack_into("<IIII", hdr, 8, len(code), base, align(len(code), fa), raw)
    struct.pack_into("<I", hdr, 36, 0xE0000020)  # read+write+execute (counters are written at runtime)
    data[st + count * 40:st + (count + 1) * 40] = hdr
    struct.pack_into("<H", data, pe + 6, count + 1)
    struct.pack_into("<I", data, opt + 56, align(base + len(code), sa))
    struct.pack_into("<I", data, opt + 64, 0)
    data.extend(b"\0" * (raw - len(data)))
    data.extend(code)
    data.extend(b"\0" * (align(len(data), fa) - len(data)))
    args.out.write_bytes(bytes(data))
    print(f"section rva={base:#x} code={endcode}")
    print(f"STRBUF   rva={labels['strbuf']:#x}")
    print(f"COUNTERS rva={labels['counters']:#x}")
    print(f"SAMPLES  rva={labels['samples']:#x}")
    for i, (name, rva, n) in enumerate(site_rvas):
        print(f"  [{i}] {name} @ {rva:#x} (stole {n})")


if __name__ == "__main__":
    main()
