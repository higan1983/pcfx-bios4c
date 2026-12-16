#!/usr/bin/env python3
"""make_cd.py: build a bootable PC-FX disc image (OUTNAME.bin + OUTNAME.cue)
from a PC-FX program that loads and starts at 0x8000.

    python make_cd.py PROGRAM.bin OUTNAME [--title TITLE] [--ipl FILE]

Layout (the same as pcfx-cdlink from pcfxtools):
  sector 0   "PC-FX:Hu_CD-ROM " followed by a 0x7F0-byte boot block
  sector 1   program header: title, load sector 2 .. to 0x8000, start at 0x8000
  sector 2.. the program, padded to at least 4 seconds of 2048-byte sectors

The PC-FX BIOS only starts a disc whose sector 0 holds a proper boot block;
with a zero-filled one it says the disc is not a PC-FX CD-ROM.  The boot
block is not included here; give it with one of:

    --ipl boot.h          (pcfx-cdlink's boot.h from pcfxtools, or a 0x7F0-byte binary file)
    --ipl-from GAME.cue   (from a PC-FX game disc image: .cue / .bin / .img, 2048- or 2352-byte sectors)
"""
import argparse, os, re, struct, sys

LOAD = 0x8000
IPL_SIZE = 0x7F0


def read_ipl(path):
    data = open(path, 'rb').read()
    if path.lower().endswith('.h'):
        text = data.decode('latin-1')
        body = text[text.index('{') + 1:text.rindex('}')]
        data = bytes(int(v, 0) for v in re.findall(r'0[xX][0-9a-fA-F]+|\d+', body))
    if len(data) != IPL_SIZE:
        sys.exit(f'{path}: boot block must be {IPL_SIZE:#x} bytes, got {len(data):#x}')
    return data


SIG = b'PC-FX:Hu_CD-ROM '


def ipl_from_disc(path):
    """The boot block following the 'PC-FX:Hu_CD-ROM ' signature in a game disc image."""
    if path.lower().endswith('.cue'):
        cue = open(path, 'rb').read().decode('latin-1')
        m = re.search(r'FILE\s+"([^"]+)"', cue) or re.search(r'FILE\s+(\S+)', cue)
        if not m:
            sys.exit(f'{path}: no FILE line')
        path = os.path.join(os.path.dirname(os.path.abspath(path)), m.group(1))
    with open(path, 'rb') as f:
        head = f.read(2352 * 64)
    i = head.find(SIG)
    if i < 0:
        sys.exit(f'{path}: no PC-FX boot sector found (is it a PC-FX game disc?)')
    ipl = head[i + len(SIG):i + len(SIG) + IPL_SIZE]
    if len(ipl) != IPL_SIZE or not any(ipl):
        sys.exit(f'{path}: boot block is incomplete or empty')
    return ipl


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('program')
    ap.add_argument('outname')
    ap.add_argument('--title', default='PC-FX PROGRAM')
    g = ap.add_mutually_exclusive_group()
    g.add_argument('--ipl-from', metavar='IMAGE', help='take the boot block from a PC-FX game disc image (.cue/.bin/.img)')
    g.add_argument('--ipl', metavar='FILE', help='0x7F0-byte boot block (binary, or pcfx-cdlink boot.h)')
    a = ap.parse_args()

    prog = open(a.program, 'rb').read()
    blocks = (len(prog) + 2047) // 2048
    if LOAD + blocks * 2048 + 2048 > 2 * 1024 * 1024:
        sys.exit('program too large')
    if a.ipl_from:
        ipl = ipl_from_disc(a.ipl_from)
    elif a.ipl:
        ipl = read_ipl(a.ipl)
    else:
        ipl = bytes(IPL_SIZE)
        print('warning: no boot block given (--ipl-from / --ipl); the PC-FX will not start this disc',
              file=sys.stderr)

    name = os.path.splitext(os.path.basename(a.program))[0].encode('ascii', 'replace')
    hdr = bytearray(b'PC-FX:Hu_CD-ROM ' + ipl)                   # sector 0
    hdr += a.title.encode('ascii')[:0x1F].ljust(0x20, b'\0')      # sector 1
    hdr += struct.pack('<IIII', 2, blocks, LOAD, LOAD)
    hdr += b'FX\0\0' + name[:59].ljust(60, b'\0')
    hdr += struct.pack('<IHH', 0, 0x0100, 1) + b'20261216'
    hdr += bytes(0x380) + bytes(0x400)
    assert len(hdr) == 0x1000, hex(len(hdr))

    img = bytes(hdr) + prog
    img += bytes((-len(img)) % 2048)
    img += bytes(max(0, 2048 * 75 * 4 - len(img)))
    with open(a.outname + '.bin', 'wb') as f:
        f.write(img)
    with open(a.outname + '.cue', 'w', newline='\r\n') as f:
        f.write(f'FILE "{os.path.basename(a.outname)}.bin" BINARY\n'
                '  TRACK 01 MODE1/2048\n    INDEX 01 00:00:00\n')
    print(f'{a.outname}.bin: {len(img)} bytes ({blocks} program sectors)')


if __name__ == '__main__':
    main()
