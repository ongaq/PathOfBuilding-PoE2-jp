# Path of Building 2 日本語版（非公式）

Path of Exile 2のビルドプランナー[Path of Building Community（PoE2版）](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2)を、日本語で使えるようにした非公式のフォークです。公式のプロジェクトとは関係がないため、このフォークで見つけた不具合を公式に報告しないでください。

## 日本語になっているところ

- 画面の表示（タブ、ボタン、設定、サイドバーの数値、計算の内訳のツールチップなど）
- アイテム名（ユニーク名とベースタイプ）、modの効果、フレーバーテキスト
- スキルジェムの名前と説明、パッシブの名前と効果
- ビルド名・フォルダ名の日本語入力（IMEに対応）

レア/マジックアイテムの固有名は英語のままです。

## ダウンロードと起動

1. [Releases](https://github.com/ongaq/PathOfBuilding-PoE2-jp/releases)から、最新の`PathOfBuilding-PoE2-JP-<版>.zip`をダウンロードします。
2. 好きな場所に展開し、`Path of Building-PoE2.exe`を起動します。

- インストールの要らないポータブル版です。ビルドや設定は展開したフォルダに保存されるので、公式版と混ざりません。
- 初めて起動したときは日本語で表示されます。英語に戻すときは「オプション」の「言語」で切り替えます。
- 版の番号は「公式の番号-jp.連番」です（例：`0.23.1-jp.2`は公式0.23.1をもとにした2回目の配布）。

## 更新

起動すると自動で更新を確認し、新しい版があればダウンロードします。左下の「更新を適用」を押し、変更履歴のポップアップで「更新する」を押すと適用されます。更新はこのフォークから届き、公式版の更新が直接届くことはありません。

## 開発者向け

- リポジトリから直接動かすときは`runtime/Path{space}of{space}Building-PoE2.exe`を起動します。この場合は自動更新しません。
- 配布の手順は`.claude/skills/release-pob/SKILL.md`（Claude Codeの`/release-pob`）にまとめています。
- 日本語のフォントやゲームデータの作り直しは`tools/japanese-font-prototype`を参照してください。

以下は公式のREADMEです。

---

# Path of Building 2 Community
## Welcome to Path of Building 2, an offline build planner for Path of Exile 2!

<p float="middle">
  <img alt="Tree tab" src="https://github.com/user-attachments/assets/225bf25f-1ac4-4639-b280-565a24d2a2fc" width="48%" />
  <img alt="Items tab" src="https://github.com/user-attachments/assets/de8e6dc0-1e1a-46c5-b8a4-18877e67d48d" width="48%" />
</p>

## Download
Head over to the [Releases](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/releases) page to download the install wizard or portable zip.

## Features
* Comprehensive offence + defence calculations:
  * Calculate your skill DPS, damage over time, life/mana/ES totals and much more!
  * Can factor in auras, buffs, charges, curses, monster resistances and more, to estimate your effective DPS
  * Also calculates life/mana reservations
  * Shows a summary of character stats in the side bar, as well as a detailed calculations breakdown tab which can show you how the stats were derived
  * Supports all skills and support gems, and most passives and item modifiers
    * Throughout the program, supported modifiers will show in blue and unsupported ones in red
  * Full support for minions
  * Support for party play and support builds
* Passive skill tree planner:
  * Support for jewels including most radius/conversion and timeless jewels
  * Features alternate path tracing (mouse over a sequence of nodes while holding shift, then click to allocate them all)
  * Fully integrated with the offence/defence calculations; see exactly how each node will affect your character!
  * Can import PathOfExile.com and PoEPlanner.com passive tree links; links shortened with PoEURL.com also work
* Skill planner:
  * Add any number of main or supporting skills to your build
  * Supporting skills (auras, curses, buffs) can be toggled on and off
  * Automatically applies Socketed Gem modifiers from the item a skill is socketed into
  * Automatically applies support gems granted by items
* Item planner:
  * Add items from in game by copying and pasting them straight into the program!
  * Automatically adds quality to non-corrupted items
  * Search the trade site for the most impactful items
  * Fully integrated with the offence/defence calculations; see exactly how much of an upgrade a given item is!
  * Contains a searchable database of all uniques that are currently in game (and some that aren't yet!)
    * You can choose the modifier rolls when you add a unique to your build
    * Includes all league-specific items and legacy variants
  * Features an item crafting system:
    * You can select from any of the game's base item types
    * You can select prefix/suffix modifiers from lists
    * Custom modifiers can be added, with Master and Essence modifiers available
  * Also contains a database of rare item templates:
    * Allows you to create rare items for your build to approximate the gear you will be using
    * Choose which modifiers appear on each item, and the rolls for each modifier, to suit your needs
    * Has templates that should cover the majority of builds
* Other features:
  * You can import passive tree, items, and skills from existing characters
  * Share builds with other users by generating a share code
  * Automatic updating; most updates will only take a couple of seconds to apply

## Changelog
You can find the full version history [here](CHANGELOG.md).

## Contribute
You can find instructions on how to contribute code and bug reports [here](CONTRIBUTING.md).

## Licence
[MIT](https://opensource.org/licenses/MIT)

For 3rd-party licences, see [LICENSE](LICENSE.md).
The licencing information is considered to be part of the documentation.
