#!/bin/sh
# build.sh: builds bios4c and its bootable disc image into out/
#
# Needs:
#   - the V810 GCC toolchain (v810-gcc, v810-as, v810-ld, v810-objcopy) in PATH
#   - liberis (https://github.com/jbrandwood/liberis) at $LIBERIS (default ../liberis)
#   - python3
# Boot block for the disc images (see tools/make_cd.py), one of:
#   IPL=path/to/pcfxtools/pcfx-cdlink/boot.h
#   IPL_FROM=path/to/your_pcfx_game.cue     (a PC-FX game disc image you own)
set -e
cd "$(dirname "$0")"
L=${LIBERIS:-../liberis}
V=$(dirname "$(dirname "$(command -v v810-gcc)")")
CF="-O2 -std=gnu99 -mv810 -msda=256 -mprolog-function -Wall -I$L/include -Isrc"
IPLOPT=""
[ -n "$IPL" ] && IPLOPT="--ipl $IPL"
[ -n "$IPL_FROM" ] && IPLOPT="--ipl-from $IPL_FROM"

(cd src && python3 gen_str.py)          # bios4c_str.h (Shift-JIS screen texts)

build() {   # build NAME "extra cflags" "disc title"
  O=out/obj_$1; mkdir -p $O
  v810-gcc $CF $2 -c src/c4main.c -o $O/c4main.o
  v810-gcc $CF $2 -c src/c4enc.c -o $O/c4enc.o
  v810-gcc $CF $2 -c src/deflate.c -o $O/deflate.o
  v810-as $L/src/crt0.S -o $O/crt0.o
  for f in king tetsu pad low/pad romfont; do
    v810-as -I$L/include $L/src/$f.S -o $O/$(echo $f | tr / _).o
  done
  v810-ld -T $L/ldscripts/v810.x -L$V/v810/lib -L$V/lib/gcc/v810/4.9.4 \
    $O/crt0.o $O/c4main.o $O/c4enc.o $O/deflate.o $O/king.o $O/tetsu.o $O/pad.o $O/low_pad.o $O/romfont.o \
    -lc -lsim -lgcc -o $O/$1.elf
  v810-objcopy -O binary $O/$1.elf out/$1.bin
  python3 tools/make_cd.py out/$1.bin out/$1_cd --title "$3" $IPLOPT
}

mkdir -p out
build bios4c "" "BIOS4C"
