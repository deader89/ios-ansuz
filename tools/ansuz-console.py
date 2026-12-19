#!/usr/bin/env python3
"""Talk to the ansuz iOS USB debug console (CDC-ACM, VID 0525 PID A4A7, xnu patch 0086/0118).

The console exists only while iOS runs (not in Android recovery). The port is opened raw:
a tty with ECHO on would send the phone's output straight back as input.

Examples:
  tools/ansuz-console.py info                    # one command, print the reply
  tools/ansuz-console.py dump -o boot.log -t 30  # whole log ring since boot, then live, 30 s
  tools/ansuz-console.py log -t 0                # live log until Ctrl-C
  tools/ansuz-console.py "rd 11201c04"           # read one physical register (careful: a bad
                                                 # address can crash the kernel)
Console commands: help, info, log (toggle live stream), dump, tail, rd <pa>, wr <pa> <val>, reboot.
"""
import argparse
import glob
import os
import select
import sys
import termios
import time


def find_port():
    for p in sorted(glob.glob("/sys/class/tty/ttyACM*")):
        try:
            dev = os.path.realpath(os.path.join(p, "device", ".."))
            vid = open(os.path.join(dev, "idVendor")).read().strip()
            pid = open(os.path.join(dev, "idProduct")).read().strip()
        except OSError:
            continue
        if (vid, pid) == ("0525", "a4a7"):
            return "/dev/" + os.path.basename(p)
    return None


def open_raw(dev):
    fd = os.open(dev, os.O_RDWR | os.O_NOCTTY)
    a = termios.tcgetattr(fd)
    a[0] = 0                                   # iflag: no CR/NL mapping, no XON/XOFF
    a[1] = 0                                   # oflag: no output processing
    a[2] = (a[2] & ~(termios.CSIZE | termios.PARENB)) | termios.CS8 | termios.CREAD | termios.CLOCAL
    a[3] = 0                                   # lflag: no echo, no canonical mode, no signals
    a[6][termios.VMIN] = 0
    a[6][termios.VTIME] = 0
    termios.tcsetattr(fd, termios.TCSANOW, a)
    termios.tcflush(fd, termios.TCIOFLUSH)
    return fd


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("commands", nargs="*", help="console commands, sent one at a time")
    ap.add_argument("-d", "--device", help="tty (default: find VID 0525 PID A4A7)")
    ap.add_argument("-t", "--time", type=float, default=None,
                    help="seconds to read after the last command (0 = until Ctrl-C; "
                         "default 2, or 0 for log/dump)")
    ap.add_argument("-o", "--output", help="append output to this file instead of stdout")
    args = ap.parse_args()

    dev = args.device or find_port()
    if not dev:
        sys.exit("no ansuz console found (is iOS running and the cable connected?)")
    secs = args.time
    if secs is None:
        secs = 0 if any(c.strip() in ("log", "dump") for c in args.commands) else 2

    fd = open_raw(dev)
    out = open(args.output, "ab") if args.output else sys.stdout.buffer
    total = 0

    def pump(until):
        nonlocal total
        while until is None or time.time() < until:
            r, _, _ = select.select([fd], [], [], 0.25)
            if r:
                d = os.read(fd, 65536)
                if d:
                    total += len(d)
                    out.write(d.replace(b"\r\n", b"\n") if not args.output else d)
                    out.flush()

    try:
        time.sleep(0.3)
        streaming = any(c.strip() in ("log", "dump") for c in args.commands)
        if not streaming:
            # "log" toggles a live stream that stays on across opens: switch it off first, so
            # the reply is not buried in log lines
            os.write(fd, b"info\r")
            termios.tcdrain(fd)
            buf = bytearray()
            end = time.time() + 1.0
            while time.time() < end and b"stream=" not in buf:
                r, _, _ = select.select([fd], [], [], 0.1)
                if r:
                    buf.extend(os.read(fd, 65536))
            if b"stream=1" in buf:
                os.write(fd, b"log\r")
                termios.tcdrain(fd)
            time.sleep(0.3)
            termios.tcflush(fd, termios.TCIFLUSH)
        else:
            pump(time.time() + 0.2)            # show the banner the phone sends on open
        for c in args.commands:
            os.write(fd, c.encode() + b"\r")
            termios.tcdrain(fd)
            pump(time.time() + 0.4)
        pump(None if secs == 0 else time.time() + secs)
    except KeyboardInterrupt:
        pass
    finally:
        os.close(fd)
        if args.output:
            out.close()
            print("%d bytes -> %s" % (total, args.output), file=sys.stderr)


if __name__ == "__main__":
    main()
