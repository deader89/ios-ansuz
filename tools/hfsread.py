#!/usr/bin/env python3
"""Minimal read-only HFS+/HFSX reader.
Usage: hfsread.py SOURCE PATH OUT
  SOURCE = image file path, or adb:/dev/block/sdXN (reads blocks via adb exec-out dd)
Prints file record info (ID, size, mod date) and writes the data fork to OUT ('-' = info only).
"""
import struct, subprocess, sys, datetime, os

ADB = os.environ.get("ADB", "adb")


class Src:
    def __init__(self, spec):
        self.cache = {}
        if spec.startswith("adb:"):
            self.dev = spec[4:]
            self.f = None
        else:
            self.f = open(spec, "rb")

    def read(self, off, n):
        if self.f:
            self.f.seek(off)
            return self.f.read(n)
        # adb: read 4 KiB aligned
        b0, b1 = off // 4096, (off + n + 4095) // 4096
        key = (b0, b1)
        if key not in self.cache:
            out = subprocess.run([ADB, "exec-out", f"dd if={self.dev} bs=4096 skip={b0} count={b1 - b0} 2>/dev/null"],
                                 capture_output=True, check=True).stdout
            assert len(out) == (b1 - b0) * 4096, (len(out), b0, b1)
            self.cache[key] = out
        d = self.cache[key]
        s = off - b0 * 4096
        return d[s:s + n]


def fork(d, o):
    size, clump, total = struct.unpack_from(">QII", d, o)
    ext = [struct.unpack_from(">II", d, o + 16 + 8 * i) for i in range(8)]
    return size, [e for e in ext if e[1]]


class HFS:
    def __init__(self, src):
        self.s = src
        vh = src.read(1024, 512)
        assert vh[:2] in (b"H+", b"HX"), vh[:2]
        self.bs = struct.unpack_from(">I", vh, 40)[0]
        self.cat_size, self.cat_ext = fork(vh, 0x110)
        hdr = self.fread(self.cat_ext, 0, 512)
        (self.depth, self.root, _, _, _, self.nsz) = struct.unpack_from(">HIIIIH", hdr, 14)
        self.cmp = hdr[14 + 0x25]  # keyCompareType (0xCF fold, 0xBC binary)

    def fread(self, exts, off, n):
        out = b""
        pos = 0
        for start, cnt in exts:
            ln = cnt * self.bs
            if off < pos + ln and n > 0:
                rel = off - pos
                take = min(n, ln - rel)
                out += self.s.read(start * self.bs + rel, take)
                off += take
                n -= take
            pos += ln
        if n:
            raise IOError("read past known extents (extents overflow not supported)")
        return out

    def node(self, i):
        d = self.fread(self.cat_ext, i * self.nsz, self.nsz)
        kind = struct.unpack_from(">b", d, 8)[0]
        nrec = struct.unpack_from(">H", d, 10)[0]
        offs = [struct.unpack_from(">H", d, self.nsz - 2 * (k + 1))[0] for k in range(nrec + 1)]
        return d, kind, [(offs[k], offs[k + 1]) for k in range(nrec)]

    @staticmethod
    def key(d, o):
        klen, parent, nlen = struct.unpack_from(">HIH", d, o)
        name = d[o + 8:o + 8 + 2 * nlen].decode("utf-16-be")
        return klen, parent, name

    def norm(self, parent, name):
        return (parent, name.lower() if self.cmp != 0xBC else name.encode("utf-16-be"))

    def lookup(self, parent, name):
        want = self.norm(parent, name)
        n = self.root
        while True:
            d, kind, recs = self.node(n)
            if kind == 0:  # index
                child = None
                for a, b in recs:
                    klen, p, nm = self.key(d, a)
                    if self.norm(p, nm) <= want:
                        child = struct.unpack_from(">I", d, a + 2 + klen)[0]
                    else:
                        break
                if child is None:
                    return None
                n = child
            elif kind == -1:
                for a, b in recs:
                    klen, p, nm = self.key(d, a)
                    if self.norm(p, nm) == want:
                        return d[a + 2 + klen:b]
                return None
            else:
                raise ValueError(f"unexpected node kind {kind}")

    def resolve(self, path):
        cnid = 2  # root folder
        rec = None
        for comp in [c for c in path.split("/") if c]:
            rec = self.lookup(cnid, comp)
            if rec is None:
                raise FileNotFoundError(comp)
            typ = struct.unpack_from(">h", rec, 0)[0]
            cnid = struct.unpack_from(">I", rec, 8)[0]
        return rec


def main():
    src, path, out = sys.argv[1:4]
    h = HFS(Src(src))
    rec = h.resolve(path)
    typ = struct.unpack_from(">h", rec, 0)[0]
    cnid = struct.unpack_from(">I", rec, 8)[0]
    mod = struct.unpack_from(">I", rec, 16)[0]
    t = (datetime.datetime(1904, 1, 1) + datetime.timedelta(seconds=mod)).isoformat()
    if typ != 2:
        print(f"{path}: folder id={cnid} mod={t}")
        return
    size, ext = fork(rec, 88)
    print(f"{path}: file id={cnid} size={size} mod={t} extents={ext}")
    if out != "-":
        data = h.fread(ext, 0, size)
        open(out, "wb").write(data)
        print(f"wrote {out} ({len(data)} bytes)")


if __name__ == "__main__":
    main()
