#!/usr/bin/env python3
"""bios4c_decode.py: rebuild the PC-FX BIOS from a video of the bios4c screen.

    pip install opencv-python numpy
    python bios4c_decode.py VIDEO... [-o pcfx_bios.bin] [-j WORKERS]

The video is read by half the CPU cores at once, at low priority (-j to choose
how many).  Film at
1080p (4K only makes reading slower); 30 or 60 fps both work.

Several videos can be given (more films of the same run fill in missing
screens; the state is also kept in bios4c_state.json between runs).  Every
screen is Reed-Solomon protected and carries a CRC32 of its data, and the
summary screen the CRC32 of the whole ROM, so a finished file is checked end
to end.

The screen code (PC-FX 256x240; cells 2 bits each: 0 black, 1 white, 2 red, 3 cyan):
    white ring  x 8..248,  y 12..228, 4 px thick
    cell grid   x 16..240, y 20..220 (100 rows of 2 px)
                standard mode: 112 cells of 2 px; wide mode (composite video): 56 cells of 4 px
      row 0, 99   calibration: colour (col + row) % 4
      rows 1..98  data: 4 cells per byte, high bits left
Reed-Solomon codewords RS(249,217) (GF(256) 0x11D, as QR), byte-interleaved
(codeword j, byte p -> p*NB+j); NB = 11 (standard) or 5 (wide).  Message: "C4"
u16 index, u16 count, u16 length, u32 crc32, data.  The mode is found from the
video by itself.
"""
import argparse, json, os, struct, sys, zlib

import numpy as np
import cv2


W, H = 256, 240
DETECT_W = 1280                    # width the ring is searched at
GX, GY, GR = 16, 20, 100
RING = (8, 12, 248, 228)
N, K = 249, 217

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


def encode(msg, L=None):
    """msg: L.MSG bytes -> HxW palette-index image."""
    L = L or STD
    GC, NB, RAW, CW = L.GC, L.NB, L.RAW, L.CW
    assert len(msg) == L.MSG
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


# --- decoding a camera frame (BGR) ---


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
    sc = 1.0
    if bgr.shape[1] > DETECT_W:                 # find the ring on a smaller copy (much faster)
        sc = DETECT_W / bgr.shape[1]
        bgr = cv2.resize(bgr, None, fx=sc, fy=sc, interpolation=cv2.INTER_LINEAR)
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
    dst = np.vstack([best[1], best[2]]) / sc
    Hm, _ = cv2.findHomography(src, dst, 0)
    return Hm


