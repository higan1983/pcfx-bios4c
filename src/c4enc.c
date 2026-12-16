/* c4enc.c: the 4-colour screen code (see c4fmt.py for the layout) drawn into a
   256x240 2-bpp bitmap (16-bit words, leftmost pixel in the top bits). */
#include "c4enc.h"

#define GX 16
#define GY 20
#define GC 112
#define GR 100
#define NB 11
#define N 249
#define K 217
#define NPAR (N - K)
#define RAW (GC / 4 * (GR - 2))     /* 2744 */

static unsigned char gexp[512], glog[256], lgen[NPAR];
static unsigned long mtab[256][NPAR / 4];   /* f * generator, four parity bytes per word (first byte on top) */
static unsigned short cellword[256];  /* a byte's four cells, two pixels each */
static int ready;

static unsigned char gmul(unsigned char a, unsigned char b) { return (!a || !b) ? 0 : gexp[glog[a] + glog[b]]; }

static void setup(void) {
    int x = 1;
    for (int i = 0; i < 255; ++i) { gexp[i] = (unsigned char)x; glog[x] = (unsigned char)i; x <<= 1; if (x & 0x100) x ^= 0x11D; }
    for (int i = 255; i < 512; ++i) gexp[i] = gexp[i - 255];
    /* generator, highest first without the leading 1: roots a^0 .. a^(NPAR-1) */
    unsigned char g[NPAR + 1];
    for (int i = 0; i <= NPAR; ++i) g[i] = 0;
    g[0] = 1;
    for (int i = 0; i < NPAR; ++i) {
        for (int j = i + 1; j >= 1; --j) g[j] ^= gmul(g[j - 1], gexp[i]);
    }
    for (int i = 0; i < NPAR; ++i) lgen[i] = glog[g[i + 1]];
    for (int f = 0; f < 256; ++f)
        for (int w = 0; w < NPAR / 4; ++w) {
            unsigned long v = 0;
            for (int k = 0; k < 4; ++k) v = (v << 8) | (f ? gexp[glog[f] + lgen[w * 4 + k]] : 0);
            mtab[f][w] = v;
        }
    for (int b = 0; b < 256; ++b) {
        unsigned short w = 0;
        for (int k = 0; k < 4; ++k) { int c = (b >> (6 - 2 * k)) & 3; w = (unsigned short)((w << 4) | (c << 2) | c); }
        cellword[b] = w;
    }
    ready = 1;
}

/* parity of K message bytes: the remainder register kept as 8 words (byte 0 on top) */
static void rs(const unsigned char* msg, unsigned char* par) {
    unsigned long r0 = 0, r1 = 0, r2 = 0, r3 = 0, r4 = 0, r5 = 0, r6 = 0, r7 = 0;
    for (int i = 0; i < K; ++i) {
        const unsigned long* t = mtab[msg[i] ^ (r0 >> 24)];
        r0 = ((r0 << 8) | (r1 >> 24)) ^ t[0];
        r1 = ((r1 << 8) | (r2 >> 24)) ^ t[1];
        r2 = ((r2 << 8) | (r3 >> 24)) ^ t[2];
        r3 = ((r3 << 8) | (r4 >> 24)) ^ t[3];
        r4 = ((r4 << 8) | (r5 >> 24)) ^ t[4];
        r5 = ((r5 << 8) | (r6 >> 24)) ^ t[5];
        r6 = ((r6 << 8) | (r7 >> 24)) ^ t[6];
        r7 = (r7 << 8) ^ t[7];
        r0 &= 0xFFFFFFFFul; r1 &= 0xFFFFFFFFul; r2 &= 0xFFFFFFFFul; r3 &= 0xFFFFFFFFul;
        r4 &= 0xFFFFFFFFul; r5 &= 0xFFFFFFFFul; r6 &= 0xFFFFFFFFul; r7 &= 0xFFFFFFFFul;
    }
    const unsigned long w[8] = {r0, r1, r2, r3, r4, r5, r6, r7};
    for (int j = 0; j < NPAR; ++j) par[j] = (unsigned char)(w[j >> 2] >> (24 - 8 * (j & 3)));
}

void c4_render(const unsigned char* msg, unsigned short fb[C4_H][C4_W / 8]) {
    if (!ready) setup();
    static unsigned char stream[RAW], par[NPAR];
    for (int j = 0; j < NB; ++j) {
        const unsigned char* m = msg + j * K;
        rs(m, par);
        for (int p = 0; p < K; ++p) stream[p * NB + j] = m[p];
        for (int p = 0; p < NPAR; ++p) stream[(K + p) * NB + j] = par[p];
    }
    for (int i = NB * N; i < RAW; ++i) stream[i] = 0;
    /* background, ring (x 8..248, y 12..228, 4 px), gap */
    for (int y = 0; y < C4_H; ++y) for (int x = 0; x < C4_W / 8; ++x) fb[y][x] = 0;
    for (int y = 12; y < 228; ++y) {
        int full = y < 16 || y >= 224;
        unsigned short* r = fb[y];
        /* words 1..30 cover x 8..248 */
        if (full) { for (int x = 1; x < 31; ++x) r[x] = 0x5555; }
        else { r[1] = 0x5500; r[30] = 0x0055; }          /* x 8..12 and 244..248: white = 01 */
    }
    /* calibration rows (colour (col + row) % 4) and data rows */
    for (int row = 0; row < GR; ++row) {
        unsigned short* r0 = fb[GY + row * 2];
        if (row == 0 || row == GR - 1) {
            for (int w = 0; w < GC / 4; ++w) {
                unsigned b = 0;
                for (int k = 0; k < 4; ++k) b = (b << 2) | (unsigned)((w * 4 + k + row) & 3);
                r0[GX / 8 + w] = cellword[b];
            }
        } else {
            const unsigned char* s = stream + (row - 1) * (GC / 4);
            for (int w = 0; w < GC / 4; ++w) r0[GX / 8 + w] = cellword[s[w]];
        }
        unsigned short* r1 = fb[GY + row * 2 + 1];
        for (int w = 0; w < GC / 4; ++w) r1[GX / 8 + w] = r0[GX / 8 + w];
    }
}
