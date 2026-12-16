"""c4fmt.py: the 4-colour screen code (PC-FX 256x240) -- layout, a reference
encoder (for tests), and the decoder used by bios4c_decode.py.

Screen (pixels; cells are 2x2 pixels, 2 bits each: 0 black, 1 white, 2 red, 3 cyan):
    white ring  x 8..248,  y 12..228, 4 px thick (outer edge 8/248, 12/228)
    black gap   4 px
    cell grid   x 16..240 (112 cells), y 20..220 (100 rows)
      row 0, 99   calibration: colour (col + row) % 4
      rows 1..98  data: 28 bytes per row, 4 cells per byte, high bits left
Data per frame: 11 Reed-Solomon codewords RS(249,217) (GF(256) 0x11D, as QR),
byte-interleaved (codeword j, byte p -> stream p*11+j), 2739 bytes + 5 zero.
The 2387 message bytes: "C4" u16 index, u16 count, u32 crc32(data), data (2377).
"""
import numpy as np

W, H = 256, 240
GX, GY, GC, GR = 16, 20, 112, 100
RING = (8, 12, 248, 228)
NB, N, K = 11, 249, 217
RAW = GC // 4 * (GR - 2)          # 2744
MSG = NB * K                       # 2387
HDR = 10
DATA = MSG - HDR                   # 2377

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


def encode(msg):
    """msg: MSG bytes -> HxW palette-index image."""
    assert len(msg) == MSG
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
    img[GY:GY + GR * 2, GX:GX + GC * 2] = cells.repeat(2, 0).repeat(2, 1)
    return img


# --- decoding a camera frame (BGR) ---
import cv2


def _order(pts):
    pts = np.array(pts, np.float32).reshape(-1, 2)
    s = pts.sum(1); d = np.diff(pts, axis=1).ravel()
    return np.array([pts[np.argmin(s)], pts[np.argmin(d)], pts[np.argmax(s)], pts[np.argmax(d)]], np.float32)


def _refine(contour, approx):
    """Corners from lines fitted to each side's contour points (sharper than the polygon's vertices)."""
    pts = contour.reshape(-1, 2).astype(np.float32)
    c4 = _order(approx)
    lines = []
    for k in range(4):
        a, b = c4[k], c4[(k + 1) % 4]
        ab = b - a; L = np.linalg.norm(ab)
        if L < 1: return c4
        n = np.array([-ab[1], ab[0]]) / L
        t = ((pts - a) @ ab) / (L * L)
        dist = np.abs((pts - a) @ n)
        sel = pts[(t > 0.1) & (t < 0.9) & (dist < 0.02 * L + 3)]
        if len(sel) < 5: return c4
        vx, vy, x0, y0 = cv2.fitLine(sel, cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
        lines.append((np.array([x0, y0]), np.array([vx, vy])))
    out = []
    for k in range(4):
        (p1, d1), (p2, d2) = lines[k - 1], lines[k]
        A = np.array([d1, -d2]).T
        try: s_ = np.linalg.solve(A, p2 - p1)
        except np.linalg.LinAlgError: return c4
        out.append(p1 + s_[0] * d1)
    return np.array(out, np.float32)


def find_homography(bgr):
    """Screen pixel coords -> image coords, from the white ring (outer and inner edges)."""
    if bgr.shape[1] < 800:                      # a screenshot, not a film: enlarge first
        return None
    g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    g = cv2.GaussianBlur(g, (5, 5), 0)
    _, th = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    cs, hier = cv2.findContours(th, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hier is None:
        return None
    best = None
    for i, c in enumerate(cs):
        if hier[0][i][3] != -1:
            continue                      # outer contours only
        a = cv2.contourArea(c)
        if a < 0.05 * g.size:
            continue
        ap = cv2.approxPolyDP(c, 0.02 * cv2.arcLength(c, True), True)
        if len(ap) != 4:
            continue
        # its largest hole: the ring's inner edge
        ch = hier[0][i][2]; hole = None; ha = 0
        while ch != -1:
            ca = cv2.contourArea(cs[ch])
            if ca > ha: ha, hole = ca, cs[ch]
            ch = hier[0][ch][0]
        if hole is None or ha < 0.6 * a:
            continue
        hp = cv2.approxPolyDP(hole, 0.02 * cv2.arcLength(hole, True), True)
        if len(hp) != 4:
            continue
        if best is None or a > best[0]:
            best = (a, _refine(c, ap), _refine(hole, hp))
    if best is None:
        return None
    x0, y0, x1, y1 = RING
    src = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0 + 4, y0 + 4], [x1 - 4, y0 + 4], [x1 - 4, y1 - 4], [x0 + 4, y1 - 4]], np.float32)
    dst = np.vstack([best[1], best[2]])
    Hm, _ = cv2.findHomography(src, dst, 0)
    return Hm


