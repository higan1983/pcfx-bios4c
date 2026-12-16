#ifndef DEFLATE_H
#define DEFLATE_H
/* Raw DEFLATE (no zlib header) of n bytes into out (room for n + n/8 + 64);
   returns the compressed size.  progress (may be 0) is called every 32 KiB. */
unsigned long deflate_raw(const volatile unsigned char* in, unsigned long n, unsigned char* out,
                          void (*progress)(unsigned long done));
#endif
