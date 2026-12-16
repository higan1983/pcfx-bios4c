# pcfx-bios4c — PC-FX の BIOS を画面コードで吸い出す

[English](README.md)

PC-FX 実機で動かすプログラムです。本体の BIOS ROM（1MB）を画面に「専用4色コード」で次々に表示し、
それをスマホで動画撮影して、PC で元のファイルに戻します。
本体の改造や、ROM チップの取り外しは必要ありません。

- **bios4c** … BIOS（1MB）を表示します。1 周 約 35 秒（337 画面）
- **bios4c_decode.py** … 撮影した動画からファイルを復元する PC 用スクリプト

> **このリポジトリには BIOS も、BIOS から作ったデータも含まれていません。**
> 吸い出したファイルは、ご自身の本体から取り出したものとして個人で使ってください。配布はしないでください。

![待機画面](docs/ready.png)

## 必要なもの

- PC-FX 本体とコントローラー
- CD-R と、低速（4 倍速など）で書き込めるドライブ
  （PC-FX は CD-R の読み取りが苦手です。高速で焼いたディスクは認識しないことがあります）
- 720p 以上で動画を撮れるスマホ（1080p 推奨）
- PC：Python 3、`pip install opencv-python numpy`

## 起動ディスクの作り方

1. [Releases](../../releases) から `pcfx-bios4c-v1.0.zip` をダウンロードして展開します。
   そのまま焼ける起動ディスクのイメージ `bios4c_cd.cue` / `bios4c_cd.bin` が入っています。
2. ImgBurn などで `.cue` を指定して CD-R に **低速（4 倍速など）で** 書き込みます。
   （先にエミュレーター Mednafen で `.cue` を開いて、起動を確認しておくと安心です）

ソースから作る場合は、下の「ビルド」を参照してください。

## 使い方（PC-FX 側）

1. CD-R を入れて起動すると「PC-FX BIOS 4C」と表示され、BIOS の圧縮が始まります（約 45 秒）。
   その間、撮影の準備の案内が出ます。
2. 「準備ができました」と表示されたら、スマホで録画を始めてから **RUN** を押します。
3. コードが次々に表示されます（1 画面 約 0.1 秒）。最後の 1 画面（番号の代わりに CRC と表示）は全体の確認用です。
   1 周終わると最初から繰り返すので、念のため 2 周分（1 分強）撮ると確実です。

| ボタン | 動作 |
|---|---|
| RUN | 開始／一時停止／再開 |
| ← / → | 一時停止中に 1 画面戻る／進む |
| ↑ / ↓ | 表示を速く／遅く（1〜60、小さいほど速い。標準は 4） |
| SELECT | 最初の画面に戻る（一時停止中でも） |

### 撮影のコツ

- 白い枠の四隅が全部入るように、なるべく正面から撮る（多少斜めでも読めます）
- 照明の映り込みを避ける。手ぶれを減らす（スマホを台に置くと確実）
- ピントは画面に合わせる。720p 以上
- 読めない画面が多いときは ↓ で表示をゆっくりにする

## 復元（PC）

```
pip install -r decoder/requirements.txt
python decoder/bios4c_decode.py 撮影した動画.mp4 -o pcfx_bios.bin
```

- 足りない画面があると一覧を表示します。もう一度撮影して、同じコマンドに新しい動画を渡すと、
  前回の分（`bios4c_state.json`）と合わせて埋めます。
- 各画面はリードソロモン符号で誤り訂正され、CRC32 で確認します。最後に全体の CRC32 を照合し、
  `MATCH` と出れば完全に一致しています。
- PC の CPU コアの半分を、低い優先度で使います。使う数は `-j` で変えられます（`-j 1` で最も控えめ）。
- 1 周分の 1080p 動画なら、10〜20 秒ほどで読み取れます。

## 画面コードの仕組み

- 白い枠の中に 2×2 画素のマスを横 112 × 縦 100 並べ、黒・白・赤・水色の 4 色（1 マス 2 ビット）でデータを表します
- 一番上と一番下の行は色見本で、カメラの色合いや明るさのムラに合わせて色を判定します
- 1 画面 2387 バイト。RS(249,217) × 11 ブロックで誤り訂正し、さらに CRC32 で確認します
- BIOS は DEFLATE で圧縮してから送ります（PC 側は zlib で展開）

詳しい形式は `tools/c4fmt.py` にあります。

## ビルド

必要なもの：V810 GCC ツールチェーン（`v810-gcc` など）、[liberis](https://github.com/jbrandwood/liberis)、
[pcfxtools](https://github.com/jbrandwood/pcfxtools) の `pcfx-cdlink/boot.h`、Python 3

```
LIBERIS=/path/to/liberis IPL=/path/to/pcfxtools/pcfx-cdlink/boot.h ./build.sh
```

`out/` に `bios4c.bin` と、起動ディスクのイメージ（`bios4c_cd.cue` / `bios4c_cd.bin`）ができます。

- PC-FX の BIOS は、ディスク先頭（セクタ 0）に起動ブロックがないとプログラムを起動しません。
  `tools/make_cd.py` は pcfx-cdlink と同じ構成でイメージを作り、起動ブロックには pcfx-cdlink の `boot.h` を使います
  （`IPL` の代わりに `IPL_FROM=手持ちのPC-FXゲーム.cue` で、ディスクイメージから取ることもできます）。
- `tools/test_enc.py` は、PC-FX 側の描画（`src/c4enc.c`）が参照用エンコーダー（`tools/c4fmt.py`）と
  同じ結果になるかを確かめるテストです（gcc と numpy が必要）。

## 確認済みのこと

- 実機：PC-FX で、4 倍速で書き込んだ CD-R から bios4c を起動し、720p で撮影した動画から BIOS を復元
- エミュレーター（Mednafen / Beetle PC-FX、実際の BIOS）：bios4c_cd.cue から起動し、劣化させた撮影風の動画から
  1 バイトも違わずに復元

## ライセンス

MIT ライセンス（[LICENSE](LICENSE)）。liberis などについては [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) を参照してください。
