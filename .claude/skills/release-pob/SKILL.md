---
name: release-pob
description: 日本語化フォークの配布版 (ポータブル版 zip) を作り、release ブランチへの push と GitHub Releases への公開まで行う。利用者の PoB は release ブランチから自動更新される。
---

# /release-pob — 日本語化フォークの配布

引数にバージョンを渡せる (例: `/release-pob 0.23.1-jp.2`)。無ければ下の「バージョンの決め方」で決め、ユーザーに確認する。

## 仕組み (前提知識)

- PoB の自動更新 (`src/UpdateCheck.lua`) は、配布版の `manifest.xml` の `Source`
  (`https://raw.githubusercontent.com/ongaq/PathOfBuilding-PoE2-jp/{branch}/...`) から最新の `manifest.xml` を取り、
  ファイルごとの SHA1 を手元と比べて、違うファイルだけを置き換える。バージョン番号の大小は見ない。
- `{branch}` は配布版の `<Version branch="release">`。開発中のコミットを届けないため `dev` とは分けている。
- リポジトリの `manifest.xml` の `<Version>` には branch / platform が無い。この状態で動かすと開発者モード
  (自動更新停止) になる。branch / platform は配布版 zip の `manifest.xml` にだけ付ける。
- 配布版はポータブル版なので、ビルドや設定は exe と同じフォルダに保存され、公式版と混ざらない。初回起動は日本語。

## 手順

1. **状態の確認**
   - `git status` で、追跡中のファイルに未コミットの変更が無いことを確かめる。あればユーザーに聞く (勝手にコミットしない)。
   - 現在のブランチを確かめる (通常は `dev`)。

2. **バージョンの決め方** (引数が無いとき)
   - `manifest.xml` の `<Version number>` と `git tag -l "v*-jp.*"` を見る。
   - 形式は「公式の番号-jp.連番」。公式の番号が前回と同じなら連番を 1 上げ、upstream を取り込んで公式の番号が
     上がっていれば `-jp.1` から始める。決めた番号をユーザーに確認する。

3. **配布版を作る** (数十秒)

   ```powershell
   python tools/release/make_release.py --version <版>
   ```

   - HEAD を `git archive` で書き出し、その中で `update_manifest.py` を実行してハッシュとバージョンを更新する
     (未追跡のファイルは配布物に入らない)。
   - 更新した `manifest.xml` をコミットし (`配布版 <版> の manifest.xml を更新`)、`dist/PathOfBuilding-PoE2-JP-<版>.zip` を作る。
   - 試し作りだけなら `--no-commit` (未コミットの変更があっても作るなら `--allow-dirty` も)。

4. **動作確認**
   - zip をスクラッチパッドなどに展開し、`Path of Building-PoE2.exe` を起動する。
   - 開発者モードの表示が無く「更新を確認」ボタンがあること、日本語で表示されることを確かめる。
   - 確認後は起動した PoB を終了し、展開したフォルダを消す。

5. **公開** — 外部への公開なので、実行前に必ずユーザーの了承を取る
   - 配布用ブランチへ push (既存の利用者は次の起動時に自動更新される):

     ```powershell
     git push origin HEAD:release
     ```

   - 新しく使う人向けに zip を GitHub Releases に置く:

     ```powershell
     gh release create v<版> dist/PathOfBuilding-PoE2-JP-<版>.zip --target release --title v<版>
     ```

   - `raw.githubusercontent.com` はキャッシュのため、push 後数分は古い内容を返すことがある。

## upstream を取り込んでから配布するとき

1. `git fetch upstream` して `upstream/dev` をマージする。
   - `manifest.xml` は取得元の URL が衝突する。URL はこちら (`ongaq/PathOfBuilding-PoE2-jp`) を残す。
     ファイル一覧とハッシュは make_release.py が作り直すので、どちらでもよい。
   - `runtime/SimpleGraphic.dll` は ours (日本語対応のフォーク版)。
2. 新しいリーグや大型パッチの後は、ゲームデータとフォントを作り直す (`tools/japanese-font-prototype/GAME_DATA.md`)。
3. 起動して確認してから、上の手順で配布する。

## 注意

- upstream の `.github/workflows` (installer / release / manifest など) は公式リポジトリ向けで、フォークでは秘密鍵が無く失敗する。使わない。
- `update_manifest.py` は既存の `manifest.xml` の取得元 URL を引き継ぐようにしてある (フォークの変更)。
