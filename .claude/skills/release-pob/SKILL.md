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
- 更新の適用は 2 段階ある。Lua などのファイルは PoB 自身が置き換える。`part="runtime"` のファイル
  (exe・dll・フォント) は PoB が掴んでいるので、PoB が `Update.exe` を起動して終了し、`Update.exe` が置き換えて
  PoB を起動し直す。`Update.exe` と、それが読み込む `msvcr100.dll` は `manifest.cfg` の `[updater]` で配布物と
  manifest.xml に入れている (公式はインストーラーが置くので manifest に載せていない)。runtime 以外の part にして
  あるのは、1 段目で届けるため。0.23.1-jp.7 まではこの 2 つが配布物に無く、フォントを差し替えた jp.7 で
  「Update.exe が見つかりません」になった。

## 手順

1. **状態の確認**
   - `git status` で、追跡中のファイルに未コミットの変更が無いことを確かめる。あればユーザーに聞く (勝手にコミットしない)。
   - 現在のブランチを確かめる (通常は `dev`)。

2. **バージョンの決め方** (引数が無いとき)
   - `manifest.xml` の `<Version number>` と `git tag -l "v*-jp.*"` を見る。
   - 形式は「公式の番号-jp.連番」。公式の番号が前回と同じなら連番を 1 上げ、upstream を取り込んで公式の番号が
     上がっていれば `-jp.1` から始める。決めた番号をユーザーに確認する。

3. **変更履歴を用意する**
   - 前回の配布 (`git tag -l "v*-jp.*"` の最新) からのコミットを `git log <前回のタグ>..HEAD --oneline` で見て、
     利用者向けの変更点を日本語で 1 行ずつまとめ、ユーザーに確認する。開発用の変更 (ツール・スキル・手順書) は載せない。
   - `changelog.txt` の先頭に、前回の配布から増えた公式の英語の項目 (`VERSION[0.24.0]` など) があれば日本語に訳して
     コミットする (ユーザーの了承を取ってから)。訳し方は既存の訳した項目に合わせる:
     - 見出しは「--- 新機能 ---」「--- クラッシュの修正 ---」「--- 計算の修正 ---」「--- 動作の修正 ---」「--- 画面 ---」
       「--- 精度の向上 ---」など。
     - アイテム・スキル・パッシブの名前はゲーム内の日本語名 (`src/Data/Lang/ja.lua`、`ja_game.lua`、
       `src/Data/TradeItemNamesJa.lua`) を使う。見つからない名前は英語のまま残す。
     - 末尾の貢献者名は「（名前）」の形で残す。
   - jp 版の項目は次の手順で make_release.py が足すので、手で書かない。

4. **配布版を作る** (数十秒)

   ```powershell
   python tools/release/make_release.py --version <版> --note "変更点1" --note "変更点2"
   ```

   - HEAD を `git archive` で書き出し、`changelog.txt` の先頭に `VERSION[<版>][今日の日付]` と変更点を足してから、
     `update_manifest.py` でハッシュとバージョンを更新する (未追跡のファイルは配布物に入らない)。
   - PoB の更新ポップアップは `changelog.txt` を上から読み、利用者が使っている版の項目で止める。
     jp 版の項目が無いと公式の過去の版がすべて並ぶので、jp 版は必ず項目を足す。
   - 更新した `manifest.xml` と `changelog.txt` をコミットし (`配布版 <版> の manifest.xml と変更履歴を更新`)、
     `dist/PathOfBuilding-PoE2-JP-<版>.zip` と、GitHub Releases の説明文 `dist/release-notes-<版>.md` を作る。
   - 試し作りだけなら `--no-commit` (未コミットの変更があっても作るなら `--allow-dirty` も)。

