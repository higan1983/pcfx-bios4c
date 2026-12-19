#!/usr/bin/env python3
"""test_enc.py: checks that src/c4enc.c (built for the PC with gcc) draws exactly
what the reference encoder c4fmt.encode does.  Needs gcc and numpy."""
import ctypes, subprocess, sys, os, numpy as np
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here)
import c4fmt as F
import tempfile
so = os.path.join(tempfile.mkdtemp(), 'c4enc.so')
subprocess.check_call(['gcc', '-O2', '-shared', '-fPIC', '-o', so, os.path.join(here, '..', 'src', 'c4enc.c')])
lib = ctypes.CDLL(so)
rng = np.random.default_rng(9)
for t in range(10):
    wide = t % 2
    msg = bytes(rng.integers(0, 256, F.MSG_WIDE if wide else F.MSG, dtype=np.uint8))
    fb = (ctypes.c_uint16 * (240 * 32))()
    lib.c4_render(msg, fb, wide)
    w = np.frombuffer(bytes(fb), dtype=np.uint16).reshape(240, 32)
    px = np.zeros((240, 256), np.uint8)
    for k in range(8):
        px[:, k::8] = (w >> (14 - 2 * k)) & 3
    ref = F.encode(msg, bool(wide))
    assert (px == ref).all(), (t, np.argwhere(px != ref)[:5])
print('ok: c4enc.c == c4fmt.encode (standard and wide)')
