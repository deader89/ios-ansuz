#!/usr/bin/env python3
"""Symbolize a crash pc/backtrace against a Mach-O (arm64) symbol table.
Usage: macho_sym.py MACHO PC [BT...]  (hex addresses, unslid)
"""
import struct, sys, bisect
path, pc, *bt = sys.argv[1:]
pc = int(pc, 16); bt = [int(x, 16) for x in bt]
d = open(path, 'rb').read()
magic, cpu, sub, ft, ncmds, sz, flags, _ = struct.unpack_from('<IiiIIIII', d, 0)
assert magic == 0xfeedfacf, hex(magic)
off = 32; segs = []; symtab = None
for _ in range(ncmds):
    cmd, csz = struct.unpack_from('<II', d, off)
    if cmd == 0x19:
        name = d[off+8:off+24].rstrip(b'\0').decode()
        vmaddr, vmsize, fileoff, filesize = struct.unpack_from('<QQQQ', d, off+24)
        segs.append((name, vmaddr, vmsize, fileoff, filesize))
    elif cmd == 0x2:
        symtab = struct.unpack_from('<IIII', d, off+8)
    off += csz
text = [s for s in segs if s[0] == '__TEXT'][0]
def word(vm):
    for n, va, vs, fo, fs in segs:
        if va <= vm < va + fs:
            return struct.unpack_from('<I', d, fo + vm - va)[0]
    return None
isbrk = lambda w: w is not None and (w & 0xFFE0001F) == 0xD4200000
iscall = lambda w: w is not None and ((w & 0xFC000000) == 0x94000000 or (w & 0xFFFFFC1F) == 0xD63F0000)
syms = []
if symtab:
    so, ns, stro, strs = symtab
    for i in range(ns):
        nx, nt, nsec, nd, nv = struct.unpack_from('<IBBHQ', d, so + 16*i)
        if nt & 0xe == 0xe and nv:
            e = d.index(b'\0', stro + nx)
            syms.append((nv, d[stro+nx:e].decode(errors='replace')))
syms.sort(); keys = [s[0] for s in syms]
def sym(vm):
    i = bisect.bisect_right(keys, vm) - 1
    return f"{syms[i][1]}+0x{vm-syms[i][0]:x}" if i >= 0 else '?'
print("segments:", [(n, hex(va), hex(vs)) for n, va, vs, *_ in segs], "nsyms", len(syms))
lo = pc - (text[1] + text[2]); hi = pc - text[1]
for base in range(lo & ~0x3fff, hi + 1, 0x4000):
    if not isbrk(word(pc - base)): continue
    inb = [a for a in bt if text[1] <= a - base < text[1] + text[2]]
    if all(iscall(word(a - base - 4)) for a in inb):
        print(f"slide 0x{base:x}: pc -> 0x{pc-base:x} brk=0x{word(pc-base):08x} {sym(pc-base)}")
        for a in bt:
            print(f"   0x{a:x} -> " + (f"0x{a-base:x} {sym(a-base)}" if a in inb else "(outside bundle)"))
