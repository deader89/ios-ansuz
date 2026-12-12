#!/bin/bash
# Build the ios-ansuz MT6878 diagnostic shim using the local Android Clang toolchain.
set -euo pipefail
cd "$(dirname "$0")"

TOOLCHAIN="/home/work/ansuz-kernel-src/prebuilts/clang/host/linux-x86/clang-r487747c/bin"
CC="$TOOLCHAIN/clang"
LD="$TOOLCHAIN/ld.lld"
OBJCOPY="$TOOLCHAIN/llvm-objcopy"
READELF="$TOOLCHAIN/llvm-readelf"
NM="$TOOLCHAIN/llvm-nm"

CFLAGS="--target=aarch64-linux-gnu -O2 -ffreestanding -nostdlib -fno-pic -fno-pie -mgeneral-regs-only -mstrict-align -fno-stack-protector -Wall -Wextra"
mkdir -p out

for f in start.S shim.c console.c mmu.c fdt.c loader.c; do
	"$CC" $CFLAGS -c "$f" -o "out/${f%.*}.o"
done

abs=$("$READELF" -r out/shim.o out/console.o out/mmu.o out/fdt.o out/loader.o | grep -c ABS64 || true)
[ "$abs" = 0 ] || { echo "error: $abs absolute relocations in C objects" >&2; exit 1; }

"$LD" -static -T shim.ld --build-id=none -N \
	out/start.o out/shim.o out/console.o out/mmu.o out/fdt.o out/loader.o -o out/shim.elf

"$OBJCOPY" -O binary out/shim.elf out/Image
size=$("$NM" out/shim.elf | awk '$3=="_end"{print strtonum("0x"$1)}')
truncate -s "$size" out/Image

# Copy ansuz stock DTB alongside for ABM entry
cp "/home/work/ansuz tree backup/device/volla/ansuz-kernel/dtb/mt6878.dtb" out/dtb.dtb

# Pure gzip -n -9 Image (10-byte header, NO appended DTB, matches rom0/zImage!)
gzip -n -9 -c out/Image > out/zImage

# Empty gzipped cpio ramdisk for ABM compatibility
(cd out && rm -rf rd && mkdir rd && cd rd && find . | cpio -o -H newc --quiet | gzip -9 > ../initrd.cpio.gz)

cat > out/ios-diag.conf << 'EOF'
dtb ios-diag/dtb.dtb
xtype UT
xpart 2:3
linux ios-diag/zImage
options bootopt=64S3,32N2,64N2
logo rom0/logo.bin
xupdate 
title iOS-Ansuz Diag
initrd ios-diag/initrd.cpio.gz
EOF

ls -lh out/Image out/zImage out/initrd.cpio.gz out/dtb.dtb out/ios-diag.conf
