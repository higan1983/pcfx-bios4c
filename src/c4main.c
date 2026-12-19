/* bios4c: show the PC-FX BIOS ROM (1 MiB at 0xFFF00000) as a stream of
   4-colour screen codes (c4enc.c; layout in c4fmt.py), to be filmed and put
   back together on a PC (bios4c_decode.py).

   The ROM is compressed first (deflate.c: raw DEFLATE, as zlib reads it;
   stored as is if that does not help), then cut into chunks, one screen each
   (2387 bytes, Reed-Solomon protected; 1085 bytes in the wide mode for
   composite video, chosen with button I before starting):
     0  "C4"              magic
     2  u16 index         chunk number (0 .. count-1; count = the summary)
     4  u16 count         number of data chunks
     6  u16 length        data bytes in this chunk
     8  u32 crc32         of them
    12  data              up to 2375 (wide: 1073) bytes of the stream from index * that
   The summary screen (index == count) holds: u32 ROM size, u32 ROM CRC32,
   u32 stream size, u32 stream CRC32, u8 format (0 = raw, 2 = DEFLATE).

   While the ROM is compressed the screen asks to get the camera ready; the
   codes start when RUN is pressed (I switches standard / wide mode before that).
   Pad: RUN pause/resume, LEFT/RIGHT step (while paused), UP/DOWN speed,
   SELECT back to the start.  The sequence repeats forever. */
#include "c4enc.h"
#include "deflate.h"

#include <eris/types.h>
#include <eris/king.h>
#include <eris/tetsu.h>
#include <eris/pad.h>
#include <eris/romfont.h>
#include "bios4c_str.h"

#if   defined(TEST_ROM)                         /* emulator test: a ROM image linked in */
extern const u8 test_rom[];
#define ROM ((const volatile u8*)test_rom)
#define ROM_SIZE TEST_ROM
#else
#define ROM ((const volatile u8*)0xFFF00000)
#define ROM_SIZE 0x100000u
#endif
static int wide;                                /* wide cells, for composite video */
#define MSGLEN (wide ? C4_MSG_WIDE : C4_MSG)
#define CHUNK ((u32)MSGLEN - 12u)               /* 2375, wide 1073 */
static u8 cbuf[ROM_SIZE + ROM_SIZE / 8 + 64];   /* the compressed stream */
static const volatile u8* stream;
static u32 stream_len, stream_crc, nchunk, packed;

#define W 256
#define H 240
static u16 fb[H][W / 8];                        /* 2 bpp, leftmost pixel in the top bits */
#define SH(x) ((7 - ((x) & 7)) * 2)

static u32 crc_tab[256];
static void crc_init(void) {
    for (u32 i = 0; i < 256; ++i) {
        u32 c = i;
        for (int k = 0; k < 8; ++k) c = (c & 1) ? 0xEDB88320u ^ (c >> 1) : c >> 1;
        crc_tab[i] = c;
    }
}
static u32 crc_upd(u32 c, const volatile u8* p, u32 n) {
    c = ~c;
    while (n--) c = crc_tab[(c ^ *p++) & 0xFF] ^ (c >> 8);
    return ~c;
}

static void pset(int x, int y, int c) {
    u16* w = &fb[y][x >> 3];
    int s = SH(x);
    *w = (u16)((*w & ~(3 << s)) | (c << s));
}

