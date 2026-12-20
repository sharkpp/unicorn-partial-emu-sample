# Unicorn 部分エミュレーション最小サンプル

arm64 の `.so` の中から**必要な関数だけ**を、Linux（x86_64でも可）上で
[Unicorn](https://www.unicorn-engine.org/) によりCPUエミュレーションして
呼び出す最小サンプルです。Android全体も bionic もカーネルも動かしません。

仕組みの詳細は [docs/how-it-works.md](docs/how-it-works.md)、
英語の要約は [README.en.md](README.en.md) にあります。

やっていることは3つだけです。

1. **最小ELFローダ** — `PT_LOAD` セグメントをゲストメモリへ配置し、
   動的再配置（`R_AARCH64_RELATIVE` / `GLOB_DAT` / `JUMP_SLOT` / `ABS64`）を適用する
2. **importスタブ** — 未定義シンボル（`malloc` / `memcpy` / `strlen` など）に
   スタブ用アドレスを割り当て、呼ばれたらPython実装で処理して戻る
3. **AAPCS64で関数呼び出し** — 引数を `x0`〜`x7` に置き、戻りアドレス（`LR`）に
   番兵アドレスを入れて、そこへ戻ってきたら終了。関数はシンボル名で引くので
   アドレスの決め打ちは不要

## 構成

| ファイル | 内容 |
| --- | --- |
| `native/sample.c` | 自作の arm64 `.so` ソース。純粋計算、`malloc` 等のimport、`.rodata` へのポインタ（再配置）、`.bss` の状態保持を含む |
| `build.sh` | clang で `aarch64-linux-android21` 向けにクロスコンパイル（NDK不要） |
| `emu/partial_emu.py` | ELFローダ＋importスタブ＋関数呼び出し |
| `emu/run_sample.py` | サンプル実行と結果検証 |
| `tests/test_partial_emu.py` | unittest |

## 実行

```sh
./build.sh
python3 -m venv .venv
.venv/bin/pip install --index-url https://pypi.flatt.tech/simple/ -r requirements.txt
.venv/bin/python3 -m emu.run_sample --trace-imports
.venv/bin/python3 -m unittest discover -s tests
```

PyPI からの取得は Takumi Guard 経由にしています（`pyproject.toml` の
`[[tool.uv.index]]` も同じ設定。外せば通常の PyPI を使います）。
uv があれば `uv sync` でも入ります。

`--trace-imports` を付けると、ゲストコードが `malloc` などを呼ぶたびに
Pythonスタブが処理している様子が見えます。期待される出力はこうです。

```
exports: ['sample_add', 'sample_bump_counter', 'sample_checksum', 'sample_magic', 'sample_magic_ptr', 'sample_transform']
sample_add(19, 23) = 42
sample_checksum(b'hello, partial emulation') = 0xbc6485c0
sample_magic() -> 'unicorn' (guest addr 0x10000520)
sample_bump_counter() x3 = [1, 2, 3]
  [stub] malloc(0x18, ...)
  [stub] memcpy(0x30000000, 0x50000000, 0x18, ...)
  [stub] strlen(0x10000520, ...)
  [stub] free(0x30000000, ...)
sample_transform(...) wrote 24 bytes: 07011c1a130316040b55021306171b0f054e5e000f050b1d
import stubs called: ['malloc', 'memcpy', 'strlen', 'free']
sample_transform(cap=4) = -1
PASS: all partial-emulation checks succeeded
```

必要なものは clang（arm64クロスコンパイル用。NDKは不要）と
Python 3.10以上です。ホストのCPUは x86_64 でも arm64 でも構いません。

## 自分の .so に使う場合

`PartialEmu("path/to/libfoo.so")` で読み込み、`emu.call("関数名", 引数...)`
で呼びます。バッファは `emu.write_scratch(bytes)` でゲストメモリへ置いて
アドレスを渡し、結果は `emu.read_mem(addr, size)` / `emu.read_cstr(addr)` で
読み戻します。

足りないものが出たら、エラーメッセージが教えてくれます。

- `no stub for imported symbol '...'` → `emu/partial_emu.py` の
  `_handle_import` にスタブを追加する
- `unsupported relocation type ...` → `_apply_relocations` に追加する

## 限界

- 浮動小数点・ベクタ引数（`d0`〜 / `v0`〜）は未対応。整数・ポインタ引数のみ
- スレッド、ファイルI/O、syscall、JNI（`JNIEnv`）を使う関数は、その分だけ
  スタブや偽装を足す必要がある。純粋計算に近い関数ほど向いている
- `.init_array` のコンストラクタは実行していない。必要な場合は
  ロード後に手動で呼ぶこと
- `malloc` はバンプアロケータで `free` は何もしない。長時間・大量確保には不向き
- 対象 `.so` のバージョンが変わってシンボル名やimportが変われば追随が必要。
  ただしアドレス決め打ちではないので、再配置やシンボルが保たれる範囲では壊れにくい
- これは信頼できないコードを安全に実行するためのサンドボックスではありません。
  自分の、または信頼できる `.so` のテスト・解析に使ってください

## ライセンス

MIT（`LICENSE` 参照）。依存ライブラリ Unicorn は GPLv2、pyelftools は
Public Domain です。本サンプル自体はそれらを同梱しません。
