"""PoE2 クライアントから日本語化データを生成する（トレードサイト由来データの置き換え）。

1. bun_extract_file（zao/ooz をビルドしたもの）でゲームのバンドルから必要なファイルを取り出す
2. 次のファイルを生成する
   - src/Data/Lang/ja_stats_game.lua : 効果文の英日パターン（stat_descriptions.csd 由来）
   - src/Data/TradeItemNamesJa.lua   : ユニーク名・ベースタイプ・接辞名の英日対応（Words / BaseItemTypes / Mods 由来）
   - src/Data/Lang/ja_game.lua       : フレーバーテキスト（ID 別）・スキル名・モッドのタグ名など

使い方:
    python tools/japanese-font-prototype/import_game_data.py
    python tools/japanese-font-prototype/import_game_data.py --game-dir "D:/Games/Path of Exile 2"

zao/ooz のビルド手順は SIMPLEGRAPHIC_BUILD.md と同じフォルダの GAME_DATA.md を参照。
"""
from __future__ import annotations

import argparse
import re
import subprocess
from collections import Counter
from pathlib import Path

import import_game_stat_descriptions as statdesc
from gamedat import DatFile, load_pair

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
NAMES_OUT = ROOT / "src" / "Data" / "TradeItemNamesJa.lua"
GAME_OUT = ROOT / "src" / "Data" / "Lang" / "ja_game.lua"

DEFAULT_GAME_DIR = Path(r"E:\SteamLibrary\steamapps\common\Path of Exile 2")
DEFAULT_EXTRACTOR = ROOT / "tools" / "ooz" / "build" / "Release" / "bun_extract_file.exe"
DEFAULT_CACHE = HERE / "gamedata"

CSD_FILES = [
    "data/statdescriptions/stat_descriptions.csd",
    "data/statdescriptions/advanced_mod_stat_descriptions.csd",
    # ジェム・スキル・パッシブのツールチップ用
    "data/statdescriptions/gem_stat_descriptions.csd",
    "data/statdescriptions/skill_stat_descriptions.csd",
    "data/statdescriptions/meta_gem_stat_descriptions.csd",
    "data/statdescriptions/active_skill_gem_stat_descriptions.csd",
    "data/statdescriptions/passive_skill_stat_descriptions.csd",
]
# スキル個別の stat description (数百ファイル) は正規表現でまとめて取り出す
CSD_REGEX = r"^data/statdescriptions/specific_skill_stat_descriptions/.*\.csd$"
DAT_TABLES = [
    "words", "baseitemtypes", "flavourtext", "activeskills", "passiveskills",
    "gemeffects", "gemtags", "supportgemfamily", "grantedeffectlabels", "clientstrings", "mods",
    "alternatequalitytypes", "tags",
]
# 英語版しか無い表 (日本語の文字列は参照先の表から引く)
DAT_TABLES_EN_ONLY = ["activeskillweaponrequirement"]

UNIQUE_WORDLIST = 6  # Words.Wordlist のうちユニーク名の区分
# レアアイテムの名前は「前の語 + 後ろの語」の組み合わせ (日本語版は空白なしでつなぐ)
RARE_PREFIX_WORDLIST = 1
RARE_SUFFIX_WORDLIST = 2


def extract(game_dir: Path, extractor: Path, cache: Path) -> None:
    files = list(CSD_FILES)
    for t in DAT_TABLES:
        files += [f"data/balance/{t}.datc64", f"data/balance/japanese/{t}.datc64"]
    files += [f"data/balance/{t}.datc64" for t in DAT_TABLES_EN_ONLY]
    cache.mkdir(parents=True, exist_ok=True)
    # libooz.dll を同じフォルダから読み込ませるため、展開ツールのフォルダで実行する
    subprocess.run(
        [str(extractor), "extract-files", str(game_dir), str(cache), *files],
        cwd=extractor.parent, check=True,
    )
    subprocess.run(
        [str(extractor), "extract-files", "--regex", str(game_dir), str(cache), CSD_REGEX],
        cwd=extractor.parent, check=True,
    )