/* 5x7 font: digits, a few capitals, '/', '-', ':' */
static const char font_chars[] = "0123456789ABCDEFIOPQRSUX/-: V";
static const u8 font[][7] = {
    {14,17,19,21,25,17,14},{4,12,4,4,4,4,14},{14,17,1,2,4,8,31},{31,2,4,2,1,17,14},
    {2,6,10,18,31,2,2},{31,16,30,1,1,17,14},{6,8,16,30,17,17,14},{31,1,2,4,8,8,8},
    {14,17,17,14,17,17,14},{14,17,17,15,1,2,12},
    {14,17,17,31,17,17,17},{30,17,17,30,17,17,30},{14,17,16,16,16,17,14},{28,18,17,17,17,18,28},
    {31,16,16,30,16,16,31},{31,16,16,30,16,16,16},{14,4,4,4,4,4,14},{14,17,17,17,17,17,14},
    {30,17,17,30,16,16,16},{14,17,17,17,21,18,13},{30,17,17,30,20,18,17},{15,16,16,14,1,1,30},
    {17,17,17,17,17,17,14},{17,17,10,4,10,17,17},{1,1,2,4,8,16,16},{0,0,0,31,0,0,0},
    {0,12,12,0,12,12,0},{0,0,0,0,0,0,0},{17,17,17,17,17,10,4},
};
static void text(int x, int y, const char* s) {
    for (; *s; ++s, x += 6) {
        int g = 0;
        while (font_chars[g] && font_chars[g] != *s) ++g;
        if (!font_chars[g]) continue;
        for (int r = 0; r < 7; ++r)
            for (int c = 0; c < 5; ++c)
                pset(x + c, y + r, (font[g][r] >> (4 - c)) & 1);
    }
}
/* Shift-JIS text in the BIOS fonts (12x12 kanji, 6x12 ANK), centred on the screen */
static int is_lead(u8 c) { return (c >= 0x81 && c <= 0x9F) || (c >= 0xE0 && c <= 0xFC); }
static void jtext(int y, const char* s, int col) {
    const u8* p = (const u8*)s;
    int n = 0;
    while (p[n]) ++n;
    int x = (W - n * 6) / 2;
    for (int i = 0; p[i]; ) {
        if (is_lead(p[i]) && p[i + 1]) {
            const u8* g = eris_romfont_get((p[i] << 8) | p[i + 1], ROMFONT_KANJI_12x12);
            for (int r = 0; r < 12; ++r)
                for (int b = 0; b < 12; ++b) {
                    int k = r * 12 + b;
                    if ((g[k >> 3] >> (7 - (k & 7))) & 1) pset(x + b, y + r, col);
                }
            x += 12; i += 2;
        } else {
            const u8* g = eris_romfont_get(p[i] < 0x20 ? ' ' : p[i], ROMFONT_ANK_6x12);
            for (int r = 0; r < 12; ++r)
                for (int b = 0; b < 6; ++b)
                    if ((g[r] >> (7 - b)) & 1) pset(x + b, y + r, col);
            x += 6; i += 1;
        }
    }
}
static void clear_rows(int y0, int y1) {
    for (int y = y0; y < y1; ++y) for (int x = 0; x < W / 8; ++x) fb[y][x] = 0;
}

static char* dec(char* p, u32 v, int digits) {
    for (int i = digits - 1; i >= 0; --i) { p[i] = (char)('0' + v % 10); v /= 10; }
    return p + digits;
}

static u8 payload[C4_MSG];
static u32 rom_crc;
static void put16(u8* p, u32 v) { p[0] = (u8)v; p[1] = (u8)(v >> 8); }
static void put32(u8* p, u32 v) { put16(p, v); put16(p + 2, v >> 16); }

static void make_payload(u32 idx) {
    for (u32 i = 0; i < (u32)MSGLEN; ++i) payload[i] = 0;
    payload[0] = 'C'; payload[1] = '4';
    put16(payload + 2, idx); put16(payload + 4, nchunk);
    if (idx >= nchunk) {                        /* summary */
        put32(payload + 12, ROM_SIZE); put32(payload + 16, rom_crc);
        put32(payload + 20, stream_len); put32(payload + 24, stream_crc);
        payload[28] = (u8)packed;
        put16(payload + 6, 17);
        put32(payload + 8, crc_upd(0, payload + 12, 17));
        return;
    }
    u32 off = idx * CHUNK, n = stream_len - off < CHUNK ? stream_len - off : CHUNK;
    for (u32 i = 0; i < n; ++i) payload[12 + i] = stream[off + i];
    put16(payload + 6, n);
    put32(payload + 8, crc_upd(0, payload + 12, n));
}

static void draw(u32 idx, int paused, int speed) {
    make_payload(idx);
    c4_render(payload, fb, wide);
    /* top margin: this number / the count, the speed, P when paused */
    char line[24], *p = line;
    if (idx >= nchunk) { *p++ = 'C'; *p++ = 'R'; *p++ = 'C'; }
    else { p = dec(p, idx + 1, 4); *p++ = '/'; p = dec(p, nchunk, 4); }
    *p++ = ' '; p = dec(p, (u32)speed, 2);
    if (paused) { *p++ = ' '; *p++ = 'P'; }
    *p = 0;
    text(80, 2, line);
    if (wide) text(232, 2, "W");
}

