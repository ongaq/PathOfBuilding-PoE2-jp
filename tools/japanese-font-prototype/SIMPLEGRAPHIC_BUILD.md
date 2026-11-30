# フォーク版 SimpleGraphic.dll のビルド手順

`runtime/SimpleGraphic.dll` は upstream の SimpleGraphic に日本語対応パッチを当てた独自ビルド。
元のソース（`tools/simplegraphic-fork`）は一度失われたため、2026-11-30 に upstream v2.5.3 から再構築した。
変更内容は同じフォルダの [simplegraphic-ja.patch](simplegraphic-ja.patch) にある（`tools/simplegraphic-fork` 自体はgit管理外）。

## パッチの内容

- `engine/render/r_font.cpp`: グリフ表を `glyphs[128]` からコードポイントで引く `unordered_map` に変更。
  `.tgf` は拡張形式 `GLYPH codepoint x y w sl sr;` と従来形式 `GLYPH x y w sl sr;` の両方を読む。
  グリフの無い非ASCII文字は従来どおり `[U+XXXX]` で表示する。
- `engine/render/r_font.cpp`（VRAM削減）: `.tgf` 先頭の `TEXTURE <フォント名>;` で別フォントの `.tga` を使い、
  同じ画像はフォント間で1回だけ読み込んで共有する（7フォントとも同じ日本語フォント画像のため）。
- `engine/render.h` / `engine/render/r_texture.cpp`（VRAM削減）: テクスチャフラグ `TF_ALPHA_ONLY` を追加。
  フォント画像（白＋透明度）を透明度だけの R8 にし、スウィズル `(1,1,1,R)` で読ませる。描画結果は RGBA と同一。
  2つの削減で、常用漢字入りフォント時の GPU メモリが約3.35GB → 約0.8GB になった（実測）。
- `ui_main.cpp`: `CallKeyHandler` で `OnChar` かつ 128 以上のコードポイントを UTF-8 にして Lua に渡す（IME入力対応）。
- `engine/render/r_main.cpp`: fmt 12 で廃止された `fmt::localtime` を `localtime_s` に置き換え。
- `CMakeLists.txt`: 新しい vcpkg に合わせて `sol2` → `sol2::sol2`、zlib の DLL 名に `z.dll` / `zd.dll` を追加。
- `vcpkg-configuration.json` のベースラインと `vcpkg` サブモジュールを `f9ffbaa46ad8e284b2b74919f7e0ba259564d424`（2026-05-31）に変更。
  `runtime/` の依存DLL（fmt v12、re2、z.dll など）はこの世代の版で、v2.5.3 同梱の vcpkg（fmt v10）でビルドすると起動できない。

## 手順

```powershell
git clone --branch v2.5.3 --recurse-submodules https://github.com/PathOfBuildingCommunity/PathOfBuilding-SimpleGraphic tools/simplegraphic-fork
git -C tools/simplegraphic-fork apply ../japanese-font-prototype/simplegraphic-ja.patch   # vcpkg サブモジュールの行は適用されない
git -C tools/simplegraphic-fork/vcpkg fetch --shallow-since=2026-05-01 origin master
git -C tools/simplegraphic-fork/vcpkg checkout f9ffbaa46ad8e284b2b74919f7e0ba259564d424
```

E: ドライブでは vcpkg が作る Python 仮想環境のシンボリックリンクが実行できず angle のビルドが `0xc00004bc` で失敗するため、コピー方式を強制する。

```powershell
$env:VIRTUALENV_COPIES = "1"; $env:VCPKG_KEEP_ENV_VARS = "VIRTUALENV_COPIES"
cmake -B tools/simplegraphic-fork/build -S tools/simplegraphic-fork -A x64 -G "Visual Studio 17 2022" --toolchain E:/Projects/PathOfBuilding-PoE2/tools/simplegraphic-fork/vcpkg/scripts/buildsystems/vcpkg.cmake
cmake --build tools/simplegraphic-fork/build --config Release --target SimpleGraphic
```

`--toolchain` は絶対パスで渡す（相対パスだとビルドディレクトリ基準で解決されて見つからない）。
cmake は VS 18 同梱のもの（`C:\Program Files\Microsoft Visual Studio\18\Community\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe`）を使った。

## 差し替え前の確認

- `dumpbin /imports` で新DLLの各インポートが `runtime/` の同名DLLのエクスポートに全てあることを確認する（fmt の `v12` 名前空間など）。
- `runtime/` を変えずに試すときは、`runtime` と `src` を丸ごとコピーした別フォルダ＋リポジトリ直下の `manifest.xml`（開発モード判定に必要）で起動する。
  ジャンクションはOSに「信頼されていないマウントポイント」として辿ってもらえず、ランチャーがインストール版のPoBを読みに行ってしまう。