def csd_paths(cache: Path) -> list[Path]:
    """取り出した .csd の一覧 (CSD_FILES の順、その後にスキル個別のもの)。"""
    paths = [cache / p for p in CSD_FILES]
    paths += sorted((cache / "data" / "statdescriptions" / "specific_skill_stat_descriptions").rglob("*.csd"))
    return [p for p in paths if p.exists()]


def lua_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def translated(e: str, j: str) -> bool:
    """英語 e に対する日本語 j が訳として使えるか。

    クライアントの日本語データには、まだ訳されていない行が "[DNT] Caged Mammoth" や
    "[DNT-UNUSED] Todo" のような仮の文字列で入っている。英語のままより悪いので使わない。
    """
    return bool(e and j and e != j and "DNT" not in j.upper())


def read_existing_names() -> tuple[dict, dict]:
    """既存の TradeItemNamesJa.lua を読む（今のクライアントに無い旧ユニークの訳を引き継ぐため）。"""
    if not NAMES_OUT.exists():
        return {}, {}
    text = NAMES_OUT.read_text(encoding="utf-8")
    i = text.find("type = {")
    # type の後ろにはレア名の単語表が続く (名前・ベースタイプではないので引き継がない)
    j = text.find("rarePrefix = {")
    if j < 0:
        j = len(text)
    pat = r'\["((?:[^"\\]|\\.)*)"\] = "((?:[^"\\]|\\.)*)"'

    def unescape(s: str) -> str:
        return re.sub(r"\\(.)", lambda m: "\n" if m.group(1) == "n" else m.group(1), s)

    def read(part: str) -> dict:
        pairs = ((unescape(k), unescape(v)) for k, v in re.findall(pat, part))
        return {k: v for k, v in pairs if translated(k, v)}

    return read(text[:i]), read(text[i:j])


def pob_affixes() -> dict[str, str]:
    """PoB のモッドデータ (src/Data/Mod*.lua) が持つ、モッド ID → 接辞名 (英語)。"""
    pat = re.compile(r'^\s*\["([^"]+)"\] = \{ (?:type = "\w+", )?affix = "([^"]+)"', re.M)
    out: dict[str, str] = {}
    for f in sorted((ROOT / "src" / "Data").glob("Mod*.lua")):
        for mod_id, affix in pat.findall(f.read_text(encoding="utf-8")):
            out.setdefault(mod_id, affix)
    return out


def gen_affixes(cache: Path) -> tuple[dict[str, str], dict[str, str]]:
    """接辞名 (「蛮人の」など) の英日対応。PoB が持つモッドの分だけ出す。

    同じ英語名でも、モッドによって日本語名が違うものがある ("Flaming" は「燃え立つ」と「炎の」)。
    英語名 → 日本語名は多数派を入れ、多数派と違うモッドだけをモッド ID → 日本語名で別に持つ。
    """
    en, ja = load_pair(cache, "mods")
    by_id: dict[str, tuple[str, str]] = {}
    for i in range(en.row_count):
        e, j = en.string(i, "Name").strip(), ja.string(i, "Name").strip()
        # 作りかけのモッドは名前に "FIX ME" が入っている
        if translated(e, j) and "FIX ME" not in e and "FIX ME" not in j:
            by_id[en.string(i, "Id")] = (e, j)
    used: dict[str, tuple[str, str]] = {}
    votes: dict[str, Counter] = {}
    for mod_id, affix in pob_affixes().items():
        hit = by_id.get(mod_id)
        if hit and hit[0] == affix:
            used[mod_id] = hit
            votes.setdefault(affix, Counter())[hit[1]] += 1
    affix_ja = {e: min(c.items(), key=lambda kv: (-kv[1], kv[0]))[0] for e, c in votes.items()}
    by_mod = {mod_id: j for mod_id, (e, j) in used.items() if affix_ja[e] != j}
    return affix_ja, by_mod