static void show_now(void);
#define BAR_Y 54
static int last_len = -1;
static void progress(unsigned long done) {          /* compressing: a bar under the title */
    int len = (int)(done / (ROM_SIZE / 160));
    if (len == last_len) return;
    last_len = len;
    for (int y = 0; y < 4; ++y) for (int x = 0; x < len; ++x) pset(48 + x, BAR_Y + y, 1);
    show_now();
}

static void wait_vblank(void) {
    while (eris_tetsu_get_raster() < 240) {}
    while (eris_tetsu_get_raster() >= 240) {}
}

static void show_now(void) {
    eris_king_set_kram_write(0, 1);
    for (int y = 0; y < H; ++y) for (int x = 0; x < W / 8; ++x) eris_king_kram_write(fb[y][x]);
}
static void show(int buf) {
    /* copy to the hidden KRAM buffer, then flip */
    eris_king_set_kram_write(buf ? 0x2000 : 0, 1);
    for (int y = 0; y < H; ++y) for (int x = 0; x < W / 8; ++x) eris_king_kram_write(fb[y][x]);
    wait_vblank();
    eris_king_set_bat_cg_addr(KING_BG0, buf ? 8 : 0, buf ? 8 : 0);
}

int main(void) {
    u16 microprog[16];
    eris_king_init();
    eris_tetsu_init();
    eris_pad_init(0);
    eris_tetsu_set_priorities(0, 0, 1, 0, 0, 0, 0);
    eris_tetsu_set_king_palette(0, 0, 0, 0);
    eris_tetsu_set_rainbow_palette(0);
    eris_king_set_bg_prio(KING_BGPRIO_3, KING_BGPRIO_HIDE, KING_BGPRIO_HIDE, KING_BGPRIO_HIDE, 0);
    eris_king_set_bg_mode(KING_BGMODE_4_PAL, 0, 0, 0);   /* 4-colour bitmap */
    eris_king_set_kram_pages(0, 0, 0, 0);
    for (int i = 0; i < 16; ++i) microprog[i] = KING_CODE_NOP;
    microprog[0] = KING_CODE_BG0_CG_0;
    eris_king_disable_microprogram();
    eris_king_write_microprogram(microprog, 0, 16);
    eris_king_enable_microprogram();
    eris_tetsu_set_palette(0, 0x0088);          /* black */
    eris_tetsu_set_palette(1, 0xFF88);          /* white */
    eris_tetsu_set_palette(2, 0x526F);          /* red */
    eris_tetsu_set_palette(3, 0xB0A0);          /* cyan */
    eris_tetsu_set_video_mode(TETSU_LINES_262, 0, TETSU_DOTCLOCK_5MHz, TETSU_COLORS_16, TETSU_COLORS_16, 0, 0, 1, 0, 0, 0, 0);
    eris_king_set_bat_cg_addr(KING_BG0, 0, 0);
    eris_king_set_bat_cg_addr(KING_BG0SUB, 0, 0);
    eris_king_set_scroll(KING_BG0, 0, 0);
    eris_king_set_bg_size(KING_BG0, KING_BGSIZE_256, KING_BGSIZE_256, KING_BGSIZE_256, KING_BGSIZE_256);

    crc_init();
    for (int y = 0; y < H; ++y) for (int x = 0; x < W / 8; ++x) fb[y][x] = 0;
    /* while compressing: get the camera ready */
    text(88, 6, "PC-FX BIOS 4C");
    jtext(20, S_PACK_BIOS, 1);
    jtext(34, "Compressing the BIOS...", 3);
    for (int y = 0; y < 4; ++y) for (int x = 0; x < 160; ++x) pset(48 + x, BAR_Y - 2 + y + 1, 0);
    for (int x = 46; x < 210; ++x) { pset(x, BAR_Y - 2, 3); pset(x, BAR_Y + 5, 3); }   /* bar frame */
    for (int y = BAR_Y - 2; y < BAR_Y + 6; ++y) { pset(46, y, 3); pset(209, y, 3); }
    jtext(68, S_CAM1, 1);                          /* Japanese, then English (cyan) */
    jtext(81, "Hold your phone sideways.", 3);
    jtext(98, S_CAM2, 1);
    jtext(111, "Fit the whole white frame, face-on.", 3);
    jtext(128, S_CAM3, 1);
    jtext(141, "Record at 720p or higher.", 3);
    show_now();
    rom_crc = crc_upd(0, ROM, ROM_SIZE);
    stream_len = deflate_raw(ROM, ROM_SIZE, cbuf, progress);
    if (stream_len < ROM_SIZE) { stream = cbuf; packed = 2; }
    else { stream = ROM; stream_len = ROM_SIZE; packed = 0; }
    stream_crc = crc_upd(0, stream, stream_len);
    /* ready: wait for RUN; I switches the mode (the number of screens changes with it) */
    {
        u32 prev = eris_pad_read(0);
        int redraw = 1;
        for (;;) {
            if (redraw) {
                redraw = 0;
                nchunk = (stream_len + CHUNK - 1) / CHUNK;
                char num[8], *q = dec(num, nchunk, 4);
                *q = 0;
                q = num; while (*q == '0' && q[1]) ++q;       /* no leading zeros */
                char line[48], *p = line;
                const char* r = S_READY;
                while (*r) *p++ = *r++;
                *p++ = ' ';
                for (const char* t = q; *t; ) *p++ = *t++;
                r = S_SCREENS;
                while (*r) *p++ = *r++;
                *p = 0;
                char en[40], *e = en;
                r = "Ready: ";
                while (*r) *e++ = *r++;
                for (const char* t = q; *t; ) *e++ = *t++;
                r = nchunk == 1 ? " screen" : " screens";
                while (*r) *e++ = *r++;
                *e = 0;
                clear_rows(0, H);
                text(88, 6, "PC-FX BIOS 4C");
                jtext(18, line, 1);
                jtext(31, en, 3);
                jtext(50, wide ? S_MODE_WIDE : S_MODE_STD, 2);
                jtext(63, wide ? "Mode: wide cells, for composite video" : "Mode: standard", 3);
                jtext(80, S_MODE_KEY, 1);
                jtext(93, "Blurry (composite)? Press I to switch.", 3);
                jtext(112, S_CAM3, 1);
                jtext(125, "Record at 720p or higher.", 3);
                jtext(146, S_START, 2);
                jtext(159, "Start recording, then press RUN.", 2);
                jtext(180, S_START2, 1);
                jtext(193, "(RUN pauses at any time.)", 3);
                show_now();
            }
            wait_vblank();
            u32 pad = eris_pad_read(0), edge = pad & ~prev;
            prev = pad;
            if (edge & 0x80) break;                      /* RUN pressed */
            if (edge & 0x01) { wide = !wide; redraw = 1; }   /* I: switch the mode */
        }
    }

    u32 idx = 0, last = 0x80;
    int speed = 4, paused = 0, buf = 1, t = 0, jump = 0;
    for (;;) {
        draw(idx, paused, speed);
        show(buf); buf ^= 1;
        /* hold this code for `speed` frames, reading the pad */
        for (t = 0; t < speed || paused; ++t) {
            u32 pad = eris_pad_read(0), edge = pad & ~last;
            last = pad;
            if (edge & 0x80) { paused = !paused; break; }                       /* RUN */
            if (edge & 0x40) { idx = 0; jump = 1; break; }                     /* SELECT: back to the first */
            if (edge & 0x100) { if (speed > 1) --speed; break; }               /* UP: faster */
            if (edge & 0x400) { if (speed < 60) ++speed; break; }              /* DOWN: slower */
            if (paused && (edge & 0x200)) break;                                /* RIGHT */
            if (paused && (edge & 0x800)) { idx = idx ? idx - 2 : nchunk - 1; break; }   /* LEFT */
            wait_vblank();
        }
        if (jump) jump = 0;                                                     /* show the first now */
        else if (!paused || (last & 0xA00)) idx = (idx + 1) % (nchunk + 1);
    }
    return 0;
}
