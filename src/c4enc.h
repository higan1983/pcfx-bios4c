#ifndef C4ENC_H
#define C4ENC_H
#define C4_W 256
#define C4_H 240
#define C4_MSG 2387        /* message bytes per screen, standard mode (11 x 217) */
#define C4_MSG_WIDE 1085   /* wide mode, for composite video (5 x 217) */
/* Draw one screen of the 4-colour code for msg (C4_MSG, or C4_MSG_WIDE bytes when wide). */
void c4_render(const unsigned char* msg, unsigned short fb[C4_H][C4_W / 8], int wide);
#endif
