/* deflate.c: a small raw-DEFLATE compressor (RFC 1951) for the PC-FX side.
   The PC undoes it with zlib (bios4c_decode.py: zlib.decompress(s, -15)).

   LZ77 over a 32 KiB window with hash chains and one-step lazy matching,
   then dynamic Huffman blocks (length-limited codes built the JPEG way:
   Huffman lengths, then counts squeezed to the limit). */
#include "deflate.h"

#define WSIZE 32768u
#define HBITS 15
#define HSIZE (1u << HBITS)
#define MINM 3
#define MAXM 258
#define BLOCK_SYMS 16384               /* tokens per Huffman block */

static unsigned long head[HSIZE];      /* position + 1 of the newest string per hash */
static unsigned long prevp[WSIZE];     /* chain: previous position + 1, by pos % WSIZE */
static int chain_max = 24;

/* tokens of the block being built: literal (dist 0) or match */
static unsigned short tlen[BLOCK_SYMS];    /* literal byte, or match length */
static unsigned short tdist[BLOCK_SYMS];   /* 0 = literal */
static int ntok;

static unsigned char* outp;
static unsigned long obits, onb;       /* pending bits, count */

static void putbits(unsigned long v, int n) {
    obits |= v << onb; onb += n;
    while (onb >= 8) { *outp++ = (unsigned char)obits; obits >>= 8; onb -= 8; }
}

/* length / distance code tables */
static const unsigned short len_base[29] = {3,4,5,6,7,8,9,10,11,13,15,17,19,23,27,31,35,43,51,59,67,83,99,115,131,163,195,227,258};
static const unsigned char len_extra[29] = {0,0,0,0,0,0,0,0,1,1,1,1,2,2,2,2,3,3,3,3,4,4,4,4,5,5,5,5,0};
static const unsigned short dist_base[30] = {1,2,3,4,5,7,9,13,17,25,33,49,65,97,129,193,257,385,513,769,1025,1537,2049,3073,4097,6145,8193,12289,16385,24577};
static const unsigned char dist_extra[30] = {0,0,0,0,1,1,2,2,3,3,4,4,5,5,6,6,7,7,8,8,9,9,10,10,11,11,12,12,13,13};
static unsigned char len_code[MAXM + 1];

static int dist_code(unsigned d) {
    int c = 0;
    while (c < 29 && dist_base[c + 1] <= d) ++c;
    return c;
}

/* Huffman code lengths for n symbols, limited to maxbits */
static void build_lengths(const unsigned long* freq, int n, int maxbits, unsigned char* len) {
    static int sym[288], parent[2 * 288];
    static unsigned long w[2 * 288];
    int m = 0;
    for (int i = 0; i < n; ++i) { len[i] = 0; if (freq[i]) sym[m++] = i; }
    if (m == 0) return;
    if (m == 1) { len[sym[0]] = 1; return; }
    /* plain Huffman by repeated minimum search (n <= 288) */
    int nodes = m;
    static unsigned char alive[2 * 288];
    for (int i = 0; i < m; ++i) { w[i] = freq[sym[i]]; alive[i] = 1; parent[i] = -1; }
    for (int k = 0; k < m - 1; ++k) {
        int a = -1, b = -1;
        for (int i = 0; i < nodes; ++i) if (alive[i]) {
            if (a < 0 || w[i] < w[a]) { b = a; a = i; } else if (b < 0 || w[i] < w[b]) b = i;
        }
        alive[a] = alive[b] = 0;
        w[nodes] = w[a] + w[b]; alive[nodes] = 1; parent[nodes] = -1;
        parent[a] = parent[b] = nodes; ++nodes;
    }
    int count[64];
    for (int i = 0; i < 64; ++i) count[i] = 0;
    for (int i = 0; i < m; ++i) {
        int d = 0;
        for (int j = i; parent[j] >= 0; j = parent[j]) ++d;
        ++count[d];
    }
    /* squeeze to maxbits (JPEG Annex K.3 style) */
    for (int i = 63; i > maxbits; --i)
        while (count[i] > 0) {
            int j = i - 2;
            while (count[j] == 0) --j;
            count[i] -= 2; ++count[i - 1]; count[j + 1] += 2; --count[j];
        }
    /* most frequent symbols get the shortest lengths */
    static int order[288];
    for (int i = 0; i < m; ++i) order[i] = i;
    for (int i = 1; i < m; ++i) {             /* insertion sort, frequency descending */
        int t = order[i], j = i - 1;
        while (j >= 0 && freq[sym[order[j]]] < freq[sym[t]]) { order[j + 1] = order[j]; --j; }
        order[j + 1] = t;
    }
    int k = 0;
    for (int l = 1; l <= maxbits; ++l)
        for (int c = 0; c < count[l]; ++c) len[sym[order[k++]]] = (unsigned char)l;
}