5. **動作確認**
   - zip をスクラッチパッドの決まったフォルダ (例: `pobrel`) に展開し、`Path of Building-PoE2.exe` を起動する
     (手順 7 でも同じフォルダを使う)。
   - 画面操作の許可 (`request_access`) は、展開した後・**起動する前**に求める。PoB は最大化で前面に出るので、
     起動後に求めると Claude Desktop の許可の確認が隠れて、ユーザーが気づけない。手順 7 で起動するときも同じ。
     - **許可が下りる前に PoB を起動しない。** 最小化で起動しても PoB は前面に出て、許可の確認を隠す。
     - この順番は `.claude/hooks/pob-launch-guard.mjs` が守らせる (`.claude/settings.local.json` で登録、どちらも git の対象外)。
       PoB を起動するコマンドは実行前に必ず許可を求め、確認用の PoB が動いている間は `request_access`・
       `request_full_control`・`AskUserQuestion` を止める。止められたら、別の書き方で避けずに PoB を通常終了する。
     - まだ一度も起動していない exe のパスで `request_access` を呼ぶと「インストールされていない」と返り、
       許可の確認が出ない (0.26.0-jp.1 で確認)。そのときは起動せずに止まり、どうするかをユーザーに聞く。
     - 一度許可が下りたパスは、そのセッションの間は残る。起動のたびに `list_granted_applications` で
       展開先の exe が許可されていることを確かめてから起動する。展開先を変えないのはこのため。
   - PoB の画面 (ボタン) は、裏からのクリック (`app_click`) を受け付けない。画面を撮るのは裏からでもできるが、
     「情報」や「更新を適用」を押すには、押す手順を伝えてから `request_full_control` で画面全体の操作を求める。
     **これも PoB を終了した状態で求め、承認されてから起動し直す。** PoB が全画面で前面にあると、アプリの許可と
     同じように確認が隠れる (0.27.0-jp.1 で指摘された)。承認は `release_full_control` を呼ぶまで残る。
     画面全体の操作は、最後のクリックが済んだら `release_full_control` で返す。
   - 開発者モードの表示が無く、起動時の更新確認 (「確認中…」→「ダウンロード中」) が動くこと、日本語で
     表示されることを確かめる。
   - 公開前は「更新があります」「更新を適用」と出るが、適用しない (リモートの release はまだ前の版なので、適用すると古くなる)。
     ダウンロードが終わっても、裏にある PoB は描画が止まって「ダウンロード中 52/52」のように見えることがある。
     展開先の `Update` フォルダにファイルがそろっていれば、撮り直すと表示が進む。
   - 起動時の更新確認は、リモートの `changelog.txt` で手元のファイルを上書きする。公開前の「情報」には前の版の
     変更履歴が出るので、この版の項目の確認は公開後に行う (手順 7)。
   - 確認後は起動した PoB を終了し、展開したフォルダを消す。裏にある PoB はウィンドウを閉じる指示
     (`CloseMainWindow`) に応じないことがある。保存するものが無ければ、
     展開したフォルダの exe の PID を確かめ、その PID だけを `Stop-Process` で終了してよい (名前の部分一致で選ぶと、
     ユーザーが使っている PoB まで落とす)。
     展開したフォルダは `pobrel\PathOfBuilding-PoE2-JP` を名指しで消す (`pobrel\*` のようなワイルドカード指定は
     削除の保護で止められる)。

6. **公開** — 外部への公開なので、実行前に必ずユーザーの了承を取る
   - 配布用ブランチへ push (既存の利用者は次の起動時に自動更新される):

     ```powershell
     git push origin HEAD:release
     ```

   - 新しく使う人向けに zip を GitHub Releases に置く。タグは git で push してから、そのタグでリリースを作る:

     ```powershell
     git tag v<版>
     git push origin v<版>
     gh release create v<版> dist/PathOfBuilding-PoE2-JP-<版>.zip --repo ongaq/PathOfBuilding-PoE2-jp --verify-tag --title v<版> --notes-file dist/release-notes-<版>.md
     ```

     - `--repo` は必ず付ける。付けないと gh はフォーク元 (PathOfBuildingCommunity/PathOfBuilding-PoE2) を対象にする。
     - `--target release` でタグを gh に作らせると、「workflow 権限が必要」で失敗することがある。

   - `raw.githubusercontent.com` はキャッシュ (`max-age=300`) のため、push 後 5 分ほどは古い内容を返すことがある。
     キャッシュは配信サーバーごと、圧縮の有無ごとに別で、同じ URL でも返る版がばらつく。

