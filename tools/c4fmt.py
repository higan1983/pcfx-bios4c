"""c4fmt.py: the 4-colour screen code (PC-FX 256x240) -- the layout and a
reference encoder (tools/test_enc.py checks src/c4enc.c against it; the decoder
is decoder/bios4c_decode.py).

Screen (pixels; cells 2 bits each: 0 black, 1 white, 2 red, 3 cyan):
    white ring  x 8..248,  y 12..228, 4 px thick (outer edge 8/248, 12/228)
    black gap   4 px
    cell grid   x 16..240, y 20..220 (100 rows of 2 px)
                standard mode: 112 cells of 2 px per row
                wide mode (for composite video): 56 cells of 4 px per row
      row 0, 99   calibration: colour (col + row) % 4
      rows 1..98  data: 4 cells per byte, high bits left
Reed-Solomon codewords RS(249,217) (GF(256) 0x11D, as QR), byte-interleaved
(codeword j, byte p -> stream p*NB+j), the rest of the rows zero:
    standard: NB = 11, 2744 bytes of rows, message 2387 bytes
    wide:     NB = 5,  1372 bytes of rows, message 1085 bytes
The message: "C4" u16 index, u16 count, u16 length, u32 crc32(data), data.
"""
import numpy as np

W, H = 256, 240
GX, GY, GR = 16, 20, 100
RING = (8, 12, 248, 228)
N, K = 249, 217


def layout(wide=False):
    """-> (cell width, cells per row, codewords, row bytes, message bytes)"""
    cw = 4 if wide else 2
    gc = 224 // cw
    raw = gc // 4 * (GR - 2)
    nb = raw // N
    return cw, gc, nb, raw, nb * K


MSG = layout()[4]                  # 2387
MSG_WIDE = layout(True)[4]         # 1085

PAL_RGB = np.array([[0, 0, 0], [255, 255, 255], [209, 30, 17], [31, 237, 241]], np.float32)

# --- GF(256) / Reed-Solomon (systematic, generator roots a^0..a^31) ---
_exp = [0] * 512; _log = [0] * 256
x = 1
for i in range(255):
    _exp[i] = x; _log[x] = i; x <<= 1
    if x & 0x100: x ^= 0x11D
for i in range(255, 512): _exp[i] = _exp[i - 255]


def _gmul(a, b):
    return 0 if a == 0 or b == 0 else _exp[_log[a] + _log[b]]


def _gen(n):
    g = [1]
    for i in range(n):
        ng = [0] * (len(g) + 1)
        for j, c in enumerate(g):
            ng[j] ^= c
            ng[j + 1] ^= _gmul(c, _exp[i])
        g = ng
    return g          # highest first, g[0] = 1


_G = _gen(N - K)


def rs_encode(msg):
    rem = [0] * (N - K)
    for m in msg:
        f = m ^ rem[0]
        rem = rem[1:] + [0]
        if f:
            for j in range(N - K):
                rem[j] ^= _gmul(_G[j + 1], f)
    return bytes(msg) + bytes(rem)


def calib_cell(r, c):
    return (c + r) % 4


def encode(msg, wide=False):
    """msg: MSG (or MSG_WIDE) bytes -> HxW palette-index image."""
    CW, GC, NB, RAW, M = layout(wide)
    assert len(msg) == M
    cws = [rs_encode(msg[j * K:(j + 1) * K]) for j in range(NB)]
    stream = bytearray(RAW)
    for p in range(N):
        for j in range(NB):
            stream[p * NB + j] = cws[j][p]
    img = np.zeros((H, W), np.uint8)
    x0, y0, x1, y1 = RING
    img[y0:y1, x0:x1] = 1
    img[y0 + 4:y1 - 4, x0 + 4:x1 - 4] = 0
    cells = np.zeros((GR, GC), np.uint8)
    for c in range(GC):
        cells[0, c] = calib_cell(0, c); cells[GR - 1, c] = calib_cell(GR - 1, c)
    for i, b in enumerate(stream):
        r, c = 1 + i // (GC // 4), (i % (GC // 4)) * 4
        for k in range(4):
            cells[r, c + k] = (b >> (6 - 2 * k)) & 3
    img[GY:GY + GR * 2, GX:GX + GC * CW] = cells.repeat(2, 0).repeat(CW, 1)
    return img