def sample_cells(L, bgr, Hm):
    """Mean colour (RGB) of each cell: GR x L.GC x 3."""
    # warp the grid area to a clean 4x-per-pixel image, then average each cell's middle
    S, mx, my = L.SAMPLE                         # scale, and the margins left out of each cell
    T = np.array([[1 / S, 0, GX], [0, 1 / S, GY], [0, 0, 1]], np.float64)
    M = Hm @ T
    cw, ch = L.CW * S, 2 * S
    w, h = L.GC * cw, GR * ch
    warped = cv2.warpPerspective(bgr, M, (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
    w32 = warped.astype(np.float32)
    a = 0
    for dy in range(my, ch - my):                # each cell's middle part
        for dx in range(mx, cw - mx):
            a = a + w32[dy::ch, dx::cw]
    a = a / ((ch - 2 * my) * (cw - 2 * mx))
    return a[..., ::-1].astype(np.float32)          # RGB


def _calib_tables(GC):
    """For each calibration row and colour k: per column, the 4 nearest columns of colour k."""
    t = {}
    for r in (0, GR - 1):
        for k in range(4):
            idx = np.array([c for c in range(GC) if calib_cell(r, c) == k])
            t[r, k] = np.array([idx[np.argsort(np.abs(idx - c), kind='stable')[:4]] for c in range(GC)])
    return t


_TW = (np.arange(GR, dtype=np.float32) / (GR - 1))[:, None, None, None]


class Layout:
    """Cell grid of one screen-code mode.  standard: 2x2-pixel cells, 112 x 100;
    wide (for composite video): 4x2-pixel cells, 56 x 100."""

    def __init__(self, name, cw, sample):
        self.name, self.CW, self.SAMPLE = name, cw, sample
        self.GC = 224 // cw
        self.RAW = self.GC // 4 * (GR - 2)
        self.NB = self.RAW // N
        self.MSG = self.NB * K
        self.CT = _calib_tables(self.GC)
        self.IL = (np.arange(N)[None, :] * self.NB + np.arange(self.NB)[:, None])   # codeword j, byte p -> stream index


STD = Layout('standard', 2, (3, 1, 1))     # 2387-byte messages
WIDE = Layout('wide', 4, (4, 3, 2))        # 1085-byte messages
LAYOUTS = (STD, WIDE)


def classify(L, cols):
    """Nearest of the four colours, from the calibration rows (top/bottom, blended by row)."""
    _CT = L.CT
    refs = [np.stack([cols[r][_CT[r, k]].mean(1) for k in range(4)], 1) for r in (0, GR - 1)]   # GC x 4 x 3
    ref = refs[0][None] * (1 - _TW) + refs[1][None] * _TW                                       # GR x GC x 4 x 3
    d = ((cols[:, :, None, :] - ref) ** 2).sum(-1)
    return d.argmin(-1).astype(np.uint8)


def cells_to_stream(cells):
    q = cells[1:GR - 1].reshape(-1, 4).astype(np.uint8)
    return (q[:, 0] << 6) | (q[:, 1] << 4) | (q[:, 2] << 2) | q[:, 3]


def cells_to_codewords(L, cells):
    cw = cells_to_stream(cells)[L.IL]
    return [bytes(r) for r in cw]


def quick_message(L, cells):
    """The message if it is already error-free (CRC checks), without Reed-Solomon."""
    m = cells_to_stream(cells)[L.IL][:, :K].reshape(-1).tobytes()
    if m[:2] != b'C4':
        return None
    idx, cnt, n, crc = struct.unpack_from('<HHHI', m, 2)
    if n > L.MSG - 12 or zlib.crc32(m[12:12 + n]) & 0xFFFFFFFF != crc:
        return None
    return m


def _header(L, cells):
    h = cells_to_stream(cells)[L.IL[0, :6]].tobytes()
    if h[:2] != b'C4':
        return None
    return h[2] | (h[3] << 8), h[4] | (h[5] << 8)


_LOG = np.array(_log, np.int32)
_EXP = np.array(_exp + _exp, np.int32)
_SYN_E = (np.arange(N - K)[:, None] * (N - 1 - np.arange(N))[None, :]) % 255     # root i, byte k


def _syndromes(cw):
    """NB x N codewords -> NB x (N-K) syndromes S_i = c(a^i)."""
    nz = cw != 0
    lg = _LOG[cw]
    terms = np.where(nz[:, None, :], _EXP[(lg[:, None, :] + _SYN_E[None]) % 255], 0)
    return np.bitwise_xor.reduce(terms, axis=2)


def _clean_rows(cw):
    """Which codewords (rows of an NB x N array) have no errors."""
    return ~_syndromes(cw).any(1)


_CHIEN = (-(np.arange(N)[:, None] * np.arange(N - K + 1)[None, :])) % 255    # power p, coefficient i


def rs_correct(cw, syn):
    """Correct one codeword (np.uint8[N]) from its syndromes; -> K data bytes or None."""
    S = [int(v) for v in syn]
    C, B, L, m, bb = [1], [1], 0, 1, 1
    for n in range(N - K):                           # Berlekamp-Massey
        d = S[n]
        for i in range(1, L + 1):
            if i < len(C) and C[i] and S[n - i]:
                d ^= _exp[_log[C[i]] + _log[S[n - i]]]
        if d == 0:
            m += 1
            continue
        coef = _exp[(_log[d] - _log[bb]) % 255]
        T = C[:]
        need = len(B) + m
        if len(C) < need:
            C += [0] * (need - len(C))
        for i, v in enumerate(B):
            if v:
                C[i + m] ^= _exp[_log[v] + _log[coef]]
        if 2 * L <= n:
            L, B, bb, m = n + 1 - L, T, d, 1
        else:
            m += 1
    while len(C) > 1 and C[-1] == 0:
        C.pop()
    if len(C) - 1 != L or L == 0 or 2 * L > N - K:
        return None
    sig = np.array(C, np.int32)
    # Chien search: sigma(a^-p) == 0 -> error at power p (byte N-1-p)
    lgs = np.where(sig > 0, _LOG[sig], 0)
    terms = np.where(sig[None, :] > 0, _EXP[(lgs[None, :] + _CHIEN[:, :len(C)]) % 255], 0)
    ps = np.nonzero(np.bitwise_xor.reduce(terms, axis=1) == 0)[0]
    if len(ps) != L:
        return None
    # Forney (first consecutive root a^0): e = X * Omega(X^-1) / sigma'(X^-1)
    om = [0] * (N - K)
    for i, ci in enumerate(C):
        if ci:
            for j in range(N - K - i):
                if S[j]:
                    om[i + j] ^= _exp[_log[ci] + _log[S[j]]]
    out = cw.copy()
    for p in ps:
        p = int(p)
        xi = (-p) % 255                              # log of X^-1
        o = 0
        for i, v in enumerate(om):
            if v:
                o ^= _exp[(_log[v] + xi * i) % 255]
        dv = 0
        for i in range(1, len(C), 2):
            if C[i]:
                dv ^= _exp[(_log[C[i]] + xi * (i - 1)) % 255]
        if dv == 0:
            return None
        if o:
            e = _exp[(p + _log[o] - _log[dv]) % 255]
            out[N - 1 - p] ^= e
    if _syndromes(out[None]).any():
        return None
    return out[:K].tobytes()


def _full_decode(L, cols, cells):
    """Reed-Solomon per codeword, undoing some blur (cell-grid unsharp mask) at a few
    strengths; each codeword takes the first strength at which it decodes."""
    pad = np.pad(cols, ((1, 1), (1, 1), (0, 0)), mode='edge')
    nb = (pad[:-2, 1:-1] + pad[2:, 1:-1] + pad[1:-1, :-2] + pad[1:-1, 2:]) / 4
    got = [None] * L.NB
    for beta in (0.0, 0.5, 1.0, 1.6):
        c = cells if beta == 0.0 else classify(L, cols + beta * (cols - nb))
        cw = cells_to_stream(c)[L.IL]
        syn = _syndromes(cw)
        for j in range(L.NB):
            if got[j] is not None:
                continue
            if not syn[j].any():
                got[j] = cw[j, :K].tobytes()
            else:
                got[j] = rs_correct(cw[j], syn[j])
        if all(g is not None for g in got):
            return b''.join(got)
    return None


class Reader:
    """Decodes frames; remembers the camera geometry between frames (the camera rarely moves)."""

    def __init__(self, have=lambda i, c: False):
        self.Hm = None
        self.L = None                                    # the screen-code mode, once known
        self.have = have

    def _cells1(self, L, bgr, Hm):
        cols = sample_cells(L, bgr, Hm)
        cells = classify(L, cols)
        hd = _header(L, cells)
        if hd is None:                                   # blurred: sharpen a little and look again
            pad = np.pad(cols, ((1, 1), (1, 1), (0, 0)), mode='edge')
            nb = (pad[:-2, 1:-1] + pad[2:, 1:-1] + pad[1:-1, :-2] + pad[1:-1, 2:]) / 4
            hd = _header(L, classify(L, cols + 1.0 * (cols - nb)))
        return cols, cells, hd

    def _cells(self, bgr, Hm):
        """Sample with the known mode, or find the mode (standard or wide) whose header reads.
        -> (layout, cols, cells, header or None)"""
        tried = []
        for L in ((self.L,) if self.L else LAYOUTS):
            cols, cells, hd = self._cells1(L, bgr, Hm)
            if hd is not None:
                self.L = L
                return L, cols, cells, hd
            tried.append((L, cols, cells))
        return tried[0] + (None,) if len(tried) == 1 else (None, tried, None, None)

    def read(self, bgr):
        """-> ('skip', idx, cnt) | ('msg', message) | None"""
        if bgr.shape[1] < 800:
            bgr = cv2.resize(bgr, None, fx=4, fy=4, interpolation=cv2.INTER_NEAREST)
        hd = None
        fresh = self.Hm is None
        if self.Hm is not None:
            L, cols, cells, hd = self._cells(bgr, self.Hm)
        if hd is None and not fresh:                     # the camera moved (or the mode changed)
            self.Hm = None; self.L = None
            return self.read(bgr)
        if hd is None:                                   # first frame
            Hm = find_homography(bgr)
            if Hm is None:
                return None
            self.Hm = Hm
            L, cols, cells, hd = self._cells(bgr, Hm)
        if L is None:                                    # header unreadable and the mode unknown:
            for L1, cols1, cells1 in cols:               # try full correction in each mode
                m = _full_decode(L1, cols1, cells1)
                if m is not None and m[:2] == b'C4':
                    self.L = L1
                    return ('msg', m)
            return None
        if hd is not None and self.have(*hd) and not _syndromes(cells_to_stream(cells)[L.IL[:1]]).any():
            return ('skip',) + hd                        # already have it (its first codeword is error-free): skip the slow part
        m = quick_message(L, cells)                      # clean frame: no correction needed
        if m is None:
            m = _full_decode(L, cols, cells)
        if (m is None or m[:2] != b'C4') and not fresh:
            self.Hm = None; self.L = None                # maybe the camera moved a little: look again
            return self.read(bgr)
        if m is None or m[:2] != b'C4':
            return None
        return ('msg', m)


def decode_frame(bgr):
    """-> message bytes or None."""
    r = Reader().read(bgr)
    return r[1] if r and r[0] == 'msg' else None


def peek_index(bgr):
    """The screen number, read without error correction (None if unsure)."""
    if bgr.shape[1] < 800:
        bgr = cv2.resize(bgr, None, fx=4, fy=4, interpolation=cv2.INTER_NEAREST)
    Hm = find_homography(bgr)
    if Hm is None:
        return None
    for L in LAYOUTS:
        hd = _header(L, classify(L, sample_cells(L, bgr, Hm)))
        if hd is not None:
            return hd
    return None


def _frames(path, step, start=0, stop=None):
    ext = os.path.splitext(path)[1].lower()
    if ext in ('.png', '.jpg', '.jpeg', '.bmp', '.ppm', '.webp', '.tif', '.tiff'):
        if start == 0:
            img = cv2.imread(path)
            if img is not None:
                yield img
        return
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        print(f'cannot open {path}', file=sys.stderr)
        return
    if start:
        cap.set(cv2.CAP_PROP_POS_FRAMES, start)
    n = start
    while stop is None or n < stop:
        if (n - start) % step:
            if not cap.grab():
                break
        else:
            ok, img = cap.read()
            if not ok:
                break
            yield img
        n += 1
    cap.release()


frames = _frames


def _parse(m):
    idx, cnt, n, crc = struct.unpack_from('<HHHI', m, 2)
    data = m[12:12 + n]
    if len(data) != n or zlib.crc32(data) & 0xFFFFFFFF != crc:
        return None
    return idx, cnt, data


def _be_nice():
    """Run in the background: low priority, one OpenCV thread per process."""
    try:
        cv2.setNumThreads(1)
    except Exception:
        pass
    try:
        if os.name == 'nt':
            import ctypes
            k = ctypes.windll.kernel32
            k.SetPriorityClass(k.GetCurrentProcess(), 0x4000)       # BELOW_NORMAL_PRIORITY_CLASS
        else:
            os.nice(10)
    except Exception:
        pass


def _work(job):
    """One piece of one video -> (frames read, {(cnt, idx): data})."""
    path, start, stop, step, known = job
    known = set(known)
    found = {}
    rd = Reader(lambda i, c: (c, i) in known)
    nf = 0
    for img in _frames(path, step, start, stop):
        nf += 1
        r = rd.read(img)
        if not r or r[0] != 'msg':
            continue
        p = _parse(r[1])
        if p is None:
            continue
        idx, cnt, data = p
        found[cnt, idx] = data
        known.add((cnt, idx))
    return path, nf, found


def _jobs(path, step, known, piece):
    ext = os.path.splitext(path)[1].lower()
    n = 0
    if ext not in ('.png', '.jpg', '.jpeg', '.bmp', '.ppm', '.webp', '.tif', '.tiff'):
        cap = cv2.VideoCapture(path)
        if not cap.isOpened():
            print(f'cannot open {path}', file=sys.stderr)
            return []
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        cap.release()
    if n <= piece:
        return [(path, 0, None, step, known)]
    starts = list(range(0, n, piece))
    return [(path, s, (s + piece + 10 if k < len(starts) - 1 else None), step, known)   # small overlap: seeking
            for k, s in enumerate(starts)]                                               # may land a little late


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('inputs', nargs='+')
    ap.add_argument('-o', '--output', default='pcfx_bios.bin')
    ap.add_argument('--state', default='bios4c_state.json')
    ap.add_argument('--step', type=int, default=1, help='use every Nth video frame (1 = all)')
    ap.add_argument('-j', '--jobs', type=int, default=0, help='worker processes (0 = half the CPU cores)')
    a = ap.parse_args()

    chunks, count, summary = {}, None, None
    if os.path.exists(a.state):
        try:
            st = json.load(open(a.state))
            chunks = {int(k): bytes.fromhex(v) for k, v in st['chunks'].items()}
            count, summary = st.get('count'), (tuple(st['summary']) if st.get('summary') else None)
            print(f'resumed: {len(chunks)} screens from {a.state}')
        except (ValueError, KeyError):
            pass

    known = [(count, i) for i in chunks] + ([(count, count)] if summary else [])
    jobs = []
    for path in a.inputs:
        jobs += _jobs(path, a.step, known, 300)
    nj = a.jobs or max(1, (os.cpu_count() or 2) // 2)       # leave room for other programs
    nj = max(1, min(nj, len(jobs)))
    print(f'{len(jobs)} pieces, {nj} worker(s)', flush=True)

    def merge(found):
        nonlocal chunks, count, summary
        for (cnt, idx), data in sorted(found.items()):
            if count is not None and cnt != count:       # a different run (other ROM): start over
                if any(c == count for c, _ in found):    # this piece also has the old run: keep the old
                    continue
                print(f'  new run ({cnt} screens, was {count}): starting over')
                chunks, summary = {}, None
            count = cnt
            if idx == cnt:
                summary = struct.unpack_from('<IIIIBBII', data, 0) if len(data) >= 26 else struct.unpack_from('<IIIIB', data, 0)
            else:
                chunks[idx] = data

    import time
    t0 = time.time()
    done = 0
    _be_nice()
    if nj == 1:
        results = map(_work, jobs)
        pool = None
    else:
        import multiprocessing as mp
        pool = mp.Pool(nj, initializer=_be_nice)
        results = pool.imap_unordered(_work, jobs)
    total = 0
    for path, nf, found in results:
        done += 1
        total += nf
        merge(found)
        print(f'  {done}/{len(jobs)} pieces, {total} frames, screens {len(chunks)}/{count or "?"}'
              f'{" +summary" if summary else ""}  ({time.time() - t0:.0f} s)', flush=True)
    if pool:
        pool.close(); pool.join()

    json.dump({'count': count, 'summary': list(summary) if summary else None,
               'chunks': {str(k): v.hex() for k, v in chunks.items()}}, open(a.state, 'w'))
    if count is None:
        print('no screens found'); return 1
    missing = [i for i in range(count) if i not in chunks]
    if missing:
        print(f'missing {len(missing)} of {count} screens, e.g. {missing[:20]}')
        print('film another pass (or pause on these numbers) and run again with the new video')
        return 1
    if not summary:
        print('the summary screen (shown after the last number, marked CRC) was not read yet: film a little more')
        return 1
    rom_size, rom_crc, stream_len, stream_crc, packed = summary[:5]
    stream = b''.join(chunks[i] for i in range(count))[:stream_len]
    if len(stream) != stream_len or zlib.crc32(stream) & 0xFFFFFFFF != stream_crc:
        print('stream check failed'); return 1
    rom = zlib.decompress(stream, -15) if packed == 2 else stream
    crc = zlib.crc32(rom) & 0xFFFFFFFF
    ok = len(rom) == rom_size and crc == rom_crc
    print(f'ROM: {len(rom)} bytes, CRC32 {crc:08X} ({count} screens, {"compressed" if packed else "stored"}) -> {"MATCH" if ok else "MISMATCH"}')
    if not ok:
        return 1
    open(a.output, 'wb').write(rom)
    print(f'wrote {a.output}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