7. **公開後の確認**
   - **配信キャッシュが入れ替わるまで待つ。** release の push から 5 分以上たち、かつ
     `https://raw.githubusercontent.com/ongaq/PathOfBuilding-PoE2-jp/release/manifest.xml` と `changelog.txt` が、
     PoB と同じく `Accept-Encoding: gzip` 付き・キャッシュ回避 (`?t=…`) なしの取得で、何回続けてもこの版を返すことを確かめる。
     - キャッシュ回避付きや非圧縮の取得だけで確かめると、圧縮版のキャッシュが古いまま見落とす。
       0.23.1-jp.9 では push の 1〜2 分後に前の版の PoB が「更新はありません」と出し、changelog.txt も前の版で
       上書きされた。5 分後に「更新を確認」を押し直すと見つかった。
     - 待たずに確かめて「更新はありません」と出たら、時間をおいて「更新を確認」を押し直す。
       利用者も同じで、公開直後に起動した人はその回は更新が見つからず、次の起動で更新される。
   - zip を展開し直して起動し、「更新があります」が出ないこと、「情報」の変更履歴の先頭にこの版の項目が日本語で
     出ることを確かめる。手順 5 で起動したフォルダは changelog.txt が上書きされているので、消してから展開し直す。
   - **前の版からの更新の適用も確かめる。** `dist` にある前の版の zip を展開して起動し、
     「更新があります」が出たら「更新を適用」→「更新する」を押す。エラーが出ずに PoB が起動し直り、
     バージョンがこの版になって「更新を確認」に戻ることを見る。新しい zip の起動だけでは、既存の利用者が通る
     経路を確かめたことにならない。runtime のファイル (exe・dll・フォント) を変えた版では必ず行う。
   - 展開先は手順 5 から通して 1 つのフォルダ (例: スクラッチパッドの `pobrel`) を使い回し、確認のたびに中身を消して
     展開し直す。画面操作の許可は実行ファイルのパスごとなので、フォルダを変えると許可を取り直すことになる。
   - 確認後は PoB を終了し、展開したフォルダを消す。

## upstream を取り込んでから配布するとき

1. `git fetch upstream` して `upstream/dev` をマージする。
   - `manifest.xml` は取得元の URL が衝突する。URL はこちら (`ongaq/PathOfBuilding-PoE2-jp`) を残す。
     ファイル一覧とハッシュは make_release.py が作り直すので、どちらでもよい。
   - `runtime/SimpleGraphic.dll` は ours (日本語対応のフォーク版)。
   - `changelog.txt` は先頭で衝突する。公式の新しい項目 (theirs) を一番上に置き、その下にこちらの jp 版の項目と
     訳した項目を残す。新しい順 (公式 0.24.0 → 0.23.1-jp.2 → 0.23.1-jp.1 → 0.23.1 …) になればよい。
     jp 版の項目を消すと、利用者の更新ポップアップが止まる場所を失い、過去の版がすべて並んでしまう。
2. 新しいリーグや大型パッチの後は、ゲームデータとフォントを作り直す (`tools/japanese-font-prototype/GAME_DATA.md`)。
3. 起動して確認してから、上の手順で配布する (公式の新しい項目の訳は手順 3 で行う)。

## 注意

- upstream の `.github/workflows` (installer / release / manifest など) は公式リポジトリ向けで、フォークでは秘密鍵が無く失敗する。使わない。
- `update_manifest.py` は既存の `manifest.xml` の取得元 URL を引き継ぐようにしてある (フォークの変更)。