def sample_cells(bgr, Hm, inset=0.0):
    """Mean colour (RGB) of each cell: GR x GC x 3."""
    # warp the grid area to a clean 4x-per-pixel image, then average each cell's middle
    S = 4
    T = np.array([[1 / S, 0, GX], [0, 1 / S, GY], [0, 0, 1]], np.float64)
    M = Hm @ T
    w, h = GC * 2 * S, GR * 2 * S
    warped = cv2.warpPerspective(bgr, M, (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
    cell = 2 * S
    m = cell // 4
    a = warped.reshape(GR, cell, GC, cell, 3)[:, m:cell - m, :, m:cell - m, :].mean(axis=(1, 3))
    return a[..., ::-1].astype(np.float32)          # RGB


def classify(cols):
    """Nearest of the four colours, from the calibration rows (top/bottom, blended by row)."""
    out = np.zeros((GR, GC), np.uint8)
    refs = []
    for r in (0, GR - 1):
        ref = np.zeros((GC, 4, 3), np.float32)
        for k in range(4):
            idx = np.array([c for c in range(GC) if calib_cell(r, c) == k])
            vals = cols[r, idx]
            # per column: the nearest calibration cells of this colour (smooth across)
            for c in range(GC):
                near = idx[np.argsort(np.abs(idx - c))[:4]]
                ref[c, k] = cols[r, near].mean(0)
        refs.append(ref)
    for r in range(GR):
        t = r / (GR - 1)
        ref = refs[0] * (1 - t) + refs[1] * t            # GC x 4 x 3
        d = ((cols[r][:, None, :] - ref) ** 2).sum(-1)
        out[r] = d.argmin(1)
    return out


def cells_to_codewords(cells):
    stream = bytearray(RAW)
    rows = cells[1:GR - 1]
    for i in range(RAW):
        r, c = i // (GC // 4), (i % (GC // 4)) * 4
        b = 0
        for k in range(4):
            b = (b << 2) | int(rows[r, c + k])
        stream[i] = b
    return [bytes(stream[p * NB + j] for p in range(N)) for j in range(NB)]


_rsc = None


def decode_frame(bgr):
    """-> message bytes (MSG) or None."""
    global _rsc
    if bgr.shape[1] < 800:
        bgr = cv2.resize(bgr, None, fx=4, fy=4, interpolation=cv2.INTER_NEAREST)
    if _rsc is None:
        import reedsolo
        _rsc = reedsolo.RSCodec(N - K, nsize=N)
    Hm = find_homography(bgr)
    if Hm is None:
        return None
    cols = sample_cells(bgr, Hm)
    # blur mixes each cell with its neighbours: undo some of it (cell-grid unsharp
    # mask), trying a few strengths until every codeword decodes
    pad = np.pad(cols, ((1, 1), (1, 1), (0, 0)), mode='edge')
    nb = (pad[:-2, 1:-1] + pad[2:, 1:-1] + pad[1:-1, :-2] + pad[1:-1, 2:]) / 4
    for beta in (0.0, 0.5, 1.0, 1.6):
        cells = classify(cols + beta * (cols - nb))
        out = bytearray()
        try:
            for cw in cells_to_codewords(cells):
                out += _rsc.decode(cw)[0]
        except Exception:
            continue
        return bytes(out)
    return None
