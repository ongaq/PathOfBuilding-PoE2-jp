# ゲームクライアントからの日本語データ生成

日本語化に使う次のデータは、PoE2 クライアントのファイルから生成する（以前はトレードサイトの API から作っていた）。

| 生成物 | 内容 | 元データ |
|---|---|---|
| `src/Data/Lang/ja_stats_game.lua` | 効果文の英日パターン | `stat_descriptions.csd`・ジェム/スキル/パッシブ用の `.csd`・スキル個別の `specific_skill_stat_descriptions/*.csd` |
| `src/Data/TradeItemNamesJa.lua` | ユニーク名・ベースタイプ・レア名の単語（レア名の日本語表示と、日本語のアイテム文を取り込むときに英語へ戻すのに使う）・接辞名（PoB のモッドデータ `src/Data/Mod*.lua` が持つ分）・カタリスト品質の種類（「品質 (アタックモッド)」） | `Words`（Wordlist 6、レア名は 1・2）/ `BaseItemTypes` / `Mods` / `AlternateQualityTypes` |
| `src/Data/Lang/ja_game.lua` | フレーバーテキスト（ID 別）・スキル名・パッシブ名・ジェムの説明文/タグ/分類/効果の段落名/武器の条件・モッドのタグ名 | `FlavourText` / `ActiveSkills` / `PassiveSkills` / `GemEffects` / `GemTags` / `SupportGemFamily` / `GrantedEffectLabels` / `ActiveSkillWeaponRequirement`→`ClientStrings` / `Tags` |

`ja.lua`（手作業の UI 訳など）と `ja_ui.lua`（PoB 独自の文言の手訳）はこの手順では変わらない。

## 1. 展開ツールのビルド（初回のみ）

ゲームのバンドルは Oodle 圧縮なので、PoB 本家の書き出し機能と同じ zao/ooz の `bun_extract_file` を使う。
`tools/ooz` は git 管理外（`.git/info/exclude`）。

```powershell
git clone --depth 1 --recurse-submodules https://github.com/zao/ooz tools/ooz
cmake -B tools/ooz/build -S tools/ooz -A x64
cmake --build tools/ooz/build --config Release
```

`bun_extract_file.exe` は同じフォルダの `libooz.dll` を読み込むので、全ターゲットをビルドする。

## 2. 生成

```powershell
python tools/japanese-font-prototype/import_game_data.py
```

- インストール先が違うときは `--game-dir "D:/.../Path of Exile 2"` を付ける。
- 取り出したファイルは `tools/japanese-font-prototype/gamedata/`（git 管理外）に置かれる。`--no-extract` で再利用できる。
- 今のクライアントに無い旧ユニークの名前は、既存の `TradeItemNamesJa.lua` の訳を引き継ぐ。
- 接辞名は、同じ英語名でもモッドによって日本語名が違うものがある（`Flaming` は「燃え立つ」と「炎の」）。`affix` に英語名ごとの多数派を、`affixByMod` に多数派と違うモッドだけをモッド ID で入れる。接辞名は `Heavy` のような一般の語が多いので、ふつうの訳の表には入れず、`Localization.lua` が mod の選択肢・接辞のツールチップ・マジックアイテムの名前でだけ引く。

## 3. フォントの再生成

新しい文字（フレーバーテキストの漢字など）が増えるので、フォントも作り直して `runtime/SimpleGraphic/Fonts/` に置く。

```powershell
cd tools/japanese-font-prototype
python gen_japanese_font.py --name "Liberation Sans" --all-fonts
```

- Pillow が必要（`pip install pillow`）。numpy は任意で、あれば書き出しが速くなる（無くても同じファイルができる）。
- 出力先は `tools/japanese-font-prototype/output/`（git 管理外）。できた `.tgf` と `.tga` を `runtime/SimpleGraphic/Fonts/` に上書きする。

## 効果文パターンの作り方（import_game_stat_descriptions.py）

- `.csd` の各 description で、英語と日本語の行を条件（`1|#` など）で対応させ、`{n}` を数値の差し込み位置にする。
- 日本語の `{k}` は「英語の文中で k 番目の `#`」を指す（値の並び順が言語で違うため）。`Localization.lua` が解釈する。
- 複数行の効果文は PoB が 1 行ずつ描くので行ごとに分ける。値の行が英日で別の行にあるときは、値のある行どうし・残りの行どうしを対応させる。
- `.csd` に無いもの:
  - スキル別のレベル上昇（`# to Level of all <スキル> Skills`）は、スキル名・ジェム名から同じ書式で組み立てる。
  - 範囲ジュエルの「(Notable|Small) Passive Skills in Radius also grant <効果文>」と「Grants Skill: <スキル>」は `Localization.lua` が表示時に組み立てる。
