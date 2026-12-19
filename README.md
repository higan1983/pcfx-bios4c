# pcfx-bios4c — dump the PC-FX BIOS through the screen

[日本語](README.ja.md)

A program for a real PC-FX. It shows the console's BIOS ROM (1 MiB) on screen as a stream of
4-colour screen codes. You film the screen with a phone (or record it with a video capture device), and a PC script turns the video back
into the original file. No modding, no chip removal.

- **bios4c** shows the BIOS (1 MiB): one pass takes about 35 seconds (337 screens); about 75 seconds (746 screens) in the wide mode for composite video
- **bios4c_decode.py** rebuilds the file from your videos on a PC

> **This repository contains no BIOS and no data derived from one.**
> Use what you dump only with your own console, for yourself. Do not distribute it.

![Ready screen](docs/ready.png)

## What you need

- A PC-FX and a controller
- CD-R discs and a drive that can burn slowly (e.g. 4x). The PC-FX is picky about CD-Rs; discs burnt fast may not be recognised
- A phone that records 720p or better (1080p recommended), or a video capture device on a PC
- A PC with Python 3 and `pip install opencv-python numpy`

## Making the boot disc

1. Download `pcfx-bios4c-v1.1.zip` from [Releases](../../releases) and unpack it.
   It contains a ready-to-burn disc image, `bios4c_cd.cue` / `bios4c_cd.bin`.
2. Burn the `.cue` to a CD-R with ImgBurn or similar, **at a low speed (e.g. 4x)**.
   Opening the `.cue` in Mednafen first is a good way to check it boots.

To build from source, see "Building" below.

## Using it (PC-FX)

1. Boot the CD-R. "PC-FX BIOS 4C" appears and the BIOS is compressed (about 45 seconds).
   Meanwhile the screen tells you how to set up the phone.
2. When it says "Ready", choose the mode (see "Modes" below), start recording, then press **RUN**.
3. The codes follow one another (about 0.1 s each). The last screen (marked CRC instead of a number)
   checks the whole file. It loops, so film two passes (a little over a minute) to be safe.

| Button | Action |
|---|---|
| I | before starting: switch the mode (standard / wide) |
| RUN | start / pause / resume |
| Left / Right | while paused, one screen back / forward |
| Up / Down | faster / slower (1-60, lower is faster; default 4) |
| SELECT | back to the first screen (also while paused) |

### Modes

| Mode | For | One pass |
|---|---|---|
| standard | RGB, S-Video, a sharp picture | about 35 s (337 screens) |
| wide | composite video (the yellow plug), a blurry picture | about 75 s (746 screens) |

Composite video smears the picture sideways, so the fine cells of the standard mode (2 pixels wide)
may not read. The wide mode uses cells 4 pixels wide instead, at the cost of more screens.
While the codes run, a `W` in the top right shows the wide mode. The decoder finds the mode by itself,
so nothing changes on the PC side.

### Filming tips

Recording with a video capture device on a PC needs no special care. Over composite video, use the wide mode
(a recording at about 480p is enough; no deinterlacing or other filters are needed).

With a phone:

- Keep all four corners of the white frame in view, as straight-on as you can (some angle is fine)
- Avoid reflections of lights; avoid shake (resting the phone on something helps)
- Focus on the screen; 720p or better
- If many screens fail, use the wide mode, or slow the display down with Down

## Decoding (PC)

```
pip install -r decoder/requirements.txt
python decoder/bios4c_decode.py your_video.mp4 -o pcfx_bios.bin
```

- Missing screens are listed. Film again and pass the new video to the same command; it is merged
  with what was read before (`bios4c_state.json`).
- Every screen is Reed-Solomon protected and CRC32 checked; at the end the CRC32 of the whole file
  is compared, and `MATCH` means it is exact.
- It uses half of the CPU cores at low priority. Change with `-j` (`-j 1` is the gentlest).
- A one-pass 1080p video takes about 10-40 seconds.

## The screen code

- Inside a white frame, 112 x 100 cells of 2x2 pixels in black, white, red and cyan (2 bits per cell)
  (wide mode: 56 x 100 cells of 4x2 pixels)
- The top and bottom rows are colour references, so colours are judged against the camera's own rendering
- 2387 bytes per screen (wide mode: 1085), 11 (wide: 5) interleaved RS(249,217) codewords, plus a CRC32
- The BIOS is DEFLATE-compressed before sending (zlib on the PC side)

The full format is in `tools/c4fmt.py`.

## Building

Needs the V810 GCC toolchain (`v810-gcc` etc.), [liberis](https://github.com/jbrandwood/liberis),
`pcfx-cdlink/boot.h` from [pcfxtools](https://github.com/jbrandwood/pcfxtools), and Python 3.

```
LIBERIS=/path/to/liberis IPL=/path/to/pcfxtools/pcfx-cdlink/boot.h ./build.sh
```

`out/` gets `bios4c.bin` and the disc image (`bios4c_cd.cue` / `bios4c_cd.bin`).

- The PC-FX BIOS only starts a disc with a boot block in its first sector. `tools/make_cd.py` writes the
  same layout as pcfx-cdlink and uses pcfx-cdlink's `boot.h` as the boot block
  (or `IPL_FROM=your_pcfx_game.cue` instead of `IPL` to take it from a disc image).
- `tools/test_enc.py` checks that the PC-FX drawing code (`src/c4enc.c`) matches the reference
  encoder (`tools/c4fmt.py`); it needs gcc and numpy.

## Tested

- Real hardware: bios4c booted on a PC-FX from a CD-R burnt at 4x; the BIOS was rebuilt from a 720p phone video
- Emulator (Mednafen / Beetle PC-FX with a real BIOS): booted from bios4c_cd.cue and rebuilt byte for byte
  from degraded, camera-like videos
- Wide mode (v1.1): in the emulator, the BIOS was rebuilt byte for byte from a video passed through a simulated
  composite signal (luma about 2.2 MHz, chroma about 0.7 MHz) and a camera, and from a simulated 720x480
  capture-device recording of it; not yet tried on real hardware

## License

MIT ([LICENSE](LICENSE)). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for liberis and others.
