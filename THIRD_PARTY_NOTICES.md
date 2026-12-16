# Third-party notices / サードパーティーのライセンス表記

## liberis

The PC-FX program (bios4c.bin) is linked with parts of liberis
(crt0, king, tetsu, pad, romfont): https://github.com/jbrandwood/liberis

PC-FX 用プログラム（bios4c.bin）には liberis の一部
（crt0, king, tetsu, pad, romfont）がリンクされています。

```
The MIT License

Copyright (C) 2011              Alex Marshall "trap15" <trap15@raidenii.net>

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.

```

## pcfx-cdlink (pcfxtools)

https://github.com/jbrandwood/pcfxtools (MIT license, (C)2011 Alex Marshall "trap15")

The disc image in the releases (`bios4c_cd.bin`) is laid out as pcfx-cdlink does, and its boot block
(sector 0) is the one pcfx-cdlink writes (pcfx-cdlink/boot.h). The source repository itself does not
contain that boot block; `tools/make_cd.py` reads it from boot.h at build time.

リリースのディスクイメージ（`bios4c_cd.bin`）は pcfx-cdlink と同じ構成で、起動ブロック（セクタ 0）には
pcfx-cdlink が書き込むもの（pcfx-cdlink/boot.h）を使っています。ソースのリポジトリ自体には起動ブロックは
含まれていません。`tools/make_cd.py` がビルド時に boot.h から読み込みます。
