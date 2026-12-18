#!/usr/bin/env python3
"""Overwrite an HFS+ file's data in place, on an image or a phone partition via adb.
Usage: hfs_inplace.py SOURCE PATH EXPECTED_OLD_FILE NEW_FILE [--write] [--resize]
Refuses unless the current on-disk content equals EXPECTED_OLD_FILE.
Without --resize the sizes must match, and only the file's own data blocks are written (no metadata).
With --resize the new size may differ if it fits the blocks already allocated to the file; then the only metadata
written is the 8-byte logicalSize of the file's catalog record, and only if that catalog node is not among the
blocks of the pending journal transactions (a replay at mount would otherwise undo it).
"""
import hashlib, os, struct, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hfsread import HFS, Src, fork, ADB

src, path, old_p, new_p = sys.argv[1:5]
do_write = "--write" in sys.argv
resize = "--resize" in sys.argv
s = Src(src)
h = HFS(s)
bs = h.bs
md5 = lambda b: hashlib.md5(b).hexdigest()


def locate(h, path):
    """(leaf node number, offset of the record data in the node, node bytes) of PATH's catalog record"""
    parts = [c for c in path.split("/") if c]
    cnid = 2
    for comp in parts[:-1]:
        cnid = struct.unpack_from(">I", h.lookup(cnid, comp), 8)[0]
    want = h.norm(cnid, parts[-1])
    n = h.root
    while True:
        d, kind, recs = h.node(n)
        if kind == 0:
            child = None
            for a, b in recs:
                klen, p, nm = h.key(d, a)
                if h.norm(p, nm) <= want:
                    child = struct.unpack_from(">I", d, a + 2 + klen)[0]
                else:
                    break
            assert child is not None
            n = child
        elif kind == -1:
            for a, b in recs:
                klen, p, nm = h.key(d, a)
                if h.norm(p, nm) == want:
                    return n, a + 2 + klen, d
            raise FileNotFoundError(path)
        else:
            raise ValueError(kind)


def node_disk_offset(h, n):
    off, pos = n * h.nsz, 0
    for start, cnt in h.cat_ext:
        ln = cnt * h.bs
        if pos <= off < pos + ln:
            assert off + h.nsz <= pos + ln, "catalog node spans extents"
            return start * h.bs + (off - pos)
        pos += ln
    raise IOError("catalog node beyond known extents")


def journal_blocks(s, bs):
    """byte ranges (offset, length) written by the pending journal transactions"""
    vh = s.read(1024, 512)
    if not struct.unpack_from(">I", vh, 4)[0] & 0x2000:
        return []
    jib = struct.unpack_from(">I", vh, 12)[0]
    joff, jsize = struct.unpack_from(">QQ", s.read(jib * bs, 512), 36)
    jh = s.read(joff, 512)
    fmt = ">" if struct.unpack_from(">I", jh, 4)[0] == 0x12345678 else "<"
    magic, _, start, end, _, blhdr_size, _, jhs = struct.unpack_from(fmt + "IIQQQIII", jh, 0)
    assert magic == 0x4A4E4C78, hex(magic)

    def jread(off, n):
        out = b""
        while n:
            if off >= jsize:
                off = jhs + (off - jsize)
            take = min(n, jsize - off)
            out += s.read(joff + off, take)
            off += take
            n -= take
        return out

    cur, out, ntx = start, [], 0
    while cur != end:
        ntx += 1
        assert ntx < 100000, "journal walk did not terminate"
        hdr = jread(cur, blhdr_size)
        _, num_b, used = struct.unpack_from(fmt + "HHI", hdr, 0)
        for i in range(1, num_b):
            bnum, bsize, _ = struct.unpack_from(fmt + "QII", hdr, 16 + 16 * i)
            if bnum != 0xFFFFFFFFFFFFFFFF:
                out.append((bnum * jhs, bsize))
        cur += used
        if cur >= jsize:
            cur = jhs + (cur - jsize)
    return out


def write_at(off, data):
    if src.startswith("adb:"):
        assert off % 4096 == 0 and len(data) % 4096 == 0
        p = subprocess.run([ADB, "exec-in", f"dd of={src[4:]} bs=4096 seek={off // 4096} count={len(data) // 4096} "
                            "conv=notrunc,fsync 2>/dev/null"], input=data)
        assert p.returncode == 0, p.returncode
    else:
        with open(src, "r+b") as f:
            f.seek(off)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())


rec = h.resolve(path)
assert struct.unpack_from(">h", rec, 0)[0] == 2, "not a file"
size, ext = fork(rec, 88)
old = open(old_p, "rb").read()
new = open(new_p, "rb").read()
alloc = sum(c for _, c in ext) * bs
assert size == len(old), f"disk size {size} != old file {len(old)}"
if len(new) != size:
    assert resize, f"size mismatch: disk={size} new={len(new)} (pass --resize)"
    assert 0 < len(new) <= alloc, f"new size {len(new)} does not fit the allocated {alloc} bytes"
cur = h.fread(ext, 0, size)
print(f"{path}: size={size} -> {len(new)} alloc={alloc} extents={ext} disk={md5(cur)} old={md5(old)} new={md5(new)}")
if cur == new:
    print("  already up to date")
    sys.exit(0)
assert cur == old, "on-disk content is not the expected old file: refusing to write"

node_off = None
if len(new) != size:
    n, roff, d = locate(h, path)
    assert struct.unpack_from(">Q", d, roff + 88)[0] == size
    node_off = node_disk_offset(h, n)
    assert node_off % 4096 == 0 and h.nsz % 4096 == 0
    hits = [(o, l) for o, l in journal_blocks(s, bs) if o < node_off + h.nsz and node_off < o + l]
    print(f"  catalog leaf node {n} at byte {node_off}, record +{roff}; pending journal blocks on it: {hits or 'none'}")
    assert not hits, "the catalog node is in the pending journal: a replay would undo the size change"
if not do_write:
    print("  dry run OK (pass --write)")
    sys.exit(0)

# data: keep the bytes after the new EOF in the last block exactly as they are
tail = h.fread(ext, len(new), alloc - len(new))
payload = new + tail
pos = 0
for start, cnt in ext:
    write_at(start * bs, payload[pos:pos + cnt * bs])
    pos += cnt * bs
    print(f"  wrote blocks {start}+{cnt}")
if node_off is not None:
    nd = bytearray(Src(src).read(node_off, h.nsz))   # fresh read, no cache
    n, roff, d = locate(HFS(Src(src)), path)
    assert bytes(nd) == d, "catalog node changed under us"
    struct.pack_into(">Q", nd, roff + 88, len(new))
    write_at(node_off, bytes(nd))
    print(f"  logicalSize {size} -> {len(new)} written to catalog node {n}")
# read back, bypassing the cache
h2 = HFS(Src(src))
size2, ext2 = fork(h2.resolve(path), 88)
back = h2.fread(ext2, 0, size2)
ok = back == new and ext2 == ext
print("  verify:", "OK" if ok else "MISMATCH", size2, md5(back))
sys.exit(0 if ok else 1)
