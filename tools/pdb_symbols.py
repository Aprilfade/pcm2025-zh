"""Resolve function symbols from the game DLL's PDB via dbghelp (ctypes).

This does not touch any game file: it loads symbols for a DLL on disk and lists
matching function names with their RVAs.

usage:
  python tools/pdb_symbols.py <dll> [keyword ...]
  python tools/pdb_symbols.py <dll> --count
"""
import ctypes
import ctypes.wintypes as wt
import struct
import sys
from ctypes import POINTER, byref, c_void_p, c_ulong, c_wchar, c_wchar_p
from pathlib import Path

MAX_SYM_NAME = 2000
SYMOPT_UNDNAME = 0x00000002
SYMOPT_DEFERRED_LOADS = 0x00000004
SYMOPT_LOAD_ANYTHING = 0x00000040
SYMOPT_AUTO_PUBLICS = 0x00010000
SYMOPT_NO_PROMPTS = 0x00080000
SYMOPT_DEBUG = 0x80000000

IMAGE_DIRECTORY_ENTRY_EXPORT = 0


class SYMBOL_INFOW(ctypes.Structure):
    _fields_ = [
        ('SizeOfStruct', c_ulong),
        ('TypeIndex', c_ulong),
        ('Reserved', ctypes.c_ulonglong * 2),
        ('Index', c_ulong),
        ('Size', c_ulong),
        ('ModBase', ctypes.c_ulonglong),
        ('Flags', c_ulong),
        ('Value', ctypes.c_ulonglong),
        ('Address', ctypes.c_ulonglong),
        ('Register', c_ulong),
        ('Scope', c_ulong),
        ('Tag', c_ulong),
        ('NameLen', c_ulong),
        ('MaxNameLen', c_ulong),
        ('Name', c_wchar * 1),
    ]


ENUMSYMSPROC = ctypes.WINFUNCTYPE(wt.BOOL, POINTER(SYMBOL_INFOW), c_ulong, c_void_p)


def image_base(path):
    with open(path, 'rb') as f:
        head = f.read(0x400)
    pe = struct.unpack_from('<I', head, 0x3C)[0]
    magic = struct.unpack_from('<H', head, pe + 24)[0]
    if magic == 0x20b:
        return struct.unpack_from('<Q', head, pe + 24 + 24)[0]
    return struct.unpack_from('<I', head, pe + 24 + 28)[0]


def image_size(path):
    with open(path, 'rb') as f:
        head = f.read(0x400)
    pe = struct.unpack_from('<I', head, 0x3C)[0]
    return struct.unpack_from('<I', head, pe + 24 + 56)[0]


def main():
    dll = Path(sys.argv[1]).resolve()
    keywords = [a.lower() for a in sys.argv[2:] if not a.startswith('--')]
    count_only = '--count' in sys.argv

    dbghelp = ctypes.WinDLL('dbghelp', use_last_error=True)
    dbghelp.SymSetOptions.argtypes = [c_ulong]
    dbghelp.SymSetOptions.restype = c_ulong
    dbghelp.SymInitializeW.argtypes = [c_void_p, c_wchar_p, wt.BOOL]
    dbghelp.SymInitializeW.restype = wt.BOOL
    dbghelp.SymLoadModuleExW.argtypes = [c_void_p, c_void_p, c_wchar_p, c_wchar_p,
                                         ctypes.c_ulonglong, c_ulong, c_void_p, c_ulong]
    dbghelp.SymLoadModuleExW.restype = ctypes.c_ulonglong
    dbghelp.SymEnumSymbolsW.argtypes = [c_void_p, ctypes.c_ulonglong, c_wchar_p, ENUMSYMSPROC, c_void_p]
    dbghelp.SymEnumSymbolsW.restype = wt.BOOL
    dbghelp.SymGetModuleInfoW64.argtypes = [c_void_p, ctypes.c_ulonglong, c_void_p]

    dbghelp.SymSetOptions(SYMOPT_UNDNAME | SYMOPT_DEFERRED_LOADS | SYMOPT_LOAD_ANYTHING
                          | SYMOPT_NO_PROMPTS | SYMOPT_AUTO_PUBLICS)
    handle = c_void_p(0x1234)
    if not dbghelp.SymInitializeW(handle, None, False):
        raise SystemExit(f'SymInitialize failed: {ctypes.get_last_error()}')

    base = image_base(dll)
    size = image_size(dll)
    print(f'dll   : {dll.name} ({dll.stat().st_size} bytes)')
    print(f'base  : {base:#x}  size: {size:#x}')
    mod_base = dbghelp.SymLoadModuleExW(handle, None, str(dll), None, base, size, None, 0)
    if not mod_base:
        raise SystemExit(f'SymLoadModuleEx failed: {ctypes.get_last_error()}')
    print(f'loaded module at {mod_base:#x}')

    hits = []
    total = [0]
    debug = ['--debug' in sys.argv]

    def callback(sym, size_, context):
        total[0] += 1
        # read the record through raw offsets; the struct layout has caused
        # truncated names, and SYMBOL_INFOW places NameLen/MaxNameLen/Name at
        # fixed positions on x64.
        addr = ctypes.cast(sym, c_void_p).value
        size_of_struct = ctypes.c_uint32.from_address(addr).value
        name_len = ctypes.c_uint32.from_address(addr + 76).value
        max_name = ctypes.c_uint32.from_address(addr + 80).value
        module = ctypes.c_uint64.from_address(addr + 32).value
        value = ctypes.c_uint64.from_address(addr + 48).value
        address = ctypes.c_uint64.from_address(addr + 56).value
        if debug[0] and total[0] <= 5:
            print(f'  [dbg] sizeof={size_of_struct} namelen={name_len} maxname={max_name} '
                  f'modbase={module:#x} value={value:#x}')
        if 0 < name_len <= max_name and name_len < 2000:
            name = ctypes.wstring_at(addr + 84, name_len)
        else:
            name = ''
        if not keywords or any(k in name.lower() for k in keywords):
            if len(hits) < 4000:
                hits.append(((address or value) - mod_base, size_, name))
        return True

    cb = ENUMSYMSPROC(callback)
    if not dbghelp.SymEnumSymbolsW(handle, mod_base, None, cb, None):
        err = ctypes.get_last_error()
        if err:
            raise SystemExit(f'SymEnumSymbols failed: {err}')

    print(f'symbols enumerated: {total[0]}, matched: {len(hits)}')
    if count_only:
        return
    hits.sort(key=lambda h: h[0])
    dump = '--dump' in sys.argv
    if dump:
        blob = dll.read_bytes()
        pe = struct.unpack_from('<I', blob, 0x3C)[0]
        nsec = struct.unpack_from('<H', blob, pe + 6)[0]
        opt = pe + 24
        sec_tab = opt + struct.unpack_from('<H', blob, pe + 20)[0]
        secs = [struct.unpack_from('<IIII', blob, sec_tab + i * 40 + 8) for i in range(nsec)]

        def rva_to_off(rva):
            for vs, va, rs, ro in secs:
                if va <= rva < va + rs:
                    return ro + rva - va
            return None
    for rva, size_, name in hits[:200]:
        line = f'  {rva:#010x} {size_:>6}  {name}'
        if dump and size_ and rva > 0:
            foff = rva_to_off(rva)
            if foff is not None:
                raw = blob[foff:foff + min(size_, 48)]
                floats = struct.unpack_from(f'<{len(raw) // 4}f', raw) if len(raw) >= 4 else ()
                line += f'\n              hex={raw[:24].hex()}\n              f32={[round(v, 2) for v in floats[:6]]}'
        print(line)


if __name__ == '__main__':
    main()