def gen_quality_types(cache: Path) -> dict[str, str]:
    """カタリスト品質の種類。"Quality (Attack Modifiers)" の括弧の中 → 日本語の見出し全体 ("品質 (アタックモッド)")。

    日本語の見出しは種類によって空白の有無が違う ("品質(防御力モッド)") ので、ゲームの文言のまま持つ。
    宝飾品用とジュエル用で同じ文言が 2 組あるが、英日の組は同じ。
    """
    en, ja = load_pair(cache, "alternatequalitytypes")
    out: dict[str, str] = {}
    for i in range(en.row_count):
        m = re.fullmatch(r"Quality \((.+)\)", en.string(i, "Description").strip())
        j = ja.string(i, "Description").strip()
        if not (m and j.startswith("品質")):
            continue
        if out.get(m.group(1), j) != j:
            raise ValueError(f"alternatequalitytypes: {m.group(1)} has two Japanese texts ({out[m.group(1)]} / {j})")
        out[m.group(1)] = j
    return out


def renamed_uniques() -> dict[str, str]:
    """クライアントのデータの版より後に改名されたユニーク (旧英語名 → 新英語名)。PoB の data.renamedUniques から読む。"""
    text = (ROOT / "src" / "Modules" / "Data.lua").read_text(encoding="utf-8")
    m = re.search(r"data\.renamedUniques = \{(.*?)\n\}", text, re.S)
    return dict(re.findall(r'\["([^"]+)"\] = "([^"]+)"', m.group(1))) if m else {}


# 手元のクライアントのデータではまだ "[DNT] …" のままで、日本語版トレードサイトには訳があるユニーク
TRADE_SITE_NAMES = {"Caged Mammoth": "檻に入れられたマンモス"}


def gen_names(cache: Path) -> tuple[int, int, int, int, int]:
    old_name, old_type = read_existing_names()
    names: dict[str, str] = {}
    en, ja = load_pair(cache, "words")
    for i in range(en.row_count):
        if en.int(i, "Wordlist") != UNIQUE_WORDLIST:
            continue
        e, j = en.string(i, "Text"), ja.string(i, "Text2")
        if translated(e, j):
            names.setdefault(e, j)
    # レア名の単語。レア名の日本語表示と、日本語のアイテム文を取り込むときに名前を英語へ戻すのに使う
    rare: dict[int, dict[str, str]] = {RARE_PREFIX_WORDLIST: {}, RARE_SUFFIX_WORDLIST: {}}
    for i in range(en.row_count):
        words = rare.get(en.int(i, "Wordlist"))
        if words is None:
            continue
        e, j = en.string(i, "Text").strip(), ja.string(i, "Text2").strip()
        if translated(e, j):
            words.setdefault(e, j)
    types: dict[str, str] = {}
    en, ja = load_pair(cache, "baseitemtypes")
    for i in range(en.row_count):
        e, j = en.string(i, "Name"), ja.string(i, "Name")
        if translated(e, j):
            types.setdefault(e, j)
    affix_ja, affix_by_mod = gen_affixes(cache)
    quality_types = gen_quality_types(cache)
    legacy = 0
    for k, v in old_name.items():
        if k not in names:
            names[k] = v
            legacy += 1
    # 改名されたユニークは新しい英語名で持つ。両方残すと、日本語名から英語名へ一意に戻せなくなる
    for old, new in renamed_uniques().items():
        if old in names:
            names.setdefault(new, names[old])
            del names[old]
    for k, v in TRADE_SITE_NAMES.items():
        names.setdefault(k, v)
    for k, v in old_type.items():
        if k not in types:
            types[k] = v
            legacy += 1

    lines = [
        "-- Path of Building",
        "--",
        "-- Data: TradeItemNamesJa",
        "-- フォーク専用: アイテム名(name = ユニーク名)・ベースタイプ(type)の英語→日本語対応表。",
        "-- rarePrefix / rareSuffix はレア名の前の語・後ろの語 (レア名の日本語表示と、日本語のアイテム文の取り込みで英語に戻すのに使う)。",
        "-- affix は接辞名 (PoB のモッドデータが持つ分)。同じ英語名に日本語名が複数あるときは多数派を入れ、",
        "-- 多数派と違うモッドだけを affixByMod (モッド ID → 日本語名) に入れてある。",
        "-- qualityType はカタリスト品質の種類 (\"Quality (Attack Modifiers)\" の括弧の中 → 日本語の見出し全体)。",
        "-- アイテム名の日本語表示と、日本語版トレードサイトの検索URL生成に使う。",
        "-- tools/japanese-font-prototype/import_game_data.py が PoE2 クライアント (Words / BaseItemTypes / Mods / AlternateQualityTypes) から生成。",
        "-- 今のクライアントに無い旧ユニークは、以前の表の訳を引き継いでいる。手で編集しないこと。",
        "--",
        "return {",
        "\tname = {",
    ]
    lines += [f"\t\t[{lua_str(k)}] = {lua_str(names[k])}," for k in sorted(names)]
    lines += ["\t},", "\ttype = {"]
    lines += [f"\t\t[{lua_str(k)}] = {lua_str(types[k])}," for k in sorted(types)]
    for key, wordlist in (("rarePrefix", RARE_PREFIX_WORDLIST), ("rareSuffix", RARE_SUFFIX_WORDLIST)):
        lines += ["\t},", f"\t{key} = {{"]
        lines += [f"\t\t[{lua_str(k)}] = {lua_str(rare[wordlist][k])}," for k in sorted(rare[wordlist])]
    for key, table in (("affix", affix_ja), ("affixByMod", affix_by_mod), ("qualityType", quality_types)):
        lines += ["\t},", f"\t{key} = {{"]
        lines += [f"\t\t[{lua_str(k)}] = {lua_str(table[k])}," for k in sorted(table)]
    lines += ["\t},", "}"]
    NAMES_OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(names), len(types), legacy, len(affix_ja), len(affix_by_mod)