/* canonical codes, bit-reversed for LSB-first output */
static void build_codes(const unsigned char* len, int n, unsigned short* code) {
    int bl[16], next[16];
    for (int i = 0; i < 16; ++i) bl[i] = 0;
    for (int i = 0; i < n; ++i) ++bl[len[i]];
    bl[0] = 0;
    int c = 0;
    for (int b = 1; b < 16; ++b) { c = (c + bl[b - 1]) << 1; next[b] = c; }
    for (int i = 0; i < n; ++i) {
        int l = len[i];
        if (!l) { code[i] = 0; continue; }
        unsigned v = (unsigned)next[l]++, r = 0;
        for (int b = 0; b < l; ++b) { r = (r << 1) | (v & 1); v >>= 1; }
        code[i] = (unsigned short)r;
    }
}

static void flush_block(int last) {
    static unsigned long lf[286], df[30], cf[19];
    static unsigned char ll[286], dl[30], cl[19], lens[286 + 30];
    static unsigned short lc[286], dc[30], cc[19];
    for (int i = 0; i < 286; ++i) lf[i] = 0;
    for (int i = 0; i < 30; ++i) df[i] = 0;
    for (int t = 0; t < ntok; ++t) {
        if (!tdist[t]) ++lf[tlen[t]];
        else { ++lf[257 + len_code[tlen[t]]]; ++df[dist_code(tdist[t])]; }
    }
    lf[256] = 1;
    build_lengths(lf, 286, 15, ll);
    build_lengths(df, 30, 15, dl);
    int hl = 286; while (hl > 257 && !ll[hl - 1]) --hl;
    int hd = 30; while (hd > 1 && !dl[hd - 1]) --hd;
    if (!dl[0] && hd == 1) dl[0] = 1;          /* at least one distance code */
    for (int i = 0; i < hl; ++i) lens[i] = ll[i];
    for (int i = 0; i < hd; ++i) lens[hl + i] = dl[i];
    /* run-length the code lengths (16: repeat prev 3-6, 17: zeros 3-10, 18: zeros 11-138) */
    static unsigned char rs[286 + 30], rx[286 + 30];
    int nr = 0, total = hl + hd;
    for (int i = 0; i < 19; ++i) cf[i] = 0;
    for (int i = 0; i < total;) {
        int v = lens[i], run = 1;
        while (i + run < total && lens[i + run] == v) ++run;
        if (v == 0 && run >= 3) {
            int r = run > 138 ? 138 : run;
            if (r >= 11) { rs[nr] = 18; rx[nr++] = (unsigned char)(r - 11); }
            else { rs[nr] = 17; rx[nr++] = (unsigned char)(r - 3); }
            ++cf[rs[nr - 1]]; i += r;
        } else if (v != 0 && run >= 4) {
            rs[nr] = (unsigned char)v; rx[nr++] = 0; ++cf[v];
            int r = run - 1 > 6 ? 6 : run - 1;
            rs[nr] = 16; rx[nr++] = (unsigned char)(r - 3); ++cf[16];
            i += 1 + r;
        } else {
            rs[nr] = (unsigned char)v; rx[nr++] = 0; ++cf[v]; ++i;
        }
    }
    build_lengths(cf, 19, 7, cl);
    static const unsigned char ord[19] = {16,17,18,0,8,7,9,6,10,5,11,4,12,3,13,2,14,1,15};
    int hc = 19; while (hc > 4 && !cl[ord[hc - 1]]) --hc;
    build_codes(ll, 286, lc); build_codes(dl, 30, dc); build_codes(cl, 19, cc);
    putbits(last ? 1 : 0, 1); putbits(2, 2);   /* dynamic Huffman */
    putbits(hl - 257, 5); putbits(hd - 1, 5); putbits(hc - 4, 4);
    for (int i = 0; i < hc; ++i) putbits(cl[ord[i]], 3);
    for (int i = 0; i < nr; ++i) {
        putbits(cc[rs[i]], cl[rs[i]]);
        if (rs[i] == 16) putbits(rx[i], 2);
        else if (rs[i] == 17) putbits(rx[i], 3);
        else if (rs[i] == 18) putbits(rx[i], 7);
    }
    for (int t = 0; t < ntok; ++t) {
        if (!tdist[t]) { putbits(lc[tlen[t]], ll[tlen[t]]); continue; }
        int l = tlen[t], c = len_code[l];
        putbits(lc[257 + c], ll[257 + c]);
        if (len_extra[c]) putbits(l - len_base[c], len_extra[c]);
        int d = tdist[t], e = dist_code(d);
        putbits(dc[e], dl[e]);
        if (dist_extra[e]) putbits(d - dist_base[e], dist_extra[e]);
    }
    putbits(lc[256], ll[256]);
    ntok = 0;
}