def read_existing_game() -> dict:
    """既存の ja_game.lua の skills / passives / strings / flavour を読む（今のクライアントに無い訳を引き継ぐため）。"""
    if not GAME_OUT.exists():
        return {}
    lstr = r'"((?:[^"\\]|\\.)*)"'

    def unescape(s: str) -> str:
        return re.sub(r"\\(.)", lambda m: "\n" if m.group(1) == "n" else m.group(1), s)

    out: dict = {}
    section = None
    for line in GAME_OUT.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\t(\w+) = \{$", line)
        if m:
            section = m.group(1)
            out[section] = {}
            continue
        if section is None:
            continue
        if section == "flavour":
            m = re.match(r"^\t\t\[" + lstr + r"\] = \{ (.*) \},$", line)
            if m:
                out[section][unescape(m.group(1))] = [unescape(s) for s in re.findall(lstr, m.group(2))]
        else:
            m = re.match(r"^\t\t\[" + lstr + r"\] = " + lstr + r",$", line)
            if m:
                out[section][unescape(m.group(1))] = unescape(m.group(2))
    return out


def gen_game(cache: Path) -> tuple[int, int, int, int, int, int]:
    flavour: dict[str, list[str]] = {}
    flavour_id_by_text: dict[str, str] = {}
    en, ja = load_pair(cache, "flavourtext")
    for i in range(en.row_count):
        fid, e, j = en.string(i, "Id"), en.string(i, "Text"), ja.string(i, "Text")
        if fid and translated(e, j):
            flavour[fid] = [l for l in j.replace("\r\n", "\n").split("\n")]
            flavour_id_by_text.setdefault(e.replace("\r\n", "\n").strip(), fid)
    # ジェムのフレーバーテキスト: PoB の Data/Skills は英語の行だけを持ち id が無いので、英語の全文から id を引けるようにする
    gem_flavour: dict[str, str] = {}
    lua_string = re.compile(r'"((?:[^"\\]|\\.)*)"')
    for path in sorted((ROOT / "src" / "Data" / "Skills").glob("*.lua")):
        for line in path.read_text(encoding="utf-8").splitlines():
            m = re.match(r"\s*flavourText = \{(.*)\},?\s*$", line)
            if not m:
                continue
            key = "\n".join(re.sub(r"\\(.)", r"\1", s) for s in lua_string.findall(m.group(1)))
            fid = flavour_id_by_text.get(key.strip())
            if fid:
                gem_flavour[key] = fid
    skills: dict[str, str] = {}
    en, ja = load_pair(cache, "activeskills")
    for i in range(en.row_count):
        e, j = en.string(i, "DisplayName"), ja.string(i, "DisplayName")
        if translated(e, j):
            skills.setdefault(e, j)
    passives: dict[str, str] = {}
    en, ja = load_pair(cache, "passiveskills")
    for i in range(en.row_count):
        e, j = en.string(i, "Name"), ja.string(i, "Name")
        if translated(e, j):
            passives.setdefault(e, j)
    # ジェムのツールチップに出る文字列 (説明文・タグ・サポートの分類)。[A|B] のマークアップは PoB と同じく外す
    strings: dict[str, str] = {}
    # 武器の条件 ("Any Melee Martial Weapon" など) は ClientStrings の行を指している
    cs_en, cs_ja = load_pair(cache, "clientstrings")
    req = DatFile(cache / "data" / "balance" / "activeskillweaponrequirement.datc64")
    for i in range(req.row_count):
        k = req.key(i, "String")
        if k is not None and k < cs_en.row_count:
            e, j = cs_en.string(k, "Text"), cs_ja.string(k, "Text")
            if translated(e, j):
                strings.setdefault(statdesc.strip_markup(e), statdesc.strip_markup(j))
    for table, cols in (("gemeffects", ("Description",)), ("activeskills", ("Description",)),
                        ("gemtags", ("Name",)), ("supportgemfamily", ("Name",)),
                        ("grantedeffectlabels", ("Label",))):
        en, ja = load_pair(cache, table)
        for i in range(en.row_count):
            for col in cols:
                e = statdesc.strip_markup(en.string(i, col)).replace("\r", "")
                j = statdesc.strip_markup(ja.string(i, col)).replace("\r", "")
                if translated(e, j):
                    strings.setdefault(e, j)
    # モッドのタグ (Mods の ImplicitTags) の表示名。表示名の無いタグ (physical_damage など) は内部用で載せない
    mod_tags: dict[str, str] = {}
    en, ja = load_pair(cache, "tags")
    for i in range(en.row_count):
        tid, j = en.string(i, "Id"), ja.string(i, "DisplayText")
        if tid and j and "DNT" not in j.upper():
            mod_tags[tid] = j

    # 今のクライアントから消えたスキル名・パッシブ名・文字列・フレーバーテキストの訳は、既存の出力から引き継ぐ。
    # PoB は旧版のツリー (TreeData/0_4 など) や旧ユニークも扱うので、消すとそれらが英語に戻る
    old = read_existing_game()
    for name, cur in (("skills", skills), ("passives", passives), ("strings", strings)):
        for k, v in old.get(name, {}).items():
            if k not in cur and translated(k, v):
                cur[k] = v
    for k, v in old.get("flavour", {}).items():
        if k not in flavour and v and not any("DNT" in l.upper() for l in v):
            flavour[k] = v

    lines = [
        "-- Path of Building",
        "--",
        "-- Data: Lang/ja_game",
        "-- PoE2 クライアント由来の日本語データ。",
        "-- tools/japanese-font-prototype/import_game_data.py で生成（手で編集しない）。",
        "--   flavour[FlavourText の Id] = { 行, ... }   (Data/FlavourText.lua の id と同じ)",
        "--   skills[英語のスキル名] = 日本語のスキル名",
        "--   passives[英語のパッシブ名] = 日本語のパッシブ名 (キーストーン・ノータブルなど)",
        "--   strings[英語] = 日本語 (ジェムの説明文・タグ・サポートの分類)",
        "--   gemFlavour[ジェムのフレーバーテキストの英語 (行を \\n でつないだもの)] = FlavourText の Id",
        "--   modTags[タグの Id] = 日本語の表示名 (モッドのタグ。表示名の無い内部用のタグは載せない)",
        "--",
        "return {",
        "\tflavour = {",
    ]
    for k in sorted(flavour):
        lines.append(f"\t\t[{lua_str(k)}] = {{ " + ", ".join(lua_str(l) for l in flavour[k]) + " },")
    lines += ["\t},", "\tskills = {"]
    lines += [f"\t\t[{lua_str(k)}] = {lua_str(skills[k])}," for k in sorted(skills)]
    lines += ["\t},", "\tpassives = {"]
    lines += [f"\t\t[{lua_str(k)}] = {lua_str(passives[k])}," for k in sorted(passives)]
    lines += ["\t},", "\tstrings = {"]
    lines += [f"\t\t[{lua_str(k)}] = {lua_str(strings[k])}," for k in sorted(strings)]
    lines += ["\t},", "\tgemFlavour = {"]
    lines += [f"\t\t[{lua_str(k)}] = {lua_str(gem_flavour[k])}," for k in sorted(gem_flavour)]
    lines += ["\t},", "\tmodTags = {"]
    lines += [f"\t\t[{lua_str(k)}] = {lua_str(mod_tags[k])}," for k in sorted(mod_tags)]
    lines += ["\t},", "}"]
    GAME_OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(flavour), len(skills), len(passives), len(strings), len(gem_flavour), len(mod_tags)


def skill_level_patterns(cache: Path) -> dict[str, str]:
    """「+# to Level of all <スキル> Skills」を全スキル分組み立てる。

    .csd には「全てのスキル」(all_skill_gem_level_+) しか無く、スキル別の文は表示時に
    スキル名を差し込んで作られるため、同じ書式「全ての<スキル>スキルのレベル +#」で用意する。
    """
    out: dict[str, str] = {}
    names: list[tuple[str, str]] = []
    en, ja = load_pair(cache, "activeskills")
    for i in range(en.row_count):
        names.append((en.string(i, "DisplayName"), ja.string(i, "DisplayName")))
    # ミニオン召喚などはスキル表の名前と違い、ジェム名 (BaseItemTypes) で書かれる
    en, ja = load_pair(cache, "baseitemtypes")
    for i in range(en.row_count):
        if en.string(i, "Id").startswith("Metadata/Items/Gem"):
            names.append((en.string(i, "Name"), ja.string(i, "Name")))
    # PoB のデータに残る旧スキル名（今のクライアントでは Bind Spectre / Summon Companion に改名済み）
    names += [("Summon Spectre", "スペクター召喚"), ("Tamed Companion", "テイムコンパニオン")]
    for e, j in names:
        if translated(e, j):
            out.setdefault(f"# to Level of all {e} Skills", f"全ての{j}スキルのレベル {{1}}")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--game-dir", type=Path, default=DEFAULT_GAME_DIR, help="PoE2 のインストール先")
    ap.add_argument("--extractor", type=Path, default=DEFAULT_EXTRACTOR, help="bun_extract_file.exe のパス")
    ap.add_argument("--cache", type=Path, default=DEFAULT_CACHE, help="取り出したファイルの置き場所")
    ap.add_argument("--no-extract", action="store_true", help="取り出し済みの --cache をそのまま使う")
    args = ap.parse_args()

    if not args.no_extract:
        extract(args.game_dir, args.extractor, args.cache)
    s = statdesc.generate(csd_paths(args.cache), extra=skill_level_patterns(args.cache))
    print(f"効果文: {s['pairs']} パターン + 組み立て {s['extra']} (対応できず {s['skipped']} 行) -> {statdesc.OUT}")
    n, t, legacy, a, am = gen_names(args.cache)
    print(f"アイテム名: ユニーク {n} / ベース {t} (旧データから引き継ぎ {legacy}) / 接辞名 {a} (モッド別 {am}) -> {NAMES_OUT}")
    f, k, p, s2, gf, mt = gen_game(args.cache)
    print(f"フレーバーテキスト {f} / スキル名 {k} / パッシブ名 {p} / ジェムの文字列 {s2} / ジェムのフレーバーテキスト {gf} / モッドのタグ {mt} -> {GAME_OUT}")


if __name__ == "__main__":
    main()