static unsigned hash3(const volatile unsigned char* p) {
    return ((p[0] << 10) ^ (p[1] << 5) ^ p[2]) & (HSIZE - 1);
}

static const volatile unsigned char* src;
static unsigned long srcn;

static void insert(unsigned long i) {
    if (i + MINM > srcn) return;
    unsigned h = hash3(src + i);
    prevp[i & (WSIZE - 1)] = head[h];
    head[h] = i + 1;
}

/* longest match for position i (strings already inserted before i) */
static unsigned longest(unsigned long i, unsigned* dist) {
    if (i + MINM > srcn) return 0;
    unsigned long lim = srcn - i < MAXM ? srcn - i : MAXM;
    unsigned best = 0;
    unsigned long c = head[hash3(src + i)];
    int chain = chain_max;
    while (c && chain--) {
        unsigned long p = c - 1;
        if (i - p > WSIZE - 262) break;
        if (src[p + best] == src[i + best] && src[p] == src[i]) {
            unsigned l = 0;
            while (l < lim && src[p + l] == src[i + l]) ++l;
            if (l > best) { best = l; *dist = (unsigned)(i - p); if (l == lim) break; }
        }
        c = prevp[p & (WSIZE - 1)];
    }
    return best >= MINM ? best : 0;
}

static void emit(unsigned l, unsigned d) {
    tlen[ntok] = (unsigned short)l; tdist[ntok] = (unsigned short)d;
    if (++ntok == BLOCK_SYMS) flush_block(0);
}

unsigned long deflate_raw(const volatile unsigned char* in, unsigned long n, unsigned char* out,
                          void (*progress)(unsigned long done)) {
    for (int c = 0, l = 3; c < 29; ++c)
        for (int k = 0; k < (1 << len_extra[c]) && l <= MAXM; ++k) len_code[l++] = (unsigned char)c;
    len_code[258] = 28;
    for (unsigned i = 0; i < HSIZE; ++i) head[i] = 0;
    src = in; srcn = n; outp = out; obits = 0; onb = 0; ntok = 0;
    unsigned long i = 0, nextprog = 0;
    unsigned pd = 0, pl = 0;                   /* match found at i (lazy) */
    int have = 0;
    while (i < n) {
        if (progress && i >= nextprog) { progress(i); nextprog += 0x8000; }
        unsigned d = 0, l;
        if (have) { l = pl; d = pd; have = 0; } else l = longest(i, &d);
        if (l) {
            /* one step lazy: a longer match one byte on wins */
            insert(i);
            unsigned d2 = 0, l2 = (l < 32 && i + 1 < n) ? longest(i + 1, &d2) : 0;
            if (l2 > l) {
                emit(in[i], 0); ++i;
                pl = l2; pd = d2; have = 1;
                continue;
            }
            emit(l, d);
            for (unsigned k = 1; k < l; ++k) insert(i + k);
            i += l;
        } else {
            insert(i);
            emit(in[i], 0); ++i;
        }
    }
    flush_block(1);
    if (onb) putbits(0, 8 - onb);
    return (unsigned long)(outp - out);
}
